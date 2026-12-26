"""Integration checks with a real multipage drawing and isolated storage."""

import asyncio
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentkit.common.platform import Ledger
from agentkit.data_platform.reviews import review_key
from api.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "test.db"))
    return TestClient(app)


def review(client, page=2, **kwargs):
    return client.post(
        "/review",
        files={"file": ("drawing.pdf", Path("examples/drawing.pdf").read_bytes())},
        data={"page": page},
        **kwargs,
    ).json()


def decide(client, trace, decision="confirmed", revision=0):
    return client.post(
        "/review/feedback",
        json={
            "trace_id": trace,
            "rule_id": "PROJECT-01",
            "decision": decision,
            "revision": revision,
        },
    )


def queue(client, trace):
    return client.post("/tools/review_queue", json={"review_trace": trace}).json()["data"]


def test_resume_after_reopen_and_page_isolation(client):
    old = review(client)["trace_id"]
    assert decide(client, old).json()["data"]["revision"] == 1
    new = review(TestClient(app), params={"resume_trace_id": old})
    assert new["trace_id"] != old
    assert new["data"]["restored"] == 1
    item = new["data"]["manual_checks"][0]
    assert item["decision"] == "confirmed"
    assert item["decision_trace_id"] == old
    assert review(client, page=1)["data"]["restored"] == 0
    assert queue(client, new["trace_id"])["confirmed"] == 1


def test_edits_are_idempotent_and_detect_stale_writers(client):
    trace = review(client)["trace_id"]
    other = review(client)["trace_id"]
    for _ in range(2):
        assert decide(client, trace).json()["data"]["revision"] == 1
    assert Ledger().overview(10, trace)["eval"]["total"] == 1
    assert decide(client, other, "verified").status_code == 409
    assert decide(client, other, "pending", 1).json()["data"]["revision"] == 2
    assert "PROJECT-01" in queue(client, trace)["pending"]
    assert review(client)["data"]["restored"] == 0


def test_resume_mismatch_does_not_create_data(client):
    trace = review(client)["trace_id"]
    err = review(client, page=1, params={"resume_trace_id": trace})
    assert not err["ok"] and err["code"] == "STALE_REVIEW"
    assert Ledger().overview()["data"]["total"] == 1


def test_evidence_or_file_change_invalidates_key():
    reference = review_key(b"a", 1, [], [{"label": "original"}])
    assert reference != review_key(b"a", 1, [], [{"label": "different"}])
    assert reference != review_key(b"b", 1, [], [{"label": "original"}])


def test_gateway_plan_and_contract(client):
    page = review(client)
    trace = page["trace_id"]
    schema = next(
        t["function"]
        for t in client.get("/tools").json()["data"]
        if t["function"]["name"] == "review_queue"
    )
    assert schema["parameters"]["required"] == ["review_trace"]
    assert not client.post("/tools/review_queue", json={"review_trace": trace, "extra": 1}).json()[
        "ok"
    ]
    items = page["data"]["rule_results"] + page["data"]["manual_checks"]
    plan = queue(client, trace)
    assert plan["total"] == len(items)
    assert plan["reason"] == (
        "warning" if any(x.get("status", "pass") != "pass" for x in items) else "manual"
    )
    for item in items:
        assert client.post(
            "/review/feedback",
            json={"trace_id": trace, "rule_id": item["rule_id"], "decision": "verified"},
        ).json()["ok"]
    plan = queue(client, trace)
    assert plan["next"] is None and plan["reason"] == "complete"
    assert plan["reviewed"] == len(items)


def test_mcp_stdio_review_queue(client):
    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    trace = review(client)["trace_id"]

    async def check():
        params = mcp.StdioServerParameters(
            command=sys.executable,
            args=["-m", "agentkit.tool_gateway.mcp_server"],
            env={
                "SQLITE_PATH": os.environ["SQLITE_PATH"],
                "PYTHONUTF8": "1",
                "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
            },
        )
        async with (
            stdio_client(params) as (reader, writer),
            mcp.ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            tools = await session.list_tools()
            assert {t.name for t in tools.tools} == {"review_queue", "query_spec_clause"}
            response = await session.call_tool("review_queue", {"review_trace": trace})
            assert not response.isError
            assert response.structuredContent["data"]["pending"] == queue(client, trace)["pending"]
            refused = await session.call_tool("review_queue", {"review_trace": "invalid"})
            assert refused.isError

    asyncio.run(asyncio.wait_for(check(), timeout=45))


def test_generated_trace_does_not_trigger_phone_detection(monkeypatch):
    import uuid
    from types import SimpleNamespace

    from agentkit.risk_platform import check_text, new_trace_id, validate_id

    values = iter(["a13812345678b" + "a" * 20, "ab" * 16])
    monkeypatch.setattr(uuid, "uuid4", lambda: SimpleNamespace(hex=next(values)))
    trace = new_trace_id()
    assert trace == "ab" * 16
    validate_id(trace)
    check_text(trace)


def test_builtin_sample_and_multi_page_export_conflict(client):
    pdf = client.get("/review/example")
    assert pdf.content == Path("examples/drawing.pdf").read_bytes()
    pages = []
    for number in [1, 2]:
        body = client.post(
            "/review", files={"file": ("drawing.pdf", pdf.content)}, data={"page": number}
        ).json()
        data = body["data"]
        pages.append(
            {
                "trace_id": body["trace_id"],
                "revisions": {
                    it["rule_id"]: it["revision"]
                    for it in data["rule_results"] + data["manual_checks"]
                },
            }
        )
    assert client.post("/review/check-export", json=pages).json()["data"]["checked"] == 2
    other = review(client, 2)
    assert decide(client, other["trace_id"]).is_success
    result = client.post("/review/check-export", json=pages)
    assert result.status_code == 409 and result.json()["detail"]["stale_indices"] == [1]
    pages[1]["revisions"]["PROJECT-01"] = 1
    assert client.post("/review/check-export", json=pages).is_success
    del pages[0]["revisions"]["PROJECT-01"]
    assert client.post("/review/check-export", json=pages).status_code == 409


def test_export_check_rejects_incomplete_or_unknown_records(client):
    for payload in [
        [],
        [{"trace_id": "bad", "revisions": {"rule": 1}}],
        [{"trace_id": "a" * 32, "revisions": {"rule": True}}],
    ]:
        assert client.post("/review/check-export", json=payload).status_code == 422
    missing = [{"trace_id": "a" * 32, "revisions": {"rule": 1}}]
    assert client.post("/review/check-export", json=missing).status_code == 409
