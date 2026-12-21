"""批量测量合成 SVG 的字段提取覆盖率，和人工标注准确率分开。"""

from pathlib import Path

from agentkit.common.platform import Ledger
from agentkit.data_platform.quality import coverage
from agentkit.eval_platform.core import EvalRun
from agentkit.risk_platform import Violation
from app.graph.pipeline import run_pipeline

SYNTHETIC = Path(__file__).resolve().parents[2] / "data" / "synthetic"
DEFAULTS = {"drawing_no": 0.9, "dimensions": 0.9, "parts_list": 0.8}


def evaluate(ledger: Ledger, trace: str, limit: int, thresholds: dict[str, float]) -> dict:
    if not 1 <= limit <= 100 or any(
        k not in DEFAULTS or not 0 <= v <= 1 for k, v in thresholds.items()
    ):
        raise Violation("INVALID_EVAL", "limit 取 1~100，提取率阈值取 0~1")
    files = sorted(SYNTHETIC.glob("*.svg"))[:limit]
    if not files:
        raise Violation("EMPTY_DATASET", "请先生成合成图纸", 422)
    run = EvalRun(trace, "synthetic", len(files))
    stats = {
        "total": run.total,
        "rule_fail_total": 0,
        "rule_pass_total": 0,
        "rule_na_total": 0,
        **{"with_" + k: 0 for k in DEFAULTS},
    }
    errors = []
    for path in files:
        try:
            if path.is_symlink():
                raise Violation("INVALID_SOURCE")
            state = run_pipeline(str(path), interrupt_fn=lambda *_: "pending_review")
            if (
                not state.elements
                or not state.rule_results
                or not state.ocr_result
                or state.ocr_result.source_kind != "svg_text"
                or any(t.status == "error" for t in state.node_traces)
            ):
                errors.append(path.name)
                continue
            for key, found in coverage(state.elements).items():
                stats["with_" + key] += int(found)
            for rule in state.rule_results:
                status = "na" if rule.status == "not_applicable" else rule.status
                stats[f"rule_{status}_total"] += 1
        except (OSError, Violation):
            errors.append(path.name)
    limits = DEFAULTS | thresholds
    run.metrics = {k: stats["with_" + k] / run.total for k in limits}
    failures = [k for k in limits if run.metrics[k] < limits[k]]
    if errors:
        failures.append("pipeline_errors")
    summary = dict(
        total=run.total,
        metrics=run.metrics,
        thresholds=limits,
        failures=failures,
        errors=len(errors),
    )
    ledger.record("eval", trace, "evaluate", "failed" if failures else "passed", **summary)
    return {
        **summary,
        "run_id": trace,
        "dataset": run.dataset_name,
        "gate_passed": not failures,
        "system_extraction_stats": stats,
        "error_files": errors,
        "metrics_requiring_ground_truth": {
            "EDR": None,
            "RHP": None,
            "FPR": None,
            "FNR": None,
            "note": "未提供人工标注，仅评测 SVG 文字结构化提取。",
        },
    }
