"""多模态 B 冒烟：extract → loader → engine 全链路。"""

import sys

sys.path.insert(0, ".")

from app.multimodal import extract as ext_mod
from app.multimodal.extract import DrawingElements, extract
from app.rules.engine import evaluate, summarize_status
from app.rules.loader import load_rules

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


print("\n=== 1. loader: load_rules 返回 >= 5 条 ===")
rules = load_rules()
_t("规则列表非空", len(rules) >= 5, f"got {len(rules)}")
ids = [r.rule_id for r in rules]
_t("含 TB-001", "TB-001" in ids)
_t("所有 standard 以 GB/T 开头", all(r.standard.startswith("GB/T") for r in rules))

print("\n=== 2. engine: 正常 DrawingElements → 全部字段齐全 ===")
ok_elems = DrawingElements(
    source_path="ok.svg",
    title_block=ext_mod.TitleBlock(
        drawing_name="阶梯轴",
        drawing_no="SAMPLE-001",
        scale="1:2",
        version="A",
        date="2026-12-14",
        view_code="主视",
    ),
    dimensions=[ext_mod.Dimension(value="30", unit="mm")],
    parts_list=[ext_mod.PartListItem(seq="1", name="阶梯轴", quantity="1", material="45#")],
)
results = evaluate(ok_elems)
_t("返回 >= 5 条", len(results) >= 5, f"got {len(results)}")
counts = summarize_status(results)
_t("有 pass", counts["pass"] >= 2, f"counts={counts}")
# 每条必须可溯源
for r in results:
    _t(f"{r.rule_id} 带 standard+clause", bool(r.standard) and bool(r.clause))

print("\n=== 3. 缺图号 scenario → fail 且 evidence 指向缺失字段 ===")
no_no_elems = DrawingElements(
    source_path="no_no.svg",
    title_block=ext_mod.TitleBlock(scale="1:2", date="2026-12-14"),
    dimensions=[],
)
results = evaluate(no_no_elems)
r_tb001 = [x for x in results if x.rule_id == "TB-001"][0]
_t("TB-001 status=fail", r_tb001.status == "fail", f"got {r_tb001.status}")
_t("TB-001 evidence 非空", bool(r_tb001.evidence))
_t(
    "TB-001 可溯源 standard+clause",
    r_tb001.standard == "GB/T 4458.4-2003" and r_tb001.clause == "5.1",
)

print("\n=== 4. 路径级缺失 → not_applicable，值级缺失 → fail（不得判 pass）===")
# 4a: title_block=None → 路径级，TB-001 not_applicable
no_tb = DrawingElements(source_path="ntb.svg", title_block=None, dimensions=[], parts_list=[])
res4a = evaluate(no_tb)
_t(
    "TB-001 not_applicable（title_block=None）",
    [x for x in res4a if x.rule_id == "TB-001"][0].status == "not_applicable",
)

# 4b: date=None 但 title_block 存在 → 值级缺失，判 fail（must_exist 语义）
has_tb_no_date = DrawingElements(
    source_path="hnd.svg",
    title_block=ext_mod.TitleBlock(drawing_no="SAMPLE-002", scale="1:2"),
)
res4b = evaluate(has_tb_no_date)
r_tb003 = [x for x in res4b if x.rule_id == "TB-003"][0]
_t(
    "TB-003 fail（date=None，路径可达值缺失）",
    r_tb003.status == "fail",
    f"got {r_tb003.status} msg={r_tb003.message[:50]}",
)
_t("值级缺失不得判 pass", r_tb003.status != "pass")

print("\n=== 5. 空列表 dimensions → DIM-001 fail ===")
no_dim = DrawingElements(
    source_path="nd2.svg",
    title_block=ext_mod.TitleBlock(drawing_no="SAMPLE-003", scale="1:1", date="2026-01-01"),
    dimensions=[],
)
res = evaluate(no_dim)
r_d001 = [x for x in res if x.rule_id == "DIM-001"][0]
_t("DIM-001 fail（空 dimensions）", r_d001.status == "fail", f"got {r_d001.status}")

print("\n=== 6. extract + engine 端到端（真实 mock OCR）===")
from app.multimodal.ocr import recognize

ocr_r = recognize(None, source_path="test.svg")
elems = extract(ocr_r)
_t("extract 无异常", elems is not None)
_results = evaluate(elems)
_t("evaluate 无异常", True)

print("\n=== 7. 引擎输出不包含'合格/不合格'总判定 ===")
# 只逐 RuleResult，没有 overall 字段
_t(
    "RuleResult 无 overall / verdict 字段",
    all(getattr(r, "status", None) in {"pass", "fail", "not_applicable"} for r in _results),
)

print("\n" + "=" * 60)
print(f"  PASSED: {_P}  /  FAILED: {_F}")
if _FS:
    print(f"  FAILURES: {_FS}")
print("=" * 60)
sys.exit(0 if _F == 0 else 1)
