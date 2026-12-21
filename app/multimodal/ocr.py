"""
OCR 识别。

- PaddleOCR 可选依赖；没装时降级为 mock 实现
- confidence < 0.6 的行 → text 置空 + needs_manual=True
- 编号类信息**只以 OCR 结果为准**，禁止视觉模型推断数字
"""

from __future__ import annotations

from typing import Any

from .models import OCRResult, TextLine

# PaddleOCR 可选
try:
    from paddleocr import PaddleOCR  # type: ignore

    _HAS_PADDLE = True
except ImportError:
    _HAS_PADDLE = False
    PaddleOCR = None  # type: ignore


# =============================================================
# 全局 OCR 实例（懒加载）
# =============================================================

_ocr_instance: Any = None


def _get_ocr() -> Any | None:
    global _ocr_instance
    if _HAS_PADDLE and _ocr_instance is None:
        try:
            _ocr_instance = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
        except Exception:
            _ocr_instance = None
    return _ocr_instance


# =============================================================
# 置信度阈值
# =============================================================

LOW_CONF_THRESHOLD = 0.6


def _filter_low_confidence(lines: list[TextLine]) -> list[TextLine]:
    """低于阈值的 text 置空并标记 needs_manual=True。"""
    for ln in lines:
        if ln.confidence < LOW_CONF_THRESHOLD:
            ln.text = ""
            ln.needs_manual = True
    return lines


# =============================================================
# 主入口
# =============================================================


def recognize(image, *, source_path: str = "") -> OCRResult:
    """对图像跑 OCR。

    Args:
        image: numpy ndarray (BGR) 或文件路径。
        source_path: 可选，记录来源。

    Returns:
        OCRResult。依赖缺失时返回空 lines + needs_manual=True 标记。
    """
    import time

    start = time.perf_counter()

    if _HAS_PADDLE:
        ocr = _get_ocr()
        if ocr is None:
            return _mock_result(source_path, start, reason="paddleocr_init_failed")

        try:
            raw = ocr.ocr(image, cls=True)
        except Exception as e:
            return _mock_result(source_path, start, reason=f"ocr_exception:{e}")

        lines: list[TextLine] = []
        if raw and raw[0]:
            for item in raw[0]:
                # item 结构：[bbox, (text, conf)]
                try:
                    bbox = [[float(p[0]), float(p[1])] for p in item[0]]
                    text, conf = item[1]
                    lines.append(
                        TextLine(
                            text=str(text),
                            bbox=bbox,
                            confidence=float(conf),
                            needs_manual=False,
                        )
                    )
                except (IndexError, TypeError, ValueError):
                    continue
        _filter_low_confidence(lines)

        img_h, img_w = image.shape[:2] if hasattr(image, "shape") else (0, 0)
        elapsed = int((time.perf_counter() - start) * 1000)
        return OCRResult(
            lines=lines,
            image_size=(img_w, img_h),
            source_path=source_path,
            elapsed_ms=elapsed,
        )

    # === mock 降级（没装 PaddleOCR）===
    return _mock_result(source_path, start, reason="paddleocr_not_installed")


def _mock_result(source_path: str, start_time: float, *, reason: str) -> OCRResult:
    """缺依赖 / 初始化失败时的占位结果。

    用 needs_manual=True 标记，调用方可据此判断"这不是真实 OCR"。
    """
    import time

    elapsed = int((time.perf_counter() - start_time) * 1000)

    mock_lines: list[TextLine]
    if reason == "paddleocr_not_installed":
        # 给几条典型的"工程图场景"示意文字，方便端到端测试
        mock_lines = [
            TextLine(
                text="MOCK OCR", bbox=[[10, 10], [100, 10], [100, 30], [10, 30]], confidence=0.95
            ),
            TextLine(
                text="SYNTHETIC DRAWING",
                bbox=[[10, 40], [150, 40], [150, 60], [10, 60]],
                confidence=0.92,
            ),
            TextLine(
                text="2026-12-14", bbox=[[10, 70], [90, 70], [90, 90], [10, 90]], confidence=0.88
            ),
            TextLine(
                text="低置信度示例",
                bbox=[[10, 100], [100, 100], [100, 120], [10, 120]],
                confidence=0.45,
                needs_manual=True,
            ),
        ]
    else:
        mock_lines = []

    return OCRResult(
        lines=mock_lines,
        source_kind="mock",
        image_size=(0, 0),
        source_path=source_path,
        elapsed_ms=elapsed,
    )


__all__ = ["recognize", "LOW_CONF_THRESHOLD", "_HAS_PADDLE"]
