"""Page-scoped review decisions. No image or OCR text in the checkpoint tables."""

import hashlib
import json

from agentkit.common.db import get_db
from agentkit.risk_platform import Violation, fingerprint

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_sessions (
    trace TEXT PRIMARY KEY, snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_decisions (
    snapshot TEXT NOT NULL, rule TEXT NOT NULL, priority INTEGER NOT NULL,
    decision TEXT NOT NULL DEFAULT 'pending', revision INTEGER NOT NULL DEFAULT 0,
    decided_by_trace TEXT, PRIMARY KEY(snapshot,rule)
);
"""


def review_key(content, page, options, items, resume=None):
    """Resume only when bytes, page, processing settings and evidence still match."""
    identity = [fingerprint(content), page, options, items]
    encoded = json.dumps(identity, sort_keys=True, ensure_ascii=False, allow_nan=False)
    key = hashlib.sha256(encoded.encode()).hexdigest()
    if resume is not None:
        with get_db() as db:
            db.executescript(SCHEMA)
            old = db.execute(
                "SELECT snapshot FROM review_sessions WHERE trace=?", (resume,)
            ).fetchone()
            if not old or old["snapshot"] != key:
                raise Violation("STALE_REVIEW", "文件、页面或证据已变化，无法恢复指定记录", 409)
    return key


def attach(key, items, trace):
    with get_db() as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO review_sessions VALUES (?,?)", (trace, key))
        for item in items:
            priority = 2 if item.get("status") == "pass" else int("status" not in item)
            if item["rule_id"].startswith("CONFLICT-") or (item.get("tolerance") or {}).get(
                "issue"
            ):
                priority = 0
            db.execute(
                "INSERT OR IGNORE INTO review_decisions(snapshot,rule,priority) VALUES(?,?,?)",
                (key, item["rule_id"], priority),
            )
        rows = {
            r["rule"]: r
            for r in db.execute("SELECT * FROM review_decisions WHERE snapshot=?", (key,))
        }
        restored = 0
        for item in items:
            row = rows[item["rule_id"]]
            item["revision"] = row["revision"]
            if row["revision"]:
                item.update(decision=row["decision"], decision_trace_id=row["decided_by_trace"])
                restored += int(row["decision"] != "pending")
        return restored


def decide(trace, rule, decision, revision):
    """Persist the decision and evaluation event together, rejecting stale writes."""
    with get_db() as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT d.* FROM review_decisions d JOIN review_sessions s
            ON s.snapshot=d.snapshot WHERE s.trace=? AND d.rule=?""",
            (trace, rule),
        ).fetchone()
        if not row:
            raise Violation("UNKNOWN_REVIEW", "没有对应的审图记录或规则", 404)
        if row["decision"] == decision:
            return row["revision"], row["decided_by_trace"]
        if row["revision"] != revision:
            raise Violation("STALE_DECISION", "该项已在其他页面更新，请重新审查当前页", 409)
        version = revision + 1
        db.execute(
            """UPDATE review_decisions SET decision=?,revision=?,decided_by_trace=?
                WHERE snapshot=? AND rule=?""",
            (decision, version, trace, row["snapshot"], rule),
        )
        db.execute(
            """INSERT INTO platform_events(domain,trace_id,operation,outcome,summary)
                VALUES ('eval',?,'feedback',?,?)""",
            (trace, decision, json.dumps({"rule_id": rule, "revision": version})),
        )
        return version, trace


def next_checks(trace):
    """Outstanding automatic warnings first, then manual checks and passing fields."""
    with get_db() as db:
        db.executescript(SCHEMA)
        rows = db.execute(
            """SELECT rule,priority,decision FROM review_decisions d
            JOIN review_sessions s ON s.snapshot=d.snapshot
            WHERE s.trace=? ORDER BY priority,rule""",
            (trace,),
        ).fetchall()
        if not rows:
            return None
        pending = [r for r in rows if r["decision"] == "pending"]
        return {
            "total": len(rows),
            "reviewed": len(rows) - len(pending),
            "confirmed": sum(r["decision"] == "confirmed" for r in rows),
            "pending": [r["rule"] for r in pending],
            "next": pending[0]["rule"] if pending else None,
            "reason": ("warning", "manual", "verification")[pending[0]["priority"]]
            if pending
            else "complete",
        }


def stale_pages(pages):
    """Compare every rule against one SQLite snapshot before exporting the browser's records."""
    stale = []
    with get_db() as db:
        db.executescript(SCHEMA)
        db.execute("BEGIN")
        for index, page in enumerate(pages):
            actual = {
                row["rule"]: row["revision"]
                for row in db.execute(
                    """SELECT d.rule,d.revision FROM review_decisions d JOIN review_sessions s
                    ON s.snapshot=d.snapshot WHERE s.trace=?""",
                    (page.trace_id,),
                )
            }
            if not actual or actual != page.revisions:
                stale.append(index)
    return stale
