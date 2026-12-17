"""
合成工程图生成器（纯标准库版）。

生成 20~30 张不含任何真实企业信息的工程图示意图，用于审图 Agent 的开发和评测。
每张图包含：图框、标题栏、1-3 个视图、若干尺寸标注、元件编号、明细表。

本脚本仅依赖 Python 标准库（xml.etree.ElementTree），**无需 pip install**。
输出格式：SVG（矢量工程图标准格式，可直接用浏览器 / Inkscape 打开）。

全部内容为程序随机合成，不复制任何真实图纸，不包含任何企业名、私有编号或真实项目。

公开国标号可引用：
- GB/T 4458.4-2003  机械制图 尺寸注法
- GB/T 16675.2-2012 技术制图 简化表示法 第 2 部分：尺寸注法
"""

from __future__ import annotations

import argparse
import random
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# —— 随机种子（可复现） ——
DEFAULT_SEED = 20261214

# —— 图纸参数池 ——
_PART_NAMES = [
    "阶梯轴",
    "法兰盘",
    "支架",
    "盖板",
    "壳体",
    "底板",
    "横梁",
    "齿轮毛坯",
    "滑块",
    "弹簧座",
    "轴套",
    "连接板",
    "轴承座",
    "支座",
    "托架",
    "底座",
    "连杆",
    "摇臂",
    "凸轮",
    "导向块",
]

_MATERIALS = [
    "Q235A",
    "45#",
    "HT200",
    "Al 6061",
    "SS 304",
    "Brass H62",
    "40Cr",
    "PA66",
    "ABS",
    "橡胶",
]

_SCALES = ["1:1", "1:2", "1:5", "1:10", "2:1", "5:1"]
_VIEW_CODES = ["主视", "正视", "俯视", "侧视"]
_STANDARDS = ["GB/T 4458.4-2003", "GB/T 16675.2-2012", "GB/T 4458.6-2003"]

# A3 尺寸（mm → SVG user units 1:1）
_A3_W, _A3_H = 420, 297
_TITLEBAR_W, _TITLEBAR_H = 140, 40


def _new_svg(w: int, h: int) -> ET.Element:
    """创建一个 A3 横向 SVG 根元素。"""
    svg = ET.Element(
        "svg",
        attrib={
            "xmlns": "http://www.w3.org/2000/svg",
            "xmlns:xlink": "http://www.w3.org/1999/xlink",
            "width": f"{w}",
            "height": f"{h}",
            "viewBox": f"0 0 {w} {h}",
            "style": "background: white;",
        },
    )
    # 共用样式
    style = ET.SubElement(svg, "style")
    style.text = """
    .outer  { stroke: black; stroke-width: 1.8; fill: none; }
    .inner  { stroke: black; stroke-width: 0.6; fill: none; }
    .frame  { stroke: black; stroke-width: 0.8; fill: none; }
    .dim    { stroke: black; stroke-width: 0.3; fill: none; }
    .text   { font-family: "SimHei","Microsoft YaHei","WenQuanYi Micro Hei",sans-serif; fill: black; }
    .text-sm { font-family: "SimHei","Microsoft YaHei","WenQuanYi Micro Hei",sans-serif; fill: black; font-size: 6; }
    .text-lg { font-family: "SimHei","Microsoft YaHei","WenQuanYi Micro Hei",sans-serif; fill: black; font-weight: bold; }
    .hatch  { stroke: #888; stroke-width: 0.2; }
    .hidden { stroke: black; stroke-width: 0.3; stroke-dasharray: 3,2; fill: none; }
    .gray   { fill: #888; }
    """
    return svg


def _text(
    svg: ET.Element,
    x: float,
    y: float,
    s: str,
    size: int = 7,
    *,
    anchor: str = "middle",
    extra_class: str = "",
) -> None:
    """往 SVG 里加一段文本。"""
    cls = f"text-sm {extra_class}" if size <= 6 else f"text {extra_class}"
    if size >= 9:
        cls = f"text-lg {extra_class}"
    ET.SubElement(
        svg,
        "text",
        attrib={
            "x": f"{x}",
            "y": f"{y}",
            "text-anchor": anchor,
            "dominant-baseline": "middle",
            "font-size": f"{size}",
            "class": cls,
        },
    ).text = s


