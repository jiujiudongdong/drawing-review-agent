"""工程图 PDF 原生文字、图片分支和复核契约。"""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from agentkit import media
from api.main import app


def digital_pdf():
    # 两页原生文字，不依赖 OCR 和外部样本。
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
    ]
    for page in (6, 7):
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 500 300] /Resources << /Font << /F1 5 0 R >> >> /Contents %d 0 R >>"
            % page
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for title in (b"SAMPLE-123", b"SAMPLE-456"):
        body = (
            b"BT /F1 16 Tf 60 230 Td ("
            + title
            + b") Tj 0 -35 Td (1:0) Tj 0 -35 Td (2026-02-31) Tj ET\n"
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(body) + body + b"endstream")
    out = bytearray(b"%PDF-1.4\n")
    refs = []
    for i, obj in enumerate(objects, 1):
        refs.append(len(out))
        out.extend(b"%d 0 obj\n" % i + obj + b"\nendobj\n")
    xref = len(out)
    out.extend(b"xref\n0 8\n0000000000 65535 f \n")
    for ref in refs:
        out.extend(b"%010d 00000 n \n" % ref)
    out.extend(b"trailer\n<< /Size 8 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref)
    return bytes(out)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "test.db"))
    return TestClient(app)


def test_pdf_evidence_and_feedback(client, monkeypatch):
    monkeypatch.setattr(media, "recognize", lambda _: pytest.fail("原生 PDF 不应请求 OCR"))
    body = client.post(
        "/review", files={"file": ("drawing.pdf", digital_pdf())}, data={"page": "2"}
    ).json()
    assert body["ok"], body
    data = body["data"]
    assert data["document"]["pages"] == 2
    assert data["title_block"]["drawing_no"] == "SAMPLE-456"
    assert data["dimensions"] == []
    results = {row["rule_id"]: row for row in data["rule_results"]}
    for key in ("TB-004", "TB-005"):
        assert results[key]["status"] == "fail"
        assert results[key]["references"][0]["box"][0][0] > 0
    assert not results["DIM-001"]["references"]
    payload = {"rule_id": "TB-004", "decision": "confirmed", "trace_id": body["trace_id"]}
    assert client.post("/review/feedback", json=payload).json()["ok"]
    checks = data["manual_checks"]
    assert len(checks) == 3
    assert all("status" not in item and "standard" not in item for item in checks)
    payload["rule_id"] = checks[0]["rule_id"]
    assert client.post("/review/feedback", json=payload).json()["ok"]
    assert client.post("/review/feedback", json={**payload, "trace_id": ""}).status_code == 422
    payload["rule_id"] = "UNKNOWN"
    assert client.post("/review/feedback", json=payload).status_code == 404


def test_scanned_page(client, monkeypatch):
    image = Image.new("RGB", (600, 200), "white")
    monkeypatch.setattr(
        media,
        "recognize",
        lambda _: (
            "windows_ocr",
            [
                media.Line(
                    text="SAMPLE-332  12.25 m m   2026 - 12 - 20",
                    box=[[1, 1], [200, 1], [200, 44], [1, 44]],
                )
            ],
        ),
    )
    for kind in ["PDF", "PNG", "JPEG"]:
        f = io.BytesIO()
        image.save(f, format=kind)
        result = client.post("/review", files={"file": ("scan." + kind, f.getvalue())}).json()
        assert result["ok"]
        assert result["data"]["human_decision"] == "pending_review"
        assert result["data"]["dimensions"][0]["value"] == "12.25"
        assert result["data"]["title_block"]["date"] == "2026-12-20"
        assert result["data"]["preview"]


@pytest.mark.parametrize(
    "ext,content,page,code",
    [
        ("pdf", b"bad", 1, "INVALID_PDF"),
        ("pdf", digital_pdf(), 3, "PAGE_RANGE"),
        ("png", b"bad", 1, "INVALID_IMAGE"),
    ],
)
def test_invalid_media(client, ext, content, page, code):
    result = client.post(
        "/review", files={"file": ("input." + ext, content)}, data={"page": page}
    ).json()
    assert result["code"] == code


