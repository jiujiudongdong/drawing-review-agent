"""Verify real PDF checkpoints survive process exit and resumed work skips saved pages."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def phase(number):
    from fastapi.testclient import TestClient

    from agentkit.data_platform.jobs import Jobs
    from api.jobs import Worker
    from api.main import app

    client = TestClient(app)
    sample = Path(__file__).resolve().parents[1] / "examples/drawing.pdf"
    if number == 1:
        request = {
            "files": {"file": (sample.name, sample.read_bytes())},
            "data": {"pages": "1,2"},
            "headers": {"Idempotency-Key": "restart-demo"},
        }
        sent = client.post("/review/jobs", **request)
        assert sent.status_code == 202, sent.text
        ident = sent.json()["id"]
        assert client.post("/review/jobs", **request).json()["id"] == ident
        Path(os.environ["JOB_DEMO_ID"]).write_text(ident, encoding="ascii")
    else:
        ident = Path(os.environ["JOB_DEMO_ID"]).read_text(encoding="ascii")
        before = client.get("/review/jobs/" + ident).json()
        assert before["state"] == "cancelled" and before["completed"] == 1, before
        assert client.post("/review/jobs/" + ident + "/retry").is_success
    jobs = Jobs()
    processed = []

    def process(item, page):
        processed.append(page)
        response = client.post(
            "/review", files={"file": (item["filename"], item["content"])}, data={"page": page}
        )
        body = response.json()
        assert body["ok"], body
        if number == 1:
            jobs.control(ident, "cancel")
        return body

    Worker(process).step(jobs)
    assert processed == ([1] if number == 1 else [2]), processed
    report = jobs.get(ident)
    if number == 2:
        assert report["state"] == "completed" and report["completed"] == 2, report
        assert report["results"]["2"]["data"]["title_block"]["drawing_no"] == "SAMPLE-002"
        assert all("preview" not in r["data"] for r in report["results"].values())
    transient = None
    if number == 2:
        import time

        from agentkit import media

        busy_id = jobs.submit("busy-demo", sample.name, sample.read_bytes(), [1])

        def real_review(row, page):
            return client.post(
                "/review", files={"file": (row["filename"], row["content"])}, data={"page": page}
            ).json()

        busy_worker = Worker(real_review)
        assert media.slot.acquire(blocking=False)
        try:
            busy_worker.step(jobs)
        finally:
            media.slot.release()
        waiting = jobs.get(busy_id)
        assert waiting["state"] == "queued" and waiting["error"] == "MEDIA_BUSY", waiting
        time.sleep(2.1)
        busy_worker.step(jobs)
        final = jobs.get(busy_id)
        assert final["state"] == "completed" and final["completed"] == 1, final
        transient = {
            "error": "MEDIA_BUSY",
            "deferred_state": waiting["state"],
            "ready_delay_seconds": 2,
            "final_state": final["state"],
            "completed": final["completed"],
        }
    Path(os.environ[f"JOB_DEMO_PHASE_{number}"]).write_text(
        json.dumps(
            {
                "state": report["state"],
                "completed": report["completed"],
                "processed_pages": processed,
                "transient_retry": transient,
            },
            indent=2,
        ),
        encoding="utf8",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", type=int, choices=(1, 2))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.phase:
        phase(args.phase)
        return
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        env = {
            **os.environ,
            "SQLITE_PATH": str(directory / "jobs.db"),
            "JOB_DEMO_ID": str(directory / "id"),
            "JOB_DEMO_PHASE_1": str(directory / "first.json"),
            "JOB_DEMO_PHASE_2": str(directory / "second.json"),
        }
        for n in (1, 2):
            subprocess.run(
                [sys.executable, "-m", "scripts.check_review_jobs", "--phase", str(n)],
                env=env,
                check=True,
            )
        record = {
            "first_process": json.loads((directory / "first.json").read_text()),
            "second_process": json.loads((directory / "second.json").read_text()),
            "checks": [
                "idempotency",
                "cancel_at_page_boundary",
                "new_process_restore",
                "skip_saved_page",
                "real_pdf_fields",
                "real_media_busy_persisted_backoff",
                "retry_succeeds_after_busy_clears",
            ],
            "scope": "Two-page synthetic PDF across processes plus a real MEDIA_BUSY response and delayed retry",
        }
    text = json.dumps(record, ensure_ascii=False, indent=2)
    print(text)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
