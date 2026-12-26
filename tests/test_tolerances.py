"""Numeric and provenance checks for explicit manufacturing callouts."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentkit import media
from api.main import app
from app.multimodal.extract import extract
from app.multimodal.models import OCRResult, TextLine
from app.multimodal.pages import _dimension_indices
from app.multimodal.tolerances import parse_callouts, tolerance_checks


def line(text):
    return TextLine(text=text, bbox=[[1, 1], [90, 1], [90, 20], [1, 20]], confidence=1)


@pytest.mark.parametrize(
    ("text", "minimum", "maximum", "unit"),
    [
        ("4×Φ12.50±0.05 mm", "12.45", "12.55", "mm"),
        ("Ø10 +0.03/−0.02", "9.98", "10.03", None),
        ("20 0/-0.02 mm", "19.98", "20", "mm"),
        ("20 +0.02/0 mm", "20", "20.02", "mm"),
        ("25 +/- 0.15 mm", "24.85", "25.15", "mm"),
        ("50 -0.1/-0.3 mm", "49.7", "49.9", "mm"),
    ],
)
def test_limits(text, minimum, maximum, unit):
    spec = list(parse_callouts(text))[0][1]
    assert (spec["minimum"], spec["maximum"], spec["unit"]) == (minimum, maximum, unit)


def test_ocr_value_does_not_include_deviation_as_extra_dimension():
    ocr = OCRResult(
        lines=[line("4×Φ12.50±0.05 mm"), line("30 +0.1/-0.2 mm")], source_kind="rapidocr"
    )
    dims = extract(ocr).dimensions
    assert len(dims) == 2 and dims[0].hole_diameter == "12.50" and dims[0].tolerance["count"] == 4
    assert dims[1].value == "30" and dims[1].tolerance["minimum"] == "29.8"


@pytest.mark.parametrize(
    "text", ["12±0.1%", "12±0.1 in", "1:2", "2026-02-20", "12±", "4xΦ12", "-1±0.1", "M12±0.2 mm"]
)
def test_invalid_or_ambiguous(text):
    assert not list(parse_callouts(text))


def test_alerts_require_explicit_ids_and_keep_both_boxes():
    a, b, c = map(line, ["FEATURE A: 20±0.1 mm", "FEATURE A: 20.0±0.10 mm", "FEATURE A: 21±0.1 mm"])
    assert len(tolerance_checks([a, b])) == 2
    result = tolerance_checks([a, c])
    assert result[0]["rule_id"] == "CONFLICT-001" and len(result[0]["references"]) == 2
    assert len(tolerance_checks([a, line("FEATURE B: 21±0.1 mm")])) == 2
    assert len(tolerance_checks([line("20±0.1 mm"), line("21±0.1 mm")])) == 2
    invalid = tolerance_checks([line("20 -0.5/+0.5 mm")])[0]["tolerance"]
    assert invalid["issue"] and invalid["maximum"] is None


def test_vertical_dimension_requires_two_ticks():
    labels = [media.Line(text="75", box=[[45, 53], [55, 53], [55, 67], [45, 67]])]
    strokes = [(39, 10, 41, 110), (31, 9, 49, 11), (31, 109, 49, 111)]
    assert _dimension_indices(labels, strokes) == {0}
    assert not _dimension_indices(labels, strokes[:-1])


def test_native_pdf_conflict_is_locatable_and_reviewable(tmp_path, monkeypatch):
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "review.db"))
    client = TestClient(app)
    content = Path("examples/tolerances.pdf").read_bytes()

    def review():
        return client.post("/review", files={"file": ("example.pdf", content)}).json()

    body = review()
    assert body["ok"], body
    data = body["data"]
    conflict = data["manual_checks"][0]
    assert conflict["rule_id"] == "CONFLICT-001", data["manual_checks"]
    assert len(conflict["references"]) == 2 and all(r["box"] for r in conflict["references"])
    assert any(i.get("tolerance", {}).get("issue") for i in data["manual_checks"])
    feedback = client.post(
        "/review/feedback",
        json={"trace_id": body["trace_id"], "rule_id": "CONFLICT-001", "decision": "confirmed"},
    )
    assert feedback.status_code == 200
    assert review()["data"]["manual_checks"][0]["decision"] == "confirmed"


def test_unmarked_slash_is_not_split_into_an_unsigned_zero_deviation():
    assert not list(parse_callouts("100/-0.1 mm"))
