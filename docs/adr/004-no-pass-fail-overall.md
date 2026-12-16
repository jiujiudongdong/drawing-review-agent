# ADR-004 · 为什么只给建议不给合格判定

**日期**：2026-12-14
**状态**：采纳

## 背景

审图系统的最终输出可以是"这张图合格 / 不合格"，也可以是逐条规则结论（pass / fail / not_applicable）+ 人工复核入口。

## 决策

**不做合格/不合格总判定**。每条规则只输出三态结论 + 现象 + 依据条款。最终判定权在人工。

## 理由

1. **风险不对称**：工程图纸漏审一个关键错误（如尺寸公差错 10 倍）代价极高，而多出几条误报的代价低。
2. **多规则权重不线性**：一条 TB-001（图号缺失，severity=error）+ 三条 dim-001（尺寸缺失，severity=warning），该不该判不合格？权重标准需要人拍板。
3. **not_applicable 语义模糊**：零件图没有明细表是合理的，装配图没有明细表是错误的。系统无法自动知道当前图纸类型。
4. **合规可审计**："系统建议 X，人工判断 Y"是可追溯的证据链；"系统判不合格"则一旦错误没有兜底。

## 实现

- `RuleResult` 只含 status（pass/fail/not_applicable）+ severity + message + evidence，**无 overall / verdict 字段**。
- `docs/metrics.md` 的四项指标（FPR/FNR/EDR/RHP）以"规则级"而非"图纸级"为粒度。
- `app/graph/pipeline.py` 的 vision_reason 节点明确写着"不得给定论"。
