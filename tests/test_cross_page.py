"""Cross-page comparisons belong to the selected pages and exact file bytes."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "review.sqlite"))
    return TestClient(app)


def review(client, page, name="cross-page"):
    data = Path(f"examples/{name}.pdf").read_bytes()
    result = client.post("/review", files={"file": ("check.pdf", data)}, data={"page": page}).json()
    assert result["ok"], result
    return result["trace_id"]


def test_cross_page_review_feedback_and_revision_guard(client):
    first, second = review(client, 1), review(client, 2)

    def compare():
        r = client.post("/review/compare", json=[second, first])
        assert r.status_code == 200, r.text
        return r.json()

    body = compare()
    assert body["data"]["comparable"] == 3
    [item] = body["data"]["checks"]
    assert item["label"] == "跨页特征 A 标注不一致"
    assert [r["page"] for r in item["references"]] == [1, 2]
    assert all(ref["box"] for ref in item["references"])
    payload = {"trace_id": body["trace_id"], "decision": "confirmed", "rule_id": item["rule_id"]}
    assert client.post("/review/feedback", json=payload).is_success
    old = [{"trace_id": body["trace_id"], "revisions": {item["rule_id"]: 0}}]
    assert client.post("/review/check-export", json=old).status_code == 409
    second = review(client, 2)
    restored = compare()["data"]
    assert restored["restored"] == 1 and restored["checks"][0]["decision"] == "confirmed"


def test_isolate_different_files_and_duplicate_pages(client):
    first = review(client, 1)
    for other in [first, review(client, 1), review(client, 2, "drawing"), "f" * 32]:
        assert client.post("/review/compare", json=[first, other]).status_code == 422
    assert client.post("/review/compare", json=[first]).status_code == 422


def test_difference_types_require_explicit_cross_page_changes():
    from agentkit.data_platform.cross_page import differences
    from app.multimodal.tolerances import parse_callouts

    def spec(text):
        return next(parse_callouts(text))[1]

    a = spec("4xØ20±0.20 mm")
    b = spec("Ø20±0.2 mm")
    c = spec("6xØ21±0.10 mm")
    assert not differences([(1, a), (2, b)])
    assert not differences([(1, a), (1, c), (2, a), (2, c)])
    assert differences([(1, a), (2, c)]) == ["尺寸允许范围没有交集", "标注数量不同"]
    assert differences([(1, a), (2, spec("Ø20.4±0.2 mm"))]) == ["公称尺寸或偏差不同"]


def test_different_drawing_numbers_do_not_share_features(client):
    from agentkit.common.db import get_db

    first, second = review(client, 1), review(client, 2)
    with get_db() as db:
        db.execute("UPDATE review_page_features SET drawing=? WHERE trace=?", ("different", second))
    body = client.post("/review/compare", json=[first, second]).json()
    assert not body["data"]["checks"] and body["data"]["comparable"] == 0
