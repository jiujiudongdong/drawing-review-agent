"""Compare normalized measurements, never client-supplied OCR or raw PDF contents."""

import json
from collections import defaultdict
from decimal import Decimal

from agentkit.common.db import get_db
from agentkit.data_platform.reviews import attach, review_key
from agentkit.risk_platform import Violation, fingerprint

SCHEMA = """CREATE TABLE IF NOT EXISTS review_page_features (
 trace TEXT PRIMARY KEY, document TEXT NOT NULL, page INTEGER NOT NULL, drawing TEXT, features TEXT NOT NULL
)"""


def remember_page(trace, content, page, drawing_no, checks):
    features = []
    for item in checks:
        spec = item.get("tolerance")
        if not spec or spec["issue"] or spec["unit"] != "mm" or not spec["feature"]:
            continue
        features.append({**spec, "box": next((r["box"] for r in item["references"]), [])})
    with get_db() as db:
        db.execute(SCHEMA)
        db.execute(
            "INSERT INTO review_page_features VALUES (?,?,?,?,?)",
            (
                trace,
                fingerprint(content),
                page,
                fingerprint(drawing_no.strip().upper().encode()) if drawing_no else None,
                json.dumps(features, allow_nan=False),
            ),
        )


def differences(items):
    """Compare page-level sets, excluding missing counts and repeated views."""
    by_page = defaultdict(set)
    counts = defaultdict(set)
    for page, s in items:
        by_page[page].add(tuple(Decimal(s[k]) for k in ("nominal", "upper", "lower")))
        if s["count"] is not None:
            counts[page].add(s["count"])
    issues = []
    if len({frozenset(v) for v in by_page.values()}) > 1:
        low = max(Decimal(s["minimum"]) for _, s in items)
        high = min(Decimal(s["maximum"]) for _, s in items)
        if all(len(v) == 1 for v in by_page.values()) and low > high:
            issues.append("尺寸允许范围没有交集")
        else:
            issues.append("公称尺寸或偏差不同")
    if len({frozenset(v) for v in counts.values()}) > 1:
        issues.append("标注数量不同")
    return issues


def compare(traces, trace):
    with get_db() as db:
        db.execute(SCHEMA)
        rows = db.execute(
            "SELECT f.*,s.snapshot FROM review_page_features f JOIN review_sessions s ON f.trace=s.trace WHERE f.trace IN ("
            + ",".join("?" for _ in traces)
            + ") ORDER BY f.page",
            traces,
        ).fetchall()
    if (
        len(rows) != len(traces)
        or len({r["page"] for r in rows}) != len(rows)
        or len({r["document"] for r in rows}) != 1
    ):
        raise Violation("PAGE_MISMATCH", "仅可比较同一份文件中的不同已审页面", 422)
    groups = defaultdict(list)
    for row in rows:
        for spec in json.loads(row["features"]):
            groups[(row["drawing"], spec["feature"], spec["diameter"])].append((row["page"], spec))
    checks = []
    comparable = 0
    for (drawing, tag, diameter), items in groups.items():
        if len({page for page, _ in items}) < 2:
            continue
        comparable += 1
        issues = differences(items)
        if not issues:
            continue
        refs = []
        for page, spec in items:
            count = str(spec["count"]) + "×" if spec["count"] else ""
            size = count + ("Ø" if diameter else "") + spec["nominal"]
            refs.append(
                {
                    "page": page,
                    "box": spec["box"],
                    "text": f"第 {page} 页 · {size} mm，范围 {spec['minimum']} 至 {spec['maximum']} mm",
                }
            )
        checks.append(
            {
                "rule_id": f"CONFLICT-PAGE-{len(checks) + 1:03d}",
                "label": f"跨页特征 {tag} 标注不一致",
                "references": refs,
                "source": "跨页毫米标注比对",
                "issues": issues,
                "suggestion": "、".join(issues)
                + "。"
                + ("图号均未识别，请先核实图纸归属。" if not drawing else "")
                + "请确认特征对应关系及版次，再核对尺寸、偏差和数量。",
            }
        )
    checks.sort(key=lambda c: "尺寸允许范围没有交集" not in c["issues"])
    key = review_key(rows[0]["document"].encode(), 0, [r["snapshot"] for r in rows], checks)
    restored = attach(key, checks, trace) if checks else 0
    return {
        "pages": [r["page"] for r in rows],
        "checks": checks,
        "restored": restored,
        "comparable": comparable,
    }
