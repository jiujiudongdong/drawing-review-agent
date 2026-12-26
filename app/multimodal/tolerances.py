"""Parse explicit, inline mechanical dimension callouts. Never infer a drawing unit."""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal
from unicodedata import normalize

NUM = r"(?:\d{1,6}(?:\.\d{1,6})?|\.\d{1,6})"
# Allow explicit feature IDs only; do not join unrelated equal diameters.
CALLOUT = re.compile(
    rf"(?<![\w.:/+\-±])(?:(?:HOLE|FEATURE|孔位|特征)\s*(?P<tag>[A-Z][A-Z0-9_]{{0,14}})\s*[:：]\s*)?"
    rf"(?:(?P<count>\d{{1,3}})\s*[×xX*]\s*(?=[Ø⌀φΦ]))?"
    rf"(?P<diameter>[Ø⌀φΦ])?\s*(?P<nom>{NUM})\s*"
    rf"(?:(?:±|\+\s*/\s*-)\s*(?P<sym>{NUM})|"
    rf"(?P<upper>[+-]\s*{NUM}|(?<=\s)0)\s*/\s*(?P<lower>[+-]\s*{NUM}|0))"
    rf"(?:\s*(?P<unit>mm|毫米))?(?![\w./%])",
    re.I,
)


def parse_callouts(text):
    line = normalize("NFKC", text).replace("−", "-")
    for match in CALLOUT.finditer(line):
        if re.search(r"(?:[+-]|±|/)\s*$", line[: match.start()]):
            continue
        if not match["unit"] and re.match(r"\s*(?:[a-zA-Z%°])", line[match.end() :]):
            continue
        nominal = Decimal(match["nom"])
        if match["sym"]:
            upper = Decimal(match["sym"])
            lower = -upper
        else:
            upper = Decimal("".join(match["upper"].split()))
            lower = Decimal("".join(match["lower"].split()))
        count = int(match["count"]) if match["count"] else None
        issue = None
        if upper < lower:
            issue = "上偏差小于下偏差"
        elif nominal <= 0 or nominal + lower < 0 or count == 0:
            issue = "标注数量或尺寸范围异常"
        yield (
            match.span(),
            dict(
                nominal=str(nominal),
                diameter=bool(match["diameter"]),
                count=count,
                feature=match["tag"].upper() if match["tag"] else None,
                unit="mm" if match["unit"] else None,
                upper=str(upper),
                lower=str(lower),
                minimum=None if issue else str(nominal + lower),
                maximum=None if issue else str(nominal + upper),
                issue=issue,
            ),
        )


def tolerance_checks(lines):
    """Manual checklist with exact evidence for callouts and same-feature conflicts."""
    groups = defaultdict(list)
    items = []
    for line in lines:
        for _, spec in parse_callouts(line.text):
            if len(items) >= 64:
                return items + [
                    {
                        "rule_id": "TOL-LIMIT",
                        "source": "标注数量限制",
                        "label": "公差标注过多",
                        "suggestion": "本页仅列前 64 处，剩余标注及冲突需人工核对。",
                        "references": [],
                    }
                ]
            refs = [{"text": line.text, "box": line.bbox}] if line.bbox else []
            unit = spec["unit"] or "（单位未标明）"
            description = spec["issue"] or f"尺寸范围 {spec['minimum']} 至 {spec['maximum']} {unit}"
            if spec["count"] is not None:
                description += f"，标注数量 {spec['count']}"
            item = {
                "rule_id": f"TOL-{len(items) + 1:03d}",
                "label": "直径公差" if spec["diameter"] else "线性公差",
                "source": "显式偏差标注",
                "suggestion": description + "。请核对符号、单位和适用范围。",
                "references": refs,
                "tolerance": spec,
            }
            items.append(item)
            if spec["feature"] and spec["unit"] and not spec["issue"]:
                groups[(spec["feature"], spec["diameter"])].append(item)
    conflicts = []
    for (tag, _), group in groups.items():
        values = {
            tuple(Decimal(i["tolerance"][key]) for key in ("nominal", "upper", "lower"))
            for i in group
        }
        counts = {i["tolerance"]["count"] for i in group if i["tolerance"]["count"] is not None}
        if len(values) > 1 or len(counts) > 1:
            conflicts.append(
                {
                    "rule_id": f"CONFLICT-{len(conflicts) + 1:03d}",
                    "label": f"特征 {tag} 标注不一致",
                    "source": "同页同标识比对",
                    "suggestion": "同一显式特征标识的尺寸、偏差或数量不一致，请对照各处标注核实。",
                    "references": [r for item in group for r in item["references"]],
                }
            )
    return conflicts + items
