"""Durable single-machine review queue with fenced leases and page checkpoints."""

from __future__ import annotations

import hashlib
import json
import time

from agentkit.common.db import get_db
from agentkit.risk_platform import Violation, new_trace_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_jobs (
 id TEXT PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
 filename TEXT NOT NULL, content BLOB NOT NULL, pages TEXT NOT NULL, vision INTEGER NOT NULL,
 focus TEXT NOT NULL, state TEXT NOT NULL, results TEXT NOT NULL DEFAULT '{}',
 cancel INTEGER NOT NULL DEFAULT 0, token TEXT, lease REAL NOT NULL DEFAULT 0,
 attempts INTEGER NOT NULL DEFAULT 0, error TEXT, created REAL NOT NULL, updated REAL NOT NULL
);
"""


class Jobs:
    def __init__(self, path=None):
        self.path = path
        with get_db(path) as db:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            columns = {r[1] for r in db.execute("PRAGMA table_info(review_jobs)")}
            if "ready_at" not in columns:
                db.execute("ALTER TABLE review_jobs ADD COLUMN ready_at REAL NOT NULL DEFAULT 0")
            if "transient_retries" not in columns:
                db.execute(
                    "ALTER TABLE review_jobs ADD COLUMN transient_retries INTEGER NOT NULL DEFAULT 0"
                )

    def submit(self, key, name, content, pages, vision=False, focus=""):
        fingerprint = hashlib.sha256(
            content + json.dumps([name, pages, vision, focus], ensure_ascii=False).encode()
        ).hexdigest()
        now = time.time()
        with get_db(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM review_jobs WHERE request_key=?", (key,)).fetchone()
            if old:
                if old["fingerprint"] != fingerprint:
                    raise Violation("IDEMPOTENCY_CONFLICT", "请求编号已用于其他文件或选项", 409)
                return old["id"]
            if (
                db.execute(
                    "SELECT COUNT(*) FROM review_jobs WHERE state IN ('queued','running')"
                ).fetchone()[0]
                >= 20
            ):
                raise Violation("QUEUE_FULL", "当前队列已满，请等待任务结束", 429)
            ident = new_trace_id()
            db.execute(
                """INSERT INTO review_jobs(id,request_key,fingerprint,filename,content,pages,
                vision,focus,state,created,updated) VALUES(?,?,?,?,?,?,?,?,'queued',?,?)""",
                (
                    ident,
                    key,
                    fingerprint,
                    name,
                    content,
                    json.dumps(pages),
                    int(vision),
                    focus,
                    now,
                    now,
                ),
            )
            return ident

    def get(self, ident):
        with get_db(self.path) as db:
            row = db.execute("SELECT * FROM review_jobs WHERE id=?", (ident,)).fetchone()
        if row is None:
            raise Violation("JOB_NOT_FOUND", "未找到任务", 404)
        results = json.loads(row["results"])
        return {
            "id": ident,
            "state": row["state"],
            "filename": row["filename"],
            "pages": json.loads(row["pages"]),
            "completed": len(results),
            "results": results,
            "error": row["error"],
            "cancel_requested": bool(row["cancel"]),
            "attempts": row["attempts"],
            "updated": row["updated"],
            "ready_at": row["ready_at"],
            "transient_retries": row["transient_retries"],
        }

    def list(self, limit=20, before=None):
        """Bounded keyset pagination; no upload bytes, previews or worker leases."""
        if not 1 <= limit <= 50:
            raise ValueError("limit must be 1..50")
        condition = ""
        params = []
        with get_db(self.path) as db:
            if before:
                cursor = db.execute(
                    "SELECT created,id FROM review_jobs WHERE id=?", (before,)
                ).fetchone()
                if not cursor:
                    raise Violation("JOB_CURSOR", "任务列表已变化，请刷新列表", 400)
                condition = "WHERE created<? OR (created=? AND id<?)"
                params = [cursor["created"], cursor["created"], cursor["id"]]
            rows = db.execute(
                f"""SELECT id,filename,state,error,created,updated,
                json_array_length(pages) AS total,
                (SELECT COUNT(*) FROM json_each(review_jobs.results)) AS completed
                FROM review_jobs {condition} ORDER BY created DESC,id DESC LIMIT ?""",
                [*params, limit + 1],
            ).fetchall()
        return {
            "jobs": [dict(row) for row in rows[:limit]],
            "next": rows[limit - 1]["id"] if len(rows) > limit else None,
        }

    def claim(self, now=None):
        now = time.time() if now is None else now
        with get_db(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT * FROM review_jobs
                WHERE (state='queued' AND ready_at<=?) OR (state='running' AND lease<?)
                ORDER BY created,id LIMIT 1""",
                (now, now),
            ).fetchone()
            if not row:
                return None
            if row["attempts"] >= 3 or row["cancel"]:
                state = "cancelled" if row["cancel"] else "failed"
                db.execute(
                    "UPDATE review_jobs SET state=?,token=NULL,error=?,updated=? WHERE id=?",
                    (state, "WORKER_RESTART_LIMIT" if state == "failed" else None, now, row["id"]),
                )
                return None
            token = new_trace_id()
            db.execute(
                """UPDATE review_jobs SET state='running',token=?,lease=?,
                attempts=attempts+1,updated=? WHERE id=?""",
                (token, now + 120, now, row["id"]),
            )
            return {**dict(row), "token": token}

    def renew(self, ident, token, now=None):
        now = time.time() if now is None else now
        with get_db(self.path) as db:
            cursor = db.execute(
                """UPDATE review_jobs SET lease=? WHERE id=? AND token=? AND state='running' AND lease>=?""",
                (now + 120, ident, token, now),
            )
            return bool(cursor.rowcount)

    def checkpoint(self, ident, token, page, result, now=None):
        now = time.time() if now is None else now
        with get_db(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM review_jobs WHERE id=? AND token=? AND state='running' AND lease>=?",
                (ident, token, now),
            ).fetchone()
            if not row:
                return False
            results = json.loads(row["results"])
            # Preview images stay in the interactive review path, not in queued results.
            result = {**result, "data": {k: v for k, v in result["data"].items() if k != "preview"}}
            results[str(page)] = result
            db.execute(
                "UPDATE review_jobs SET results=?,updated=?,transient_retries=0,error=NULL WHERE id=?",
                (json.dumps(results, ensure_ascii=False), now, ident),
            )
            return True

    def finish(self, ident, token, state, error=None):
        assert state in {"completed", "failed", "cancelled"}
        with get_db(self.path) as db:
            db.execute(
                """UPDATE review_jobs SET state=CASE WHEN cancel=1 THEN 'cancelled' ELSE ? END,
                error=?,token=NULL,lease=0,updated=? WHERE id=? AND token=? AND lease>=?""",
                (state, error, time.time(), ident, token, time.time()),
            )

    def defer(self, ident, token, code, now=None):
        """Only transient overloads are retried. Fenced writes preserve checkpoints."""
        if code not in {"MEDIA_BUSY", "RATE_LIMITED"}:
            return False
        now = time.time() if now is None else now
        with get_db(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM review_jobs WHERE id=? AND token=? AND lease>=? AND state='running'",
                (ident, token, now),
            ).fetchone()
            if not row:
                return False
            if row["cancel"]:
                db.execute(
                    "UPDATE review_jobs SET state='cancelled',token=NULL,lease=0,updated=? WHERE id=?",
                    (now, ident),
                )
                return True
            if row["transient_retries"] >= 3:
                return False
            count = row["transient_retries"] + 1
            db.execute(
                """UPDATE review_jobs SET state='queued',token=NULL,lease=0,attempts=0,
                transient_retries=?,ready_at=?,error=?,updated=? WHERE id=?""",
                (count, now + 2**count, code, now, ident),
            )
            return True

    def control(self, ident, action):
        with get_db(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state FROM review_jobs WHERE id=?", (ident,)).fetchone()
            if not row:
                raise Violation("JOB_NOT_FOUND", "未找到任务", 404)
            state = row["state"]
            if action == "cancel" and state in {"queued", "running"}:
                db.execute(
                    "UPDATE review_jobs SET cancel=1,state=?,updated=? WHERE id=?",
                    ("cancelled" if state == "queued" else "running", time.time(), ident),
                )
            elif action == "retry" and state in {"failed", "cancelled"}:
                db.execute(
                    "UPDATE review_jobs SET state='queued',cancel=0,error=NULL,attempts=0,transient_retries=0,ready_at=0,updated=? WHERE id=?",
                    (time.time(), ident),
                )
            elif action == "delete":
                if state in {"queued", "running"}:
                    raise Violation("JOB_ACTIVE", "先取消任务，再删除", 409)
                db.execute("DELETE FROM review_jobs WHERE id=?", (ident,))
            else:
                raise Violation("JOB_STATE", "任务状态不支持该操作", 409)
