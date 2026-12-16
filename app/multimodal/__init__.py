"""app.multimodal — 图像预处理、OCR、图文融合。

职责：
- 图像预处理（降噪、二值化、倾斜校正）
- 版面分析（标题栏 / 图框 / 视图区域 / 明细表切分）
- OCR（文字识别、尺寸标注提取）
- 图文融合（多视角图像特征与 OCR 文本拼接为统一表示）

依赖策略：OpenCV / PaddleOCR / Pydantic 全部可选，缺依赖时优雅降级。
"""

from . import models, ocr, preprocess

__all__ = ["models", "preprocess", "ocr"]