@pytest.mark.parametrize("value", ["X-001", "AB-01-02", "AB-101A", "AB.001", "AB_223"])
def test_full_drawing_identifier(client, value):
    raw = digital_pdf().replace(b"SAMPLE-123", value.encode().ljust(10))
    result = client.post("/review", files={"file": ("sample.pdf", raw)}).json()
    assert result["ok"]
    assert result["data"]["title_block"]["drawing_no"] == value


def test_drawing_identifiers_need_unambiguous_evidence():
    from app.multimodal.extract import _extract_title_block

    assert _extract_title_block(["12345678", "2026-12-21"]).drawing_no is None
    assert _extract_title_block(["图号", "12345678"]).drawing_no == "12345678"
    assert _extract_title_block(["AB-001", "AB-002"]).drawing_no is None
    assert _extract_title_block(["图号 AB-001", "参考 AB-002"]).drawing_no == "AB-001"


def test_character_fragments_not_merged_across_columns_or_rows():
    from app.multimodal.pages import join_fragments

    def glyph(value, x, y, h=20):
        return media.Line(text=value, box=[[x, y], [x + 10, y], [x + 10, y + h], [x, y + h]])

    letters = [
        glyph(c, i * 12, 10 if c == "-" else 0, 2 if c == "-" else 20)
        for i, c in enumerate("AB-001")
    ]
    lines = join_fragments(letters + [glyph("B", 105, 0), glyph("1", 117, 26)])
    assert [item.text for item in lines] == ["AB-001", "B", "1"]
    assert lines[0].box[2] == [70, 20]
    assert letters[0].text == "A"


def test_table_needs_aligned_cells():
    from app.multimodal.extract import _table_rows
    from app.multimodal.models import TextLine

    def box(text, x, y):
        return TextLine(
            text=text, confidence=1, bbox=[[x, y], [x + 8, y], [x + 8, y + 10], [x, y + 10]]
        )

    lines = [box(v, i * 40, 0) for i, v in enumerate(["序号", "名称", "数量", "材料"])]
    lines.extend(box(v, i * 40, 15) for i, v in enumerate(["1", "导向块", "3", "SS"]))
    lines.append(box("304", 132, 15))
    assert _table_rows(lines)[0].material == "SS 304"
    lines[6] = box("3", 80, 32)
    assert not _table_rows(lines)


def test_pdf_dimensions_need_two_matching_ticks_and_a_centered_label():
    from app.multimodal.pages import _dimension_indices

    lines = [
        media.Line(text=value, box=[[x, 45], [x + 14, 45], [x + 14, 55], [x, 55]])
        for value, x in [("26", 53), ("2", 28), ("1:5", 53)]
    ]
    strokes = [(10, 39, 110, 41), (9, 31, 11, 49), (109, 31, 111, 49)]
    assert _dimension_indices(lines, strokes) == {0}
    assert not _dimension_indices(lines, strokes[:-1])
    assert not _dimension_indices(lines, strokes[:1] + [(9, 0, 11, 90), (109, 0, 111, 90)])


def test_split_unit_requires_spatial_evidence():
    from app.multimodal.pages import join_dimension_units

    def line(text, x, right, y=0):
        return media.Line(
            text=text, box=[[x, y], [right, y], [right, y + 10], [x, y + 10]], confidence=0.9
        )

    merged = join_dimension_units([line("45", 0, 15), line("mm", 12, 28)])
    assert len(merged) == 1 and merged[0].text == "45 mm" and merged[0].box[2] == [28, 10]
    for unit in [line("mm", 40, 60), line("mm", 12, 28, 30)]:
        assert len(join_dimension_units([line("45", 0, 15), unit])) == 2
    assert len(join_dimension_units([line("1:2", 0, 15), line("mm", 12, 28)])) == 2
