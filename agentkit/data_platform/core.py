"""

agentkit.data_platform — 数据中台。



**诚实来源说明**：dispatch-agent 仓库的 data_platform/ 仅含空 __init__.py（未提交实现），

这里自建最小可用骨架，复用共享平台层的 agentkit.common.db.get_db 作持久化底座。



职责：

1. ingest() — 接收 DrawingElements + OCRResult，写入 SQLite

2. parser — 把 multimodal 输出解析为平台统一 schema（追加图片分支，不是文本专属）

3. query() — 按 trace_id / drawing_no / 日期范围检索

"""

from __future__ import annotations

import json
import time
from typing import Any

# =============================================================

# 1. Schema 定义（与共享平台层约定格式对齐）

# =============================================================


SCHEMA_NAME = "drawing_review_v1"

SCHEMA_FIELDS: list[str] = [
    "record_id",
    "trace_id",
    "drawing_no",
    "drawing_name",
    "source_path",
    "image_width",
    "image_height",
    "title_block_json",
    "dimensions_json",
    "parts_list_json",
    "part_numbers_json",
    "raw_ocr_lines",
    "created_at",
]


# =============================================================

# 2. SQLite 建表（幂等）

# =============================================================


_SCHEMA_SQL = f"""

CREATE TABLE IF NOT EXISTS {SCHEMA_NAME} (

    record_id        INTEGER PRIMARY KEY AUTOINCREMENT,

    trace_id         TEXT NOT NULL,

    drawing_no       TEXT,

    drawing_name     TEXT,

    source_path      TEXT NOT NULL,

    image_width      INTEGER DEFAULT 0,

    image_height     INTEGER DEFAULT 0,

    title_block_json TEXT NOT NULL DEFAULT '{{}}',

    dimensions_json  TEXT NOT NULL DEFAULT '[]',

    parts_list_json  TEXT NOT NULL DEFAULT '[]',

    part_numbers_json TEXT NOT NULL DEFAULT '[]',

    raw_ocr_lines    TEXT NOT NULL DEFAULT '[]',

    created_at       INTEGER NOT NULL

);

CREATE INDEX IF NOT EXISTS idx_dr_trace ON {SCHEMA_NAME}(trace_id);

CREATE INDEX IF NOT EXISTS idx_dr_drawing ON {SCHEMA_NAME}(drawing_no);

CREATE INDEX IF NOT EXISTS idx_dr_created ON {SCHEMA_NAME}(created_at);

"""


def init_schema() -> None:
    """创建 schema（幂等）。"""

    from agentkit.common.db import get_db

    with get_db() as conn:
        conn.executescript(_SCHEMA_SQL)


# =============================================================

# 3. Parser：接收 DrawingElements + OCRResult → 平台统一 schema

#    （追加了图片分支，不是文本专属）

# =============================================================


def parse(elements: Any, ocr_result: Any | None = None) -> dict[str, Any]:
    """把 app.multimodal.extract.DrawingElements 解析成平台统一结构。"""

    tb = elements.title_block

    out = {
        "source_path": elements.source_path,
        "title_block_json": tb.model_dump() if tb else {},
        "dimensions_json": [d.model_dump() for d in elements.dimensions],
        "parts_list_json": [p.model_dump() for p in elements.parts_list],
        "part_numbers_json": [p.model_dump() for p in elements.part_numbers],
        "drawing_no": tb.drawing_no if tb else None,
        "drawing_name": tb.drawing_name if tb else None,
    }

    if ocr_result is not None:
        out["image_width"] = ocr_result.image_size[0] if ocr_result.image_size else 0

        out["image_height"] = ocr_result.image_size[1] if ocr_result.image_size else 0

        out["raw_ocr_lines"] = [ln.text for ln in ocr_result.lines if ln.text]

    return out


# =============================================================

# 4. 入库

# =============================================================


def ingest(parsed: dict[str, Any], trace_id: str) -> str:
    """写入一条解析结果。返回新 record_id。"""

    from agentkit.common.db import get_db

    init_schema()

    with get_db() as conn:
        cur = conn.execute(
            f"""

            INSERT INTO {SCHEMA_NAME}

                (trace_id, drawing_no, drawing_name, source_path,

                 image_width, image_height,

                 title_block_json, dimensions_json, parts_list_json,

                 part_numbers_json, raw_ocr_lines, created_at)

            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

            """,
            (
                trace_id,
                parsed.get("drawing_no"),
                parsed.get("drawing_name"),
                parsed.get("source_path", ""),
                parsed.get("image_width", 0),
                parsed.get("image_height", 0),
                json.dumps(parsed.get("title_block_json", {}), ensure_ascii=False),
                json.dumps(parsed.get("dimensions_json", []), ensure_ascii=False),
                json.dumps(parsed.get("parts_list_json", []), ensure_ascii=False),
                json.dumps(parsed.get("part_numbers_json", []), ensure_ascii=False),
                json.dumps(parsed.get("raw_ocr_lines", []), ensure_ascii=False),
                int(time.time()),
            ),
        )

        return str(cur.lastrowid) or ""


# =============================================================

# 5. 检索

# =============================================================


def query_by_trace(trace_id: str) -> list[dict[str, Any]]:

    from agentkit.common.db import get_db

    init_schema()

    with get_db() as conn:
        cur = conn.execute(
            f"SELECT * FROM {SCHEMA_NAME} WHERE trace_id = ? ORDER BY created_at ASC",
            (trace_id,),
        )

        rows = cur.fetchall()

        cols = [d[0] for d in cur.description] if cur.description else []

    out = []

    for r in rows:
        row = dict(zip(cols, r, strict=False))

        row["title_block_json"] = json.loads(row["title_block_json"])

        row["dimensions_json"] = json.loads(row["dimensions_json"])

        row["parts_list_json"] = json.loads(row["parts_list_json"])

        row["part_numbers_json"] = json.loads(row["part_numbers_json"])

        row["raw_ocr_lines"] = json.loads(row["raw_ocr_lines"])

        out.append(row)

    return out


__all__ = [
    "SCHEMA_NAME",
    "SCHEMA_FIELDS",
    "init_schema",
    "parse",
    "ingest",
    "query_by_trace",
]