def _rect(svg: ET.Element, x: float, y: float, w: float, h: float, cls: str = "frame") -> None:
    ET.SubElement(
        svg,
        "rect",
        attrib={"x": f"{x}", "y": f"{y}", "width": f"{w}", "height": f"{h}", "class": cls},
    )


def _line(svg: ET.Element, x1: float, y1: float, x2: float, y2: float, cls: str = "inner") -> None:
    ET.SubElement(
        svg,
        "line",
        attrib={"x1": f"{x1}", "y1": f"{y1}", "x2": f"{x2}", "y2": f"{y2}", "class": cls},
    )


def _circle(svg: ET.Element, cx: float, cy: float, r: float, cls: str = "frame") -> None:
    ET.SubElement(
        svg,
        "circle",
        attrib={"cx": f"{cx}", "cy": f"{cy}", "r": f"{r}", "class": cls},
    )


# ============================================================
# 绘制基元
# ============================================================


def _draw_frame(svg: ET.Element) -> None:
    """外粗框 + 内细框，留 5mm 边距。"""
    _rect(svg, 0, 0, _A3_W, _A3_H, "outer")
    m = 5
    _rect(svg, m, m, _A3_W - 2 * m, _A3_H - 2 * m, "inner")


def _draw_titlebar(
    svg: ET.Element,
    *,
    offset_x: float,
    offset_y: float,
    part_name: str,
    scale: str,
    drawing_no: str,
    version: str,
    date: str,
    view_code: str,
) -> None:
    """标题栏（140×40）：上 16 为部件名，下 24 拆成「标签行 + 值行」五列。"""
    _rect(svg, offset_x, offset_y, _TITLEBAR_W, _TITLEBAR_H, "frame")

    # 横向分带：0-16 部件名 / 16-28 标签 / 28-40 值
    name_h, label_h = 16, 12
    y_label = offset_y + name_h
    y_value = y_label + label_h
    _line(svg, offset_x, y_label, offset_x + _TITLEBAR_W, y_label)
    _line(svg, offset_x, y_value, offset_x + _TITLEBAR_W, y_value)

    # 竖线列宽（从左到右，合计 140），按累计偏移求每格中心
    cols = [20, 40, 14, 24, 42]
    xs = [offset_x]
    for c in cols:
        xs.append(xs[-1] + c)
        _line(svg, xs[-1], y_label, xs[-1], offset_y + _TITLEBAR_H)

    labels = ["比例", "图号", "版本", "视图", "日期"]
    values = [scale, drawing_no, version, view_code, date]
    for i, (label, val) in enumerate(zip(labels, values, strict=True)):
        cx = (xs[i] + xs[i + 1]) / 2
        _text(svg, cx, y_label + label_h / 2, label, 6)
        _text(svg, cx, y_value + label_h / 2, val, 7)

    # 部件名独占上带，居中
    _text(svg, offset_x + _TITLEBAR_W / 2, offset_y + name_h / 2, part_name, 9)


def _draw_main_view(svg: ET.Element, cx: float, cy: float, rng: random.Random) -> str:
    """画主视图，返回形状类型名（用于尺寸标注定位）。"""
    shape_type = rng.choice(["rect", "l_shape", "rect_with_hole", "step_bar"])
    lw = rng.randint(60, 120)
    lh = rng.randint(40, 80)

    if shape_type == "rect":
        _rect(svg, cx - lw / 2, cy - lh / 2, lw, lh, "frame")

    elif shape_type == "l_shape":
        t = rng.randint(12, 24)
        _rect(svg, cx - lw / 2, cy - lh / 2, lw, lh, "frame")
        # 内挖形成 L
        hole_w = lw / 3
        _rect(svg, cx - lw / 2 + lw - hole_w, cy - lh / 2 + t, hole_w, lh - t, "frame")

    elif shape_type == "rect_with_hole":
        _rect(svg, cx - lw / 2, cy - lh / 2, lw, lh, "frame")
        _circle(svg, cx, cy, rng.randint(8, 18), "frame")

    else:  # step_bar
        segs = rng.randint(2, 4)
        seg_w = lw / segs
        for i in range(segs):
            h = rng.randint(20, lh)
            _rect(svg, cx - lw / 2 + i * seg_w, cy - h / 2, seg_w, h, "frame")

    return shape_type


