"""
运行时配置。

所有字段通过环境变量或构造参数注入，禁止在函数体写死。
生产环境切换时，仅需替换 .env / 环境变量值，接口保持不变。

———————————————————————————————————————————————
来源：dispatch-agent/agentkit/common/config.py（原名 platform）
复用方式：直接复制（见项目根 README.md）
———————————————————————————————————————————————
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    # 生产环境或未安装 python-dotenv 时，直接依赖系统环境变量即可。
    # RunConfig 所有字段均有 default，无 dotenv 不会导致 import 失败。
    pass


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
    """读取环境变量，缺失时返回 default。"""
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    v = os.environ.get(name)
    return int(v) if v is not None else default


def _env_float(name: str, default: float) -> float:
    v = os.environ.get(name)
    return float(v) if v is not None else default


def _env_bool(name: str, default: bool = False) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class RunConfig:
    """一次审图调用的完整配置。

    所有字段均可通过 .env 覆盖；构造函数直接传参时以参数为准。
    """

    # —— 检索参数 ——
    top_k: int = field(default_factory=lambda: _env_int("TOP_K", 5))
    threshold: float = field(default_factory=lambda: _env_float("THRESHOLD", 0.5))

    # —— 生成参数 ——
    temperature: float = field(default_factory=lambda: _env_float("TEMPERATURE", 0.7))
    seed: int = field(default_factory=lambda: _env_int("SEED", 42))

    # —— 模型 / 提示词 ——
    model_name: str = field(default_factory=lambda: _env("MODEL_NAME", "qwen2.5:7b-instruct"))
    prompt_version: str = field(default_factory=lambda: _env("PROMPT_VERSION", "v1"))

    # —— 追踪 ——
    trace_id: Optional[str] = field(default_factory=lambda: _env("TRACE_ID", None))

    # —— 多模态 ——
    vision_model: str = field(
        default_factory=lambda: _env("VISION_MODEL", "qwen2.5-vl:7b")
    )
    ocr_engine: str = field(default_factory=lambda: _env("OCR_ENGINE", "paddleocr"))

    # —— 多模态追加（审图专用，不改既有字段） ——
    image_max_side: int = field(
        default_factory=lambda: _env_int("IMAGE_MAX_SIDE", 1280)
    )
    ocr_conf_threshold: float = field(
        default_factory=lambda: _env_float("OCR_CONF_THRESHOLD", 0.6)
    )

    # —— 本地轻量模式路径（生产替换为服务端地址） ——
    ollama_base_url: str = field(
        default_factory=lambda: _env("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    )
    qdrant_path: str = field(
        default_factory=lambda: _env("QDRANT_PATH", "data/qdrant")
    )
    sqlite_path: str = field(
        default_factory=lambda: _env("SQLITE_PATH", "data/app.db")
    )

    def as_env_dict(self) -> dict[str, str]:
        """导出为可打印的环境变量字典（不含敏感信息）。"""
        return {
            "TOP_K": str(self.top_k),
            "THRESHOLD": str(self.threshold),
            "TEMPERATURE": str(self.temperature),
            "SEED": str(self.seed),
            "MODEL_NAME": self.model_name,
            "VISION_MODEL": self.vision_model,
            "OCR_ENGINE": self.ocr_engine,
            "IMAGE_MAX_SIDE": str(self.image_max_side),
            "OCR_CONF_THRESHOLD": str(self.ocr_conf_threshold),
            "PROMPT_VERSION": self.prompt_version,
            "OLLAMA_BASE_URL": self.ollama_base_url,
            "QDRANT_PATH": self.qdrant_path,
            "SQLITE_PATH": self.sqlite_path,
        }
