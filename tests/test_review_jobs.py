"""Queue recovery, fencing, cancellation and real PDF API execution."""

import json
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


def test_transient_backoff_is_persistent_bounded_and_does_not_retry_permanent_error(jobs):
    ident = submit(jobs)
    lease = jobs.claim(now=100)
    assert not jobs.defer(ident, lease["token"], "INVALID_PDF", now=101)
    assert jobs.defer(ident, lease["token"], "MEDIA_BUSY", now=101)
    assert not jobs.claim(now=102)
    current = jobs.claim(now=103)
    assert current
    assert not jobs.defer(ident, lease["token"], "MEDIA_BUSY", now=104)
    assert jobs.defer(ident, current["token"], "RATE_LIMITED", now=104)
    assert not jobs.claim(now=107)
    current = jobs.claim(now=108)
    assert jobs.defer(ident, current["token"], "MEDIA_BUSY", now=109)
    current = jobs.claim(now=117)
    assert current and not jobs.defer(ident, current["token"], "MEDIA_BUSY", now=118)
    assert jobs.get(ident)["transient_retries"] == 3


def test_successful_page_resets_backoff_and_cancel_beats_retry(jobs):
    ident = submit(jobs)
    lease = jobs.claim(now=100)
    assert jobs.defer(ident, lease["token"], "MEDIA_BUSY", now=101)
    current = jobs.claim(now=103)
    assert jobs.checkpoint(ident, current["token"], 1, result(1), now=104)
    assert jobs.get(ident)["transient_retries"] == 0
    jobs.control(ident, "cancel")
    assert jobs.defer(ident, current["token"], "MEDIA_BUSY", now=105)
    assert jobs.get(ident)["state"] == "cancelled"


def test_worker_requeues_busy_and_preserves_saved_pages(jobs):
    ident = submit(jobs)
    calls = []

    def process(row, page):
        calls.append(page)
        return result(page) if page == 1 else {"ok": False, "code": "MEDIA_BUSY"}

    Worker(process).step(jobs)
    record = jobs.get(ident)
    assert record["state"] == "queued" and record["completed"] == 1
    assert record["transient_retries"] == 1
    # Persisted backoff prevents immediate re-entry, even after recreating the worker.
    Worker(process).step(Jobs(jobs.path))
    assert calls == [1, 2]


def test_real_media_busy_recovers_on_next_ready_attempt(jobs):
    from agentkit import media

    client = TestClient(app)
    sample = Path("examples/drawing.pdf").read_bytes()
    ident = jobs.submit("busy-real", "drawing.pdf", sample, [2])

    def process(row, page):
        return client.post(
            "/review", files={"file": (row["filename"], row["content"])}, data={"page": page}
        ).json()

    worker = Worker(process)
    assert media.slot.acquire(blocking=False)
    try:
        worker.step(jobs)
    finally:
        media.slot.release()
    first = jobs.get(ident)
    assert first["state"] == "queued" and first["error"] == "MEDIA_BUSY"
    # Advance only the scheduling boundary. The real API and parser are unchanged.
    from agentkit.common.db import get_db

    with get_db() as db:
        db.execute("UPDATE review_jobs SET ready_at=0 WHERE id=?", (ident,))
    worker.step(jobs)
    final = jobs.get(ident)
    assert final["state"] == "completed" and final["transient_retries"] == 0
    assert final["results"]["2"]["data"]["title_block"]["drawing_no"] == "SAMPLE-002"


def test_old_database_migration_preserves_jobs_and_checkpoints(tmp_path):
    import sqlite3

    from agentkit.data_platform.jobs import SCHEMA

    path = str(tmp_path / "legacy.db")
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)
        db.execute(
            """INSERT INTO review_jobs(id,request_key,fingerprint,filename,content,pages,
            vision,focus,state,results,created,updated) VALUES
            ('existing','legacy','hash','drawing.pdf',X'01','[1,2]',0,'','queued',?,0,0)""",
            (json.dumps({"1": result(1)}),),
        )
    jobs = Jobs(path)
    old = jobs.get("existing")
    assert old["completed"] == 1 and old["results"]["1"] == result(1)
    assert old["ready_at"] == 0 and old["transient_retries"] == 0
    claimed = jobs.claim(now=1)
    assert claimed["id"] == "existing"
    assert jobs.defer("existing", claimed["token"], "MEDIA_BUSY", now=2)
    reopened = Jobs(path)
    assert reopened.get("existing")["completed"] == 1
    assert not reopened.claim(now=3)
    assert reopened.claim(now=4)


def test_history_paginates_stably_without_payload_or_worker_secrets(jobs, monkeypatch):
    monkeypatch.setattr("agentkit.data_platform.jobs.time.time", lambda: 100.0)
    ids = [submit(jobs, key=f"history-{n}") for n in range(5)]
    worker = jobs.claim(now=101)
    assert jobs.checkpoint(worker["id"], worker["token"], 1, result(1), now=102)
    page = jobs.list(2)
    assert len(page["jobs"]) == 2 and page["next"]
    assert set(page["jobs"][0]) == {
        "id",
        "filename",
        "state",
        "error",
        "created",
        "updated",
        "total",
        "completed",
    }
    assert all(row["total"] == 2 for row in page["jobs"])
    all_rows = page["jobs"]
    while page["next"]:
        page = jobs.list(2, page["next"])
        all_rows.extend(page["jobs"])
    assert [row["id"] for row in all_rows] == sorted(ids, reverse=True)
    assert sum(row["completed"] for row in all_rows) == 1
    assert all(
        "content" not in row and "token" not in row and "results" not in row for row in all_rows
    )


def test_history_http_validation_and_deleted_cursor(jobs):
    ident = submit(jobs)
    client = TestClient(app)
    body = client.get("/review/jobs?limit=1").json()
    assert body["jobs"][0]["id"] == ident and body["next"] is None
    assert client.get("/review/jobs?limit=0").status_code == 422
    assert client.get("/review/jobs?limit=51").status_code == 422
    assert client.get("/review/jobs?before=../invalid").status_code == 400
    jobs.control(ident, "cancel")
    jobs.control(ident, "delete")
    assert client.get("/review/jobs?before=" + ident).status_code == 400
    assert client.get("/review/jobs").json() == {"jobs": [], "next": None}
