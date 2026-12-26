"""Durable multi-page review API and bounded local worker."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse

from agentkit.data_platform.jobs import Jobs
from agentkit.risk_platform import Violation, check_text, read_upload, validate_id


class Worker:
    def __init__(self, process, path=None):
        self.process = process
        self.path = path
        self.stop = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.loop, daemon=True, name="page-review-worker")
        self.thread.start()

    def loop(self):
        while not self.stop.is_set():
            try:
                self.step(Jobs(self.path))
            except Exception:
                logging.getLogger(__name__).exception("Review worker storage operation failed")
            self.stop.wait(0.5)

    def step(self, jobs):
        item = jobs.claim()
        if not item:
            return
        ident, token = item["id"], item["token"]
        lost = threading.Event()
        heartbeat_stop = threading.Event()

        def beat():
            while not heartbeat_stop.wait(20):
                try:
                    if not jobs.renew(ident, token):
                        lost.set()
                        return
                except Exception:
                    lost.set()
                    return

        heartbeat = threading.Thread(target=beat, daemon=True)
        heartbeat.start()
        try:
            done = json.loads(item["results"])
            for page in json.loads(item["pages"]):
                if self.stop.is_set() or lost.is_set():
                    return
                if jobs.get(ident)["cancel_requested"]:
                    jobs.finish(ident, token, "cancelled")
                    return
                if str(page) in done:
                    continue
                result = self.process(item, page)
                if not result["ok"]:
                    if jobs.defer(ident, token, result.get("code")):
                        return
                    jobs.finish(ident, token, "failed", result.get("code") or "REVIEW_ERROR")
                    return
                if lost.is_set() or not jobs.checkpoint(ident, token, page, result):
                    return
            jobs.finish(ident, token, "completed")
        except Exception:
            jobs.finish(ident, token, "failed", "WORKER_ERROR")
        finally:
            heartbeat_stop.set()
            heartbeat.join(timeout=2)


def mount_jobs(app, review):
    def process(item, page):
        upload = UploadFile(io.BytesIO(item["content"]), filename=item["filename"])

        async def run():
            try:
                return await review(
                    upload, page=page, use_vision=bool(item["vision"]), focus=item["focus"]
                )
            finally:
                await upload.close()

        return asyncio.run(run())

    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with previous(application):
            worker = Worker(process)
            worker.start()
            yield
            worker.stop.set()
            worker.thread.join(timeout=2)

    app.router.lifespan_context = lifespan

    def store():
        return Jobs()

    def response(operation):
        try:
            return operation()
        except Violation as exc:
            raise HTTPException(
                exc.status, detail={"code": exc.code, "message": exc.message}
            ) from exc

    @app.get("/jobs", response_class=HTMLResponse, include_in_schema=False)
    def dashboard():
        return Path(__file__).with_name("jobs.html").read_text(encoding="utf8")

    @app.get("/review/jobs")
    def history(limit: int = Query(20, ge=1, le=50), before: str | None = None):
        def operation():
            if before is not None:
                validate_id(before)
            return store().list(limit, before)

        return response(operation)

    @app.post("/review/jobs", status_code=202)
    async def submit(
        file: UploadFile,
        pages: str = Form("1"),
        use_vision: bool = Form(False),
        focus: str = Form("", max_length=1000),
        idempotency_key: str = Header(alias="Idempotency-Key"),
    ):
        try:
            validate_id(idempotency_key)
            check_text(focus)
            suffix, content = await read_upload(file, {".pdf", ".png", ".jpg", ".jpeg", ".svg"})
            if len(pages) > 120:
                raise Violation("JOB_PAGES", "页码列表过长", 422)
            requested = [int(p.strip()) for p in pages.split(",")]
            if (
                not 1 <= len(requested) <= 20
                or len(set(requested)) != len(requested)
                or min(requested) < 1
                or max(requested) > 500
            ):
                raise Violation("JOB_PAGES", "请输入不重复的 1 至 20 个页码，范围 1 至 500", 422)
            if suffix != ".pdf" and requested != [1]:
                raise Violation("JOB_PAGES", "图片与 SVG 仅支持第 1 页", 422)
        except (ValueError, Violation) as exc:
            if isinstance(exc, Violation):
                raise HTTPException(
                    exc.status, detail={"code": exc.code, "message": exc.message}
                ) from exc
            raise HTTPException(422, detail="页码须为逗号分隔整数") from exc
        name = Path((file.filename or "drawing" + suffix).replace(chr(92), "/")).name
        try:
            check_text(name)
        except Violation as exc:
            raise HTTPException(exc.status, detail=exc.message) from exc
        ident = response(
            lambda: store().submit(idempotency_key, name, content, requested, use_vision, focus)
        )
        return {"id": ident, "status_url": "/review/jobs/" + ident}

    @app.get("/review/jobs/{ident}")
    def get(ident: str):
        return response(lambda: store().get(ident))

    @app.post("/review/jobs/{ident}/{action}")
    def control(ident: str, action: str):
        if action not in {"cancel", "retry", "delete"}:
            raise HTTPException(404, detail="Unknown operation")

        def apply():
            jobs = store()
            jobs.control(ident, action)
            return {"deleted": True} if action == "delete" else jobs.get(ident)

        return response(apply)
