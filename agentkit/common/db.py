"""

轻量关系库封装（本地 SQLite）。



生产环境替换为 Postgres + asyncpg 时，保持 get_db() 返回连接 / Session 的接口不变。



———————————————————————————————————————————————

来源：共享平台层 agentkit/common/db.py（原名 platform）

复用方式：直接复制（见项目根 README.md）

———————————————————————————————————————————————

"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def _resolve_path(path: str) -> str:
    """解析路径：相对路径基于项目根目录，确保父目录存在。"""

    p = Path(path)

    if not p.is_absolute():
        # 相对于项目根（agentkit/ 的上一级）

        project_root = Path(__file__).resolve().parent.parent.parent

        p = project_root / p

    p.parent.mkdir(parents=True, exist_ok=True)

    return str(p)


@contextmanager
def get_db(path: str | None = None) -> Iterator[sqlite3.Connection]:
    """获取一个 SQLite 连接（上下文管理器，自动 commit / close）。



    Args:

        path: 数据库文件路径。缺省时使用环境变量 SQLITE_PATH 或 data/app.db。



    Yields:

        sqlite3.Connection: 已启用 row_factory 的连接。

    """

    if path is None:
        path = os.environ.get("SQLITE_PATH", "data/app.db")

    resolved = _resolve_path(path)

    conn = sqlite3.connect(resolved)

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA journal_mode = WAL;")

    conn.execute("PRAGMA foreign_keys = ON;")

    try:
        yield conn

        conn.commit()

    except Exception:
        conn.rollback()

        raise

    finally:
        conn.close()
