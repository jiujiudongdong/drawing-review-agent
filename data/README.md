# data/ — 运行时数据与合成测试图纸

## ⚠️ 合规声明（必读）

**本目录下所有图纸（SVG）均为程序生成的合成数据，不存在任何真实企业信息。**

具体保障措施：

1. **命名**：文件名统一为 `synthetic_drawing_XXX.svg`，不对应任何真实图号体系。
2. **内容**：图内部件名称从通用工程部件词池随机抽取（如"阶梯轴""法兰盘""支架"等），不出现任何特定产品名或真实项目名。
3. **图号 / 版本 / 设计者**：由脚本自动填充占位值（如 `SAMPLE-001`、`SYNTH`）。
4. **标准号**：仅引用公开国标（GB/T 4458.4-2003、GB/T 16675.2-2012 等），不使用任何企业/组织私有标准号。
5. **企业名**：全目录关键词扫描确认无任何客户 / 软件供应商 / 产品代号字样残留（扫描项覆盖常见关键词，不在此处枚举）。

## 目录结构

```
data/
├── README.md                 ← 本文件
├── synthetic/                ← 由 scripts/gen_synthetic_drawings.py 生成
│   ├── synthetic_drawing_001.svg
│   └── ...                   ← 共 20~30 张
├── qdrant/                   ← 运行时向量库持久化（.gitignore）
└── app.db                    ← 运行时 SQLite（.gitignore）
```

## 重新生成

```powershell
# 脚本仅依赖 Python 标准库，无需 pip install
python scripts/gen_synthetic_drawings.py -n 25
# 指定输出目录
python scripts/gen_synthetic_drawings.py -n 20 -o data/goldset
# 固定随机种子（保证可复现）
python scripts/gen_synthetic_drawings.py -n 25 -s 20261214
```

## 用途

- 审图 Agent 的开发调试：避免依赖外部真实图纸。
- 评测集（golden set）构建：每张合成图可配套"应检出的规则清单"，逐步形成回归测试黄金集。
- 文档 / Demo 截图：合规、可控。

## PNG 转换方法

生成脚本（`scripts/gen_synthetic_drawings.py`）**仅输出 SVG**，不内置 PNG 转换能力。如需 PNG 格式用于 OCR / 多模态模型评测，可使用以下任一工具批量转换：

### 方案一：Inkscape（跨平台 GUI + CLI）

```powershell
# 批量转换整个目录
Get-ChildItem data\synthetic\*.svg | ForEach-Object {
    inkscape $_.FullName --export-filename ($_.FullName -replace '\.svg$', '.png') --export-dpi 300
}
```

### 方案二：rsvg-convert（轻量 CLI，Linux 友好）

```bash
# 单张
rsvg-convert -d 300 synthetic_drawing_001.svg -o synthetic_drawing_001.png
# 批量
for f in data/synthetic/*.svg; do rsvg-convert -d 300 "$f" -o "${f%.svg}.png"; done
```

### 方案三：ImageMagick convert

```powershell
# 单张
magick -density 300 synthetic_drawing_001.svg synthetic_drawing_001.png
```

### 方案四：浏览器截图（无需装额外软件）

1. 双击任意 SVG 用浏览器打开
2. F12 → 选中 `<svg>` 节点 → 右键 "Capture node screenshot"

> **当前本机环境**：未检测到 Inkscape / rsvg-convert / ImageMagick，故本仓库仅提交 SVG 版本。
> 评测多模态链路时，在有工具的 CI/开发机上批量转换即可。
