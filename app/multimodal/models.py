"""
多模态层输出数据模型。

依赖策略：
- pydantic 存在 → 用 pydantic BaseModel（带字段校验、model_dump）
- pydantic 不存在 → 降级为 dataclass + 轻校验

两种情况下，**调用方看到的 API 完全一致**：
    result.lines[i].text       # 字段访问
    result.lines[i].bbox       # 字段访问
    result.model_dump()        # 转 dict（pydantic 有，dataclass 降级有）
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# =============================================================
# 检测 pydantic 是否可用
# =============================================================

try:
    from pydantic import BaseModel, Field  # type: ignore

    _HAS_PYDANTIC = True
except ImportError:
    _HAS_PYDANTIC = False
    BaseModel = None  # type: ignore
    Field = None  # type: ignore


if _HAS_PYDANTIC:
    # ---------------- pydantic 路径 ----------------

    class TextLine(BaseModel):
        """OCR 识别出的一行文字。"""

        text: str
        role: str = "text"
        bbox: list[list[float]]  # [[x1,y1],[x2,y2],[x3,y3],[x4,y4]]
        confidence: float | None = Field(ge=0.0, le=1.0)
        needs_manual: bool = False  # confidence < 0.6 置 True

    class OCRResult(BaseModel):
        """OCR 完整结果。"""

        lines: list[TextLine] = Field(default_factory=list)
        image_size: tuple[int, int] = (0, 0)  # (W, H)
        source_path: str = ""
        source_kind: str = "ocr"
        elapsed_ms: int = 0

    class PreprocessResult(BaseModel):
        """预处理结果（图像以 numpy ndarray 形式持有）。"""

        image: Any = None  # numpy.ndarray 或 PIL.Image
        width: int = 0
        height: int = 0
        original_path: str = ""
        steps_applied: list[str] = Field(default_factory=list)  # 记录走了哪些 pipeline step

else:
    # ---------------- dataclass 降级路径 ----------------

    @dataclass
    class TextLine:
        text: str
        role: str = "text"
        bbox: list[list[float]] = field(default_factory=lambda: [[0.0, 0.0]] * 4)
        confidence: float | None = 0.0
        needs_manual: bool = False

        def model_dump(self) -> dict[str, Any]:
            return asdict(self)

    @dataclass
    class OCRResult:
        lines: list[TextLine] = field(default_factory=list)
        image_size: tuple[int, int] = (0, 0)
        source_path: str = ""
        source_kind: str = "ocr"
        elapsed_ms: int = 0

        def model_dump(self) -> dict[str, Any]:
            return asdict(self)

    @dataclass
    class PreprocessResult:
        image: Any = None
        width: int = 0
        height: int = 0
        original_path: str = ""
        steps_applied: list[str] = field(default_factory=list)

        def model_dump(self) -> dict[str, Any]:
            return asdict(self)


__all__ = ["TextLine", "OCRResult", "PreprocessResult"]
