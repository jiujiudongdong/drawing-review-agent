"""Queue recovery, fencing, cancellation and real PDF API execution."""

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentkit.data_platform.jobs import Jobs
from agentkit.risk_platform import Violation
from api.jobs import Worker
from api.main import app


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "jobs.db"))
    return Jobs()


def submit(jobs, key="test-key"):
    return jobs.submit(key, "sample.pdf", b"synthetic", [1, 2])


def result(page):
    return {
        "ok": True,
        "trace_id": str(page),
        "data": {"page": page, "preview": "large-data", "rule_results": []},
    }


def test_idempotency_and_conflicting_payload(jobs):
    ident = submit(jobs)
    assert ident == submit(jobs)
    with pytest.raises(Violation, match="IDEMPOTENCY_CONFLICT"):
        jobs.submit("test-key", "sample.pdf", b"changed", [1, 2])
    assert jobs.get(ident)["state"] == "queued"


def test_expired_worker_cannot_commit_and_restart_skips_saved_page(jobs):
    ident = submit(jobs)
    first = jobs.claim(now=100)
    assert jobs.checkpoint(ident, first["token"], 1, result(1), now=101)
    assert not jobs.claim(now=200)
    assert not jobs.renew(ident, first["token"], now=221)
    second = jobs.claim(now=221)
    assert second["token"] != first["token"]
    assert not jobs.checkpoint(ident, first["token"], 2, result(2), now=222)
    assert not jobs.renew(ident, first["token"], now=222)
    # Reconstruct storage as a new process would do.
    restored = Jobs(jobs.path)
    assert restored.get(ident)["completed"] == 1
    assert "preview" not in restored.get(ident)["results"]["1"]["data"]
    from agentkit.common.db import get_db

    with get_db() as db:
        db.execute("UPDATE review_jobs SET lease=0 WHERE id=?", (ident,))
    called = []
    Worker(lambda row, page: (called.append(page), result(page))[1]).step(restored)
    assert called == [2]
    assert restored.get(ident)["state"] == "completed"


def test_failure_isolated_retry_and_cancel_preserve_checkpoints(jobs):
    ident = submit(jobs)
    calls = []

    def broken(item, page):
        calls.append(page)
        return result(page) if page == 1 else {"ok": False, "code": "OCR_UNAVAILABLE"}

    Worker(broken).step(jobs)
    assert jobs.get(ident)["state"] == "failed"
    assert jobs.get(ident)["error"] == "OCR_UNAVAILABLE"
    jobs.control(ident, "retry")
    Worker(lambda item, page: (calls.append(page), result(page))[1]).step(jobs)
    assert calls == [1, 2, 2]
    assert jobs.get(ident)["state"] == "completed"
    jobs.control(ident, "delete")
    with pytest.raises(Violation, match="JOB_NOT_FOUND"):
        jobs.get(ident)


def test_cancel_during_page_finishes_current_only(jobs):
    ident = submit(jobs)
    started = threading.Event()
    release = threading.Event()
    calls = []

    def run(item, page):
        calls.append(page)
        started.set()
        assert release.wait(5)
        return result(page)

    thread = threading.Thread(target=Worker(run).step, args=(jobs,))
    thread.start()
    assert started.wait(5)
    jobs.control(ident, "cancel")
    with pytest.raises(Violation, match="JOB_ACTIVE"):
        jobs.control(ident, "delete")
    release.set()
    thread.join(5)
    assert not thread.is_alive()
    assert calls == [1] and jobs.get(ident)["state"] == "cancelled"
    assert jobs.get(ident)["completed"] == 1


def test_cancel_queued_and_bounded_capacity(jobs):
    ident = submit(jobs)
    jobs.control(ident, "cancel")
    assert not jobs.claim()
    assert jobs.get(ident)["state"] == "cancelled"
    for n in range(20):
        submit(jobs, key=f"item-{n}")
    with pytest.raises(Violation, match="QUEUE_FULL"):
        submit(jobs, key="overflow")


def test_http_lifespan_processes_real_pdf_and_exports_without_upload(jobs):
    sample = Path("examples/drawing.pdf").read_bytes()
    with TestClient(app) as client:
        headers = {"Idempotency-Key": "real-pdf"}
        sent = client.post(
            "/review/jobs",
            files={"file": ("drawing.pdf", sample)},
            data={"pages": "1,2"},
            headers=headers,
        )
        assert sent.status_code == 202, sent.text
        ident = sent.json()["id"]
        assert (
            client.post(
                "/review/jobs",
                files={"file": ("drawing.pdf", sample)},
                data={"pages": "1,2"},
                headers=headers,
            ).json()["id"]
            == ident
        )
        for _ in range(100):
            report = client.get("/review/jobs/" + ident).json()
            if report["state"] not in {"queued", "running"}:
                break
            time.sleep(0.05)
        assert report["state"] == "completed", report
        assert report["completed"] == 2
        page = report["results"]["2"]
        assert page["data"]["title_block"]["drawing_no"] == "SAMPLE-002"
        assert page["data"]["human_decision"] == "pending_review"
        assert not any(word in report for word in ["content", "token", "focus"])
        assert "preview" not in page["data"]
        assert client.get("/jobs").status_code == 200
        assert client.post("/review/jobs/" + ident + "/delete").json()["deleted"]


@pytest.mark.parametrize("pages", ["1,1", "0", "501", ",", "one"])
def test_invalid_page_plan(jobs, pages):
    with TestClient(app) as client:
        r = client.post(
            "/review/jobs",
            files={"file": ("drawing.pdf", b"pdf")},
            data={"pages": pages},
            headers={"Idempotency-Key": "invalid"},
        )
        assert r.status_code == 422
