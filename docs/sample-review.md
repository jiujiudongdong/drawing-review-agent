# 第二页复核样例

安装项目和开发依赖后运行 `python -m scripts.check_release`。脚本使用临时 SQLite 数据库，以 TestClient 调用真实的 `POST /review` 路由，传入 [合成图](../examples/drawing.pdf) 和页码 2。无需配置模型。

本次运行通过了图号 SAMPLE-002、明细 4 行、直径候选 12、状态 pending_review 四项断言。以下为本次响应的 parts_list，逐行值供人工对照，脚本只断言行数。

|序号|名称|数量|材料|
|---|---|---:|---|
|1|导向块|3|SS 304|
|2|底板|1|PA66|
|3|齿轮毛坯|2|Q235A|
|4|滑块|3|PA66|

在工作台打开同一页，使用「定位原文」核对标注。依照[图面复核技能](../skills/drawing-evidence-review/SKILL.md)检查孔槽、跨视图尺寸链及圆角关系，填写复核意见后导出 JSON。只处理第二页时，导出结果仅覆盖该页。

本例只验证原生 PDF 的固定样本。不能据此估计扫描图 OCR 准确率、视觉模型效果或整图合格率。
