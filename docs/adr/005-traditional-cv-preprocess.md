# ADR-005 · 为什么预处理用传统 CV 而非多模态模型

**日期**：2026-12-14
**状态**：采纳

## 背景

图像预处理（去噪 / 二值化 / 倾斜矫正）可以用传统 OpenCV（CLAHE / Canny / findContours），也可以让多模态模型直接识别"矫正后的文本"。

## 决策

**预处理用传统 CV**（cv2.CLAHE + fastNlMeansDenoising + findContours），多模态模型只做 OCR 识别 / 现象描述。

## 理由

| 维度 | 传统 CV | 多模态模型预处理 |
|------|---------|------------------|
| 可解释性 | 每一步有数学公式 | 黑箱 |
| 依赖成本 | opencv-python ~20MB | vision 模型 100MB+ |
| 延迟 | 10~100ms | 秒级 |
| 可控性 | deskew 的±15° 限幅可调 | 不可调 |
| 离线可用性 | CPU 可跑 | 必须有模型文件 |

## 降级策略

- cv2 可选依赖（`_HAS_CV2`），没装时 `preprocess.run_pipeline` 返回 `steps_applied=['skipped_no_opencv']` 占位。
- PaddleOCR 同样可选（`_HAS_PADDLE`），没装时走 mock OCR + `needs_manual=True`。

## 对比

如果将来遇到"极度倾斜 / 透视畸变严重"的合成图，传统 CV 的 `rectify()` 可能找不到 4 个角点（直接返回原 img），此时靠 OCR 低置信度置空 + 人工复核兜底，而不是上模型。
