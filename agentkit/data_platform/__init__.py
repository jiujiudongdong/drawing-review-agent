"""
agentkit.data_platform — 数据中台。

**来源说明**：dispatch-agent/agentkit/data_platform/ 仅含空 __init__.py（未提交实现），
本仓库自建最小可用实现，复用 dispatch-agent 的 common.db.get_db 作持久化底座。

核心模块：core.py — schema 定义、parser（追加图片分支）、ingest、query
"""

from . import core

__all__ = ["core"]
