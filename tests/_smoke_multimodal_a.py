"""
多模态 A 冒烟：import + pipeline 缺依赖降级 + OCR mock。
"""

import sys

sys.path.insert(0, ".")

from app.multimodal import ocr, preprocess
from app.multimodal.models import OCRResult, PreprocessResult, TextLine

_P = 0
_F = 0
_FS: list[str] = []


def _t(name: str, cond: bool, detail: str = ""):
    global _P, _F
    if cond:
        _P += 1
        print(f"  OK  {name}")
    else:
        _F += 1
        _FS.append(name)
        print(f"  FAIL {name} — {detail}")


print("\n=== 1. 模块导入 ===")
_t("preprocess 导入成功", True)
_t("ocr 导入成功", True)
_t(
    "models 三个 dataclass 可实例化",
    all([TextLine(text="a", bbox=[[0, 0]] * 4, confidence=0.9), OCRResult(), PreprocessResult()]),
)

print("\n=== 2. models 字段访问 / model_dump ===")
tl = TextLine(text="hello", bbox=[[0, 0], [10, 0], [10, 20], [0, 20]], confidence=0.85)
_t("字段访问 text", tl.text == "hello")
_t("bbox 长度 4", len(tl.bbox) == 4)
_t("model_dump 是 dict", isinstance(tl.model_dump(), dict))

print("\n=== 3. preprocess 缺 OpenCV 降级 ===")
# 用 run_pipeline 走占位路径（合成图是 SVG，无法用 cv2 读）
from unittest.mock import patch

with patch.object(preprocess, "_HAS_CV2", False):
    result = preprocess.run_pipeline("data/synthetic/synthetic_drawing_001.svg")
_t("返回 PreprocessResult", isinstance(result, PreprocessResult))
_t("steps_applied 含 skipped_no_opencv", "skipped_no_opencv" in result.steps_applied)

print("\n=== 4. OCR mock 降级（没装 PaddleOCR）===")
r = ocr.recognize(None, source_path="test.svg")
_t("返回 OCRResult", isinstance(r, OCRResult))
_t("至少 3 条 mock lines", len(r.lines) >= 3)

print("\n=== 5. 低置信度置空 + needs_manual ===")
# 直接调用 _filter_low_confidence 测试过滤逻辑
from app.multimodal.ocr import LOW_CONF_THRESHOLD, _filter_low_confidence

lines = [
    TextLine(text="good", bbox=[[0, 0]] * 4, confidence=0.90),
    TextLine(text="bad", bbox=[[0, 0]] * 4, confidence=0.30),
    TextLine(text="edge", bbox=[[0, 0]] * 4, confidence=LOW_CONF_THRESHOLD - 0.01),
]
_filter_low_confidence(lines)
_t("0.90 保留", lines[0].text == "good" and not lines[0].needs_manual)
_t("0.30 置空 + needs_manual", lines[1].text == "" and lines[1].needs_manual)
_t("阈值下 0.59 置空", lines[2].text == "" and lines[2].needs_manual)

print("\n=== 6. OCRResult model_dump ===")
d = r.model_dump()
_t("返回 dict", isinstance(d, dict))
_t("含 lines 字段", "lines" in d)

print("\n=== 7. preprocess 函数在 cv2 可用时才 import ===")
_t("_HAS_CV2 是 bool", isinstance(preprocess._HAS_CV2, bool))
_t("_HAS_PADDLE 是 bool", isinstance(ocr._HAS_PADDLE, bool))

print("\n" + "=" * 60)
print(f"  PASSED: {_P}  /  FAILED: {_F}")
if _FS:
    print(f"  FAILURES: {_FS}")
print("=" * 60)
sys.exit(0 if _F == 0 else 1)
