"""
工程图预处理。

四个函数：deskew / enhance / rectify / resize_for_model。
全部可选 cv2，缺依赖时返回 ToolResult.fail 风格的错误结果（由调用方判 ok）。
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

from .models import PreprocessResult

# OpenCV 可选
try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
    _HAS_CV2 = True
except ImportError:
    _HAS_CV2 = False
    cv2 = None  # type: ignore
    np = None  # type: ignore


# =============================================================
# 辅助：读图像（cv2.imdecode 读 bytes 绕开中文路径）
# =============================================================


def _imread(path: str):
    if not _HAS_CV2:
        raise RuntimeError("OpenCV 未安装，无法读图像")
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(f"图像读失败：{path}")
    return img


def _imwrite(path: str, img) -> None:
    if not _HAS_CV2:
        raise RuntimeError("OpenCV 未安装")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower() or ".png"
    ok, buf = cv2.imencode(ext, img)
    if ok:
        buf.tofile(str(p))


# =============================================================
# 1. deskew —— 霍夫直线取中位角度矫正
# =============================================================


def deskew(img, *, max_angle_deg: float = 15.0) -> tuple[Optional[object], Optional[float]]:
    """矫正图像倾斜。

    Args:
        img: numpy ndarray（BGR）。
        max_angle_deg: 超过这个阈值的视为异常值扔掉。

    Returns:
        (矫正后的图像, 旋转角度 deg)。如果无法判断返回 (原 img, 0.0)。
    """
    if not _HAS_CV2:
        return img, 0.0

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)

    lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=math.pi / 180,
        threshold=80,
        minLineLength=50,
        maxLineGap=5,
    )
    if lines is None:
        return img, 0.0

    angles: list[float] = []
    for line in lines:
        x1, y1, x2, y2 = line[0]
        if x2 == x1:
            continue  # 竖线
        ang = math.degrees(math.atan2(y2 - y1, x2 - x1))
        # 只保留近水平的线（±30° 内）
        if abs(ang) < 30:
            angles.append(ang)

    if not angles:
        return img, 0.0

    # 中位角度
    angles.sort()
    median = angles[len(angles) // 2]

    # ±max_angle_deg 限幅
    if abs(median) > max_angle_deg:
        median = 0.0

    if abs(median) < 0.2:
        return img, 0.0  # 已经正

    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), median, 1.0)
    rotated = cv2.warpAffine(
        img, M, (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return rotated, median


# =============================================================
# 2. enhance —— CLAHE + fastNlMeans + medianBlur
# =============================================================


def enhance(img) -> object:
    """提高对比度 + 去高斯噪 + 去椒盐噪。返回增强后的 BGR 图像。"""
    if not _HAS_CV2:
        return img

    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)

    # CLAHE
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    l_enhanced = clahe.apply(l)
    lab = cv2.merge([l_enhanced, a, b])
    out = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

    # 高斯噪去噪
    out = cv2.fastNlMeansDenoisingColored(out, None, 10, 10, 7, 21)

    # 椒盐噪（中值滤波，奇数核）
    out = cv2.medianBlur(out, 3)
    return out


# =============================================================
# 3. rectify —— Canny + findContours + approxPolyDP 找四点透视矫正
# =============================================================


def rectify(img) -> object:
    """透视矫正：只在找到恰好 4 个角点时才生效；否则原样返回。"""
    if not _HAS_CV2:
        return img

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(gray, 50, 150)
    edges = cv2.dilate(edges, None, iterations=2)
    edges = cv2.erode(edges, None, iterations=2)

    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return img

    biggest = max(contours, key=cv2.contourArea)
    peri = cv2.arcLength(biggest, True)
    approx = cv2.approxPolyDP(biggest, 0.02 * peri, True)

    if len(approx) != 4:
        return img  # 找不到四点，原样返回

    # 排序四角成 (左上, 右上, 右下, 左下)
    pts = approx.reshape(4, 2).astype(float)
    rect = _order_points(pts)

    (tl, tr, br, bl) = rect
    w_top = math.hypot(tr[0] - tl[0], tr[1] - tl[1])
    w_bot = math.hypot(br[0] - bl[0], br[1] - bl[1])
    h_left = math.hypot(bl[0] - tl[0], bl[1] - tl[1])
    h_right = math.hypot(br[0] - tr[0], br[1] - tr[1])
    dst_w = int(max(w_top, w_bot))
    dst_h = int(max(h_left, h_right))

    dst = np.array(
        [
            [0, 0],
            [dst_w - 1, 0],
            [dst_w - 1, dst_h - 1],
            [0, dst_h - 1],
        ],
        dtype="float32",
    )
    M = cv2.getPerspectiveTransform(rect, dst)
    return cv2.warpPerspective(img, M, (dst_w, dst_h))


def _order_points(pts):
    """四个角点按 左上/右上/右下/左下 排序。"""
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]  # 左上（和最小）
    rect[2] = pts[np.argmax(s)]  # 右下（和最大）
    d = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(d)]  # 右上（差最小）
    rect[3] = pts[np.argmax(d)]  # 左下（差最大）
    return rect


# =============================================================
# 4. resize_for_model —— 长边缩到 ≤1280
# =============================================================


def resize_for_model(img, *, max_side: int = 1280) -> object:
    """长边不超过 max_side，保持纵横比。"""
    if not _HAS_CV2:
        return img
    h, w = img.shape[:2]
    longest = max(h, w)
    if longest <= max_side:
        return img
    scale = max_side / float(longest)
    new_w, new_h = int(round(w * scale)), int(round(h * scale))
    return cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)


# =============================================================
# 一条管线把以上全部串起来
# =============================================================


def run_pipeline(path: str, *, out_dir: Optional[str] = None) -> PreprocessResult:
    """一条完整预处理管线。缺 OpenCV 时直接返回原始图像占位。"""
    steps: list[str] = []

    if not _HAS_CV2:
        # 没 cv2 时返回占位（让后续调用方知道可以 skip）
        return PreprocessResult(
            image=None,
            width=0,
            height=0,
            original_path=path,
            steps_applied=["skipped_no_opencv"],
        )

    img = _imread(path)
    h_orig, w_orig = img.shape[:2]

    # 1. deskew
    img, ang = deskew(img)
    if abs(ang) >= 0.2:
        steps.append(f"deskew({ang:+.2f}°)")

    # 2. rectify
    img2 = rectify(img)
    if img2.shape[:2] != img.shape[:2]:
        steps.append("rectify")
    img = img2

    # 3. enhance
    img = enhance(img)
    steps.append("enhance")

    # 4. resize
    img = resize_for_model(img)
    if img.shape[:2] != (h_orig, w_orig):
        steps.append(f"resize→{img.shape[1]}x{img.shape[0]}")

    # 写回 out_dir（可选）
    if out_dir:
        out_path = Path(out_dir) / (Path(path).stem + "_preprocessed.png")
        _imwrite(str(out_path), img)

    h_final, w_final = img.shape[:2]
    return PreprocessResult(
        image=img,
        width=w_final,
        height=h_final,
        original_path=path,
        steps_applied=steps,
    )


__all__ = [
    "deskew",
    "enhance",
    "rectify",
    "resize_for_model",
    "run_pipeline",
    "_HAS_CV2",
]
