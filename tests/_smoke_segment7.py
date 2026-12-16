"""第 7 段 冒烟：platform sync + graph pipeline + config + metrics 可渲染。"""

import sys
from pathlib import Path

sys.path.insert(0, ".")

_P = 0
_F = 0
_FS = []


def _t(name, cond, detail=""):
    global _P, _F
    if cond:
        _P += 1
        print(f"  OK  {name}")
    else:
        _F += 1
        _FS.append(name)
        print(f"  FAIL {name} — {detail}")


print("\n=== 1. RunConfig 新字段（追加，不改既有）===")
from agentkit.common.config import RunConfig

cfg = RunConfig()
_t("既有字段不丢（model_name）", cfg.model_name == "qwen2.5:7b-instruct")
_t("既有字段不丢（temperature）", cfg.temperature == 0.7)
_t("新字段 image_max_side 默认 1280", cfg.image_max_side == 1280, f"got {cfg.image_max_side}")
_t("新字段 ocr_conf_threshold 默认 0.6", abs(cfg.ocr_conf_threshold - 0.6) < 0.01)
_t("新字段可 as_env_dict", "IMAGE_MAX_SIDE" in cfg.as_env_dict())

print("\n=== 2. data_platform 可导入 & init_schema & parse ===")
from agentkit.data_platform.core import init_schema, parse

init_schema()
from app.multimodal.extract import Dimension, DrawingElements, TitleBlock

elems = DrawingElements(
    source_path="t.svg",
    title_block=TitleBlock(drawing_no="SAMPLE-010", scale="1:2", date="2026-12-14"),
    dimensions=[Dimension(value="30", unit="mm")],
)
parsed = parse(elems)
_t("parse 返回 dict", isinstance(parsed, dict))
_t("含 drawing_no", parsed["drawing_no"] == "SAMPLE-010")
_t("含 dimensions_json", len(parsed["dimensions_json"]) == 1)

print("\n=== 3. eval_platform 可导入 ===")
from agentkit.eval_platform.core import EvalRun

_t("EvalRun 可实例化", bool(EvalRun(run_id="r1", dataset_name="ds", total=10)))

print("\n=== 4. 编排端到端（合成图 SVG，mock OCR）===")
from app.graph.pipeline import ReviewState, run_pipeline

# 注入一个 mock interrupt_fn，不阻塞
state = run_pipeline(
    image_path="data/synthetic/synthetic_drawing_001.svg",
    interrupt_fn=lambda q, s: "pass",
)
_t("返回 ReviewState", isinstance(state, ReviewState))
_t("有 trace_id", bool(state.trace_id))
_t(
    "节点数 = 6",
    len(state.node_traces) == 6,
    f"got {len(state.node_traces)}: {[n.node for n in state.node_traces]}",
)
_t("retry_count 字段存在", hasattr(state, "retry_count"))

# 每个节点有 trace_id + elapsed_ms
for nt in state.node_traces:
    _t(f"  {nt.node} 有 elapsed_ms", nt.elapsed_ms >= 0)

print("\n=== 5. vision_reason 产出 phenomena（不得给定论）===")
_t("phenomena 是 list", isinstance(state.phenomena, list))
if state.phenomena:
    p = state.phenomena[0]
    _t(
        "每个 phenomenon 含 phenomenon / location / candidate_clauses",
        all(k in p for k in ("phenomenon", "location", "candidate_clauses")),
    )
    # 必须没有 overall / verdict 字段
    _t("phenomenon 不带 verdict 字段", "verdict" not in p and "overall" not in p)

print("\n=== 6. human_review 人工中断恢复 ===")
# make need_human=True scenario
from app.rules.engine import evaluate

bad_elems = DrawingElements(source_path="bad.svg")
rrs = evaluate(bad_elems)
from app.graph.pipeline import node_vision_reason

state2 = ReviewState(trace_id="t2", image_path="bad.svg", rule_results=rrs)
node_vision_reason(state2)
_t("need_human=True（fail 规则存在）", state2.need_human is True, f"need_human={state2.need_human}")
# 注入 interrupt 返回 "manual_fix"
from app.graph.pipeline import node_human_review

node_human_review(state2, interrupt_fn=lambda q, s: "manual_fix")
_t("human_decision=manual_fix", state2.human_decision == "manual_fix")

print("\n=== 7. docs/metrics.md 可读取 ===")
_md = (
    Path("docs/metrics.md").read_text(encoding="utf-8") if Path("docs/metrics.md").exists() else ""
)
_t("文件存在", bool(_md))
_t("含 EDR 公式", "要素检出率" in _md and "EDR" in _md)
_t("含 FPR 公式", "误报率" in _md and "FPR" in _md)
_t("含 FNR 公式", "漏报率" in _md and "FNR" in _md)

print("\n" + "=" * 60)
print(f"  PASSED: {_P}  /  FAILED: {_F}")
if _FS:
    print(f"  FAILURES: {_FS}")
print("=" * 60)
sys.exit(0 if _F == 0 else 1)