def _draw_top_view(svg: ET.Element, cx: float, cy: float, rng: random.Random) -> None:
    w = rng.randint(60, 120)
    h = rng.randint(30, 50)
    _rect(svg, cx - w / 2, cy - h / 2, w, h, "frame")
    if rng.random() < 0.5:
        _line(svg, cx - w / 4, cy - h / 2, cx - w / 4, cy + h / 2, "hidden")


def _draw_section_view(svg: ET.Element, cx: float, cy: float, rng: random.Random) -> None:
    w = rng.randint(50, 90)
    h = rng.randint(40, 70)
    _rect(svg, cx - w / 2, cy - h / 2, w, h, "frame")
    # 45° 剖面线
    step = 4
    for dx in range(-h, int(w + h), step):
        _line(
            svg,
            cx - w / 2 + dx,
            cy - h / 2,
            cx - w / 2 + dx + h,
            cy + h / 2,
            "hatch",
        )


def _draw_dimension(svg: ET.Element, x1: float, y1: float, x2: float, y2: float, val: str) -> None:
    """线性尺寸：两端短竖线 + 中间数值。"""
    # 尺寸线（平行）
    _line(svg, x1, y1, x2, y2, "dim")
    # 两端箭头（短斜杠代替）
    dx, dy = x2 - x1, y2 - y1
    length = (dx * dx + dy * dy) ** 0.5 or 1
    nx, ny = -dy / length, dx / length  # 法向量
    h = 3
    _line(svg, x1 + nx * h, y1 + ny * h, x1 - nx * h, y1 - ny * h, "dim")
    _line(svg, x2 + nx * h, y2 + ny * h, x2 - nx * h, y2 - ny * h, "dim")
    # 偏移标签
    ox, oy = nx * 5, ny * 5
    mx, my = (x1 + x2) / 2 + ox, (y1 + y2) / 2 + oy
    _text(svg, mx, my, val, 6)


def _draw_hole_dimension(svg: ET.Element, cx: float, cy: float, dia: str) -> None:
    _text(svg, cx + 18, cy + 8, f"φ{dia}", 6, anchor="start")
    _line(svg, cx + 4, cy + 4, cx + 14, cy + 6, "dim")


def _draw_part_number(svg: ET.Element, x: float, y: float, num: int) -> None:
    """圆圈里的元件编号 + 引线。"""
    _circle(svg, x, y, 4, "frame")
    _text(svg, x, y, str(num), 6)
    _line(svg, x + 4, y, x + 18, y + 12, "dim")


def _draw_parts_list(
    svg: ET.Element,
    *,
    x0: float,
    y0: float,
    width: float,
    rows: list[tuple[int, str, int, str]],
) -> None:
    """明细表：表头在上、逐行向下；列中心按累计偏移计算。"""
    col_w = [16, width - 66, 16, 34]
    row_h = 7
    total_h = row_h * (len(rows) + 1)

    _rect(svg, x0, y0, width, total_h, "frame")

    # 竖线 + 表头
    headers = ["序号", "名称", "数量", "材料"]
    xs = [x0]
    for i, hdr in enumerate(headers):
        xs.append(xs[-1] + col_w[i])
        if i < len(headers) - 1:
            _line(svg, xs[-1], y0, xs[-1], y0 + total_h, "inner")
        _text(svg, (xs[i] + xs[i + 1]) / 2, y0 + row_h / 2, hdr, 6)

    # 横线（表头下边线 + 每行底线）
    for r in range(len(rows) + 1):
        yy = y0 + row_h * (r + 1)
        _line(svg, x0, yy, x0 + width, yy, "inner")

    # 数据行
    for r, (no, name, qty, mat) in enumerate(rows):
        yy = y0 + row_h * (r + 1.5)
        vals = [str(no), name, str(qty), mat]
        for i, v in enumerate(vals):
            _text(svg, (xs[i] + xs[i + 1]) / 2, yy, v, 6)


# ============================================================
# 单张图纸绘制
# ============================================================


