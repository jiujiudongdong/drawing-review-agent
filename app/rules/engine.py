"""
规则引擎：把 DrawingElements 逐条过 Rule。

输出每条规则的结论：pass / fail / not_applicable。

硬性约束（来自 TRAE_TASKS.md 第 6 段）：
- 只出"现象 + 依据条款 + 建议复核等级"，禁止输出"合格/不合格"总判定。
- 每条结果必须可溯源到 rule_id + standard + clause。
- 抽不到字段导致规则无法判定时 → not_applicable 并注明"字段缺失"，**不得判 pass**。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from .loader import Rule, load_rules

# =============================================================
# 单条结论
# =============================================================


@dataclass
class RuleResult:
    rule_id: str
    standard: str
    clause: str
    status: str  # pass / fail / not_applicable
    severity: str = "warning"
    message: str = ""  # 人话结论
    evidence: str = ""  # 涉及哪个元素、实际值、期望值

    def model_dump(self) -> dict:
        return asdict(self)


# =============================================================
# 工具：按 target_field 点号路径取字段
# =============================================================


def _get_field(obj: Any, dotted_path: str) -> tuple[Any | None, str]:
    """按点号路径取值。返回 (value_or_None, error_reason_or_empty)。"""
    cur = obj
    for part in dotted_path.split("."):
        if cur is None:
            return None, f"字段 '{dotted_path}' 前级已为 None（在 '{part}'）"
        if isinstance(cur, dict):
            if part not in cur:
                return None, f"字段 '{dotted_path}' 不存在（缺失 '{part}'）"
            cur = cur[part]
        elif hasattr(cur, part):
            cur = getattr(cur, part)
        else:
            return None, f"字段 '{dotted_path}' 不可访问（'{cur.__class__.__name__}' 无 '{part}'）"
    return cur, ""


# =============================================================
# 单条规则判定
# =============================================================


def _eval_rule(rule: Rule, elements: Any) -> RuleResult:
    """判定单条规则。"""
    # 1. 抽字段
    value, err = _get_field(elements, rule.target_field)

    # 2. 路径级缺失（如 title_block=None 导致 title_block.drawing_no 取不到）
    #    → not_applicable，整个父级对象不存在，规则无法执行
    if err:
        return RuleResult(
            rule_id=rule.rule_id,
            standard=rule.standard,
            clause=rule.clause,
            status="not_applicable",
            severity=rule.severity,
            message=f"字段 '{rule.target_field}' 无法判定：{err}",
            evidence=f"期望 {rule.expected!r}，实际 路径不可达",
        )

    # 3. 值级缺失（路径可达但最终值为 None / 空串 / 空列表）
    #    → 不在这里短路，交给下方 must_exist / non_empty / min_length_1 语义
    #    注意：**值缺失**按规则类型判，**路径缺失**才判 not_applicable。

    # 3. 列表型字段 → min_length_1 语义
    if rule.expected == "min_length_1":
        if isinstance(value, list):
            if len(value) >= 1:
                return RuleResult(
                    rule_id=rule.rule_id,
                    standard=rule.standard,
                    clause=rule.clause,
                    status="pass",
                    severity=rule.severity,
                    message=f"字段 '{rule.target_field}' 存在 {len(value)} 条，符合要求。",
                    evidence=f"期望 ≥1，实际 {len(value)}",
                )
            return RuleResult(
                rule_id=rule.rule_id,
                standard=rule.standard,
                clause=rule.clause,
                status="fail",
                severity=rule.severity,
                message=f"字段 '{rule.target_field}' 为空，不符合要求。",
                evidence="期望 ≥1，实际 0",
            )
        # 不是 list → 按字符串处理
        if isinstance(value, str):
            return RuleResult(
                rule_id=rule.rule_id,
                standard=rule.standard,
                clause=rule.clause,
                status="pass" if value else "fail",
                severity=rule.severity,
                message=f"字段 '{rule.target_field}' {'' if value else '未'} 为空。",
                evidence=f"期望 ≥1 字符，实际 {value!r}",
            )

    # 4. non_empty 语义（覆盖 str / None）
    if rule.expected == "non_empty":
        ok = isinstance(value, str) and bool(value.strip())
        return RuleResult(
            rule_id=rule.rule_id,
            standard=rule.standard,
            clause=rule.clause,
            status="pass" if ok else "fail",
            severity=rule.severity,
            message=f"字段 '{rule.target_field}' 值{'' if ok else '未'}填写。",
            evidence=f"期望非空，实际 {value!r}",
        )

    # 5. must_match（正则）
    if rule.type == "must_match":
        pattern = rule.expected or ""
        try:
            ok = isinstance(value, str) and bool(re.search(pattern, value))
        except re.error:
            ok = False
        if ok and rule.rule_id == "TB-004":
            ok = all(int(part) > 0 for part in re.split("[：:]", value))
            if not ok:
                return RuleResult(
                    rule.rule_id,
                    rule.standard,
                    rule.clause,
                    "fail",
                    rule.severity,
                    "比例包含零值，请核对原图。",
                    f"识别比例 {value}",
                )
        if ok and rule.rule_id == "TB-005":
            from datetime import date

            try:
                date.fromisoformat(value)
            except ValueError:
                return RuleResult(
                    rule.rule_id,
                    rule.standard,
                    rule.clause,
                    "fail",
                    rule.severity,
                    "日期不存在，请核对原图。",
                    f"识别日期 {value}",
                )
        return RuleResult(
            rule_id=rule.rule_id,
            standard=rule.standard,
            clause=rule.clause,
            status="pass" if ok else "fail",
            severity=rule.severity,
            message=f"字段 '{rule.target_field}' 格式{'符合' if ok else '不符合'} {pattern!r}。",
            evidence=f"期望匹配 {pattern!r}，实际 {value!r}",
        )

    # 6. must_not_exist
    if rule.type == "must_not_exist":
        val_s = "" if value is None else str(value)
        forbidden = str(rule.expected)
        ok = forbidden not in val_s
        return RuleResult(
            rule_id=rule.rule_id,
            standard=rule.standard,
            clause=rule.clause,
            status="pass" if ok else "fail",
            severity=rule.severity,
            message=f"字段 '{rule.target_field}' {'未' if ok else '已'} 出现禁止值 {forbidden!r}。",
            evidence=f"期望不含 {forbidden!r}，实际 {val_s!r}",
        )

    # 7. 兜底：类型未知 → not_applicable
    return RuleResult(
        rule_id=rule.rule_id,
        standard=rule.standard,
        clause=rule.clause,
        status="not_applicable",
        severity=rule.severity,
        message=f"规则类型 '{rule.type}' 暂未实现，跳过。",
        evidence=f"rule_type={rule.type}",
    )


# =============================================================
# 主入口
# =============================================================


def evaluate(elements: Any, rules: list[Rule] | None = None) -> list[RuleResult]:
    """对 DrawingElements 跑全部规则，返回逐条 RuleResult 列表。

    Args:
        elements: DrawingElements（从 extract.extract() 返回）。
        rules: 规则列表。缺省时用 loader.load_rules()。

    Returns:
        按 rule_id 排序的 RuleResult 列表。**不输出任何总判定**。
    """
    if rules is None:
        rules = load_rules()
    results = [_eval_rule(r, elements) for r in rules]
    results.sort(key=lambda x: x.rule_id)
    return results


def summarize_status(results: list[RuleResult]) -> dict[str, int]:
    """仅返回 pass / fail / not_applicable 的数量，**不做总判定**。"""
    counts: dict[str, int] = {"pass": 0, "fail": 0, "not_applicable": 0}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    return counts


__all__ = ["evaluate", "summarize_status", "RuleResult"]