def _generate_one(
    out_dir: Path,
    index: int,
    rng: random.Random,
) -> Path:
    """画一张 A3 横向合成工程图，返回写出的 SVG 路径。"""
    svg = _new_svg(_A3_W, _A3_H)

    # —— 图纸级随机字段 ——
    part_name = rng.choice(_PART_NAMES)
    scale = rng.choice(_SCALES)
    drawing_no = f"SAMPLE-{index:03d}"
    version = rng.choice(["A", "B", "C"])
    date = f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
    view_code = rng.choice(_VIEW_CODES)
    standard = rng.choice(_STANDARDS)

    _draw_frame(svg)

    # 标题栏（右上角）
    title_x = _A3_W - _TITLEBAR_W - 5
    title_y = 5
    _draw_titlebar(
        svg,
        offset_x=title_x,
        offset_y=title_y,
        part_name=part_name,
        scale=scale,
        drawing_no=drawing_no,
        version=version,
        date=date,
        view_code=view_code,
    )

    # 主视图（左上）
    _draw_main_view(svg, 110, 175, rng)

    # 可选附加视图
    if rng.random() < 0.6:
        _draw_top_view(svg, 280, 195, rng)
    if rng.random() < 0.45:
        _draw_section_view(svg, 125, 80, rng)

    # 尺寸标注
    dims = rng.randint(3, 6)
    for _ in range(dims):
        x1 = rng.randint(30, 180)
        y1 = rng.randint(90, 230)
        dx = rng.randint(30, 80)
        x2 = min(x1 + dx, 200)
        val = f"{rng.randint(10, 200)}"
        _draw_dimension(svg, x1, y1, x2, y1, val)

    # 直径标注
    if rng.random() < 0.55:
        cx, cy = rng.randint(50, 160), rng.randint(150, 210)
        dia = str(rng.choice([5, 6, 8, 10, 12, 16, 20, 25]))
        _draw_hole_dimension(svg, cx, cy, dia)

    # 元件编号 + 明细表
    n_parts = rng.randint(2, 5)
    parts_rows: list[tuple[int, str, int, str]] = []
    used: set[str] = set()
    for k in range(1, n_parts + 1):
        nm = rng.choice(_PART_NAMES)
        while nm in used:
            nm = rng.choice(_PART_NAMES)
        used.add(nm)
        mat = rng.choice(_MATERIALS)
        qty = rng.choice([1, 1, 2, 3, 4])
        parts_rows.append((k, nm, qty, mat))
        px = rng.randint(60, 220)
        py = rng.randint(150, 230)
        _draw_part_number(svg, px, py, k)

    # 明细表（标题栏左侧，顶边对齐）
    pl_x = title_x - 120
    pl_y = 5
    _draw_parts_list(svg, x0=pl_x, y0=pl_y, width=120, rows=parts_rows)

    # 公开国标说明（图面左下角，灰色小字）
    _text(svg, 15, _A3_H - 12, f"按 {standard} 绘制", 6, anchor="start", extra_class="gray")

    # 写文件
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"synthetic_drawing_{index:03d}.svg"
    tree = ET.ElementTree(svg)
    ET.indent(tree, space="  ")
    tree.write(out_path, encoding="utf-8", xml_declaration=True)
    return out_path


# ============================================================
# CLI
# ============================================================


def main() -> int:
    parser = argparse.ArgumentParser(description="生成合成工程图（纯标准库，无需 pip install）")
    parser.add_argument(
        "-n",
        "--count",
        type=int,
        default=25,
        help="生成数量（默认 25，建议范围 20~30）",
    )
    parser.add_argument(
        "-o",
        "--out-dir",
        type=Path,
        default=Path("data/synthetic"),
        help="输出目录（默认 data/synthetic）",
    )
    parser.add_argument(
        "-s",
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help="随机种子（默认可复现）",
    )
    args = parser.parse_args()

    if not 20 <= args.count <= 30:
        print(f"[WARN] 建议数量在 20~30 之间，当前是 {args.count}", file=sys.stderr)

    rng = random.Random(args.seed)

    written: list[Path] = []
    for i in range(1, args.count + 1):
        p = _generate_one(args.out_dir, i, rng)
        written.append(p)
        print(f"  [OK] {p}")

    print(f"\n全部完成：{len(written)} 张 SVG 输出到 {args.out_dir.resolve()}")
    print("提示：需要 PNG 可用 rsvg-convert / Inkscape 批量转换。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
