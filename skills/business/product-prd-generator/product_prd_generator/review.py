from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping

from . import _paths


@dataclass(frozen=True, slots=True)
class ReviewItem:
    priority: str
    title: str
    problem: str
    reason: str
    evidence: str
    suggestion: str


@dataclass(frozen=True, slots=True)
class ReviewReport:
    project: str
    items: tuple[ReviewItem, ...]
    archive_review: bool = False


def _load_json(path: str) -> Mapping[str, object]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data if isinstance(data, Mapping) else {}


def _join_evidence(capability: Mapping[str, object]) -> str:
    refs: list[str] = []
    evidence = capability.get("evidence", [])
    if isinstance(evidence, list):
        for item in evidence[:3]:
            if isinstance(item, Mapping):
                kind = str(item.get("kind", ""))
                ref = str(item.get("ref", ""))
                if kind and ref:
                    refs.append(f"{kind}:{ref}")
    return "；".join(refs) if refs else "（暂无）"


def _priority_for(capability: Mapping[str, object]) -> str:
    confidence = str(capability.get("confidence", "low"))
    status = str(capability.get("reconciled_status", "missing"))
    if confidence == "low":
        return "高优先级"
    if status == "explicitly-not-do":
        return "中优先级"
    if status == "partial":
        return "中优先级"
    return "低优先级"


def _planning_pending_pointer_item(project: str) -> ReviewItem:
    """规划型基线（能力全为 present-unconfirmed）的产品级待确认项指针。

    产品待决策项、跨产品契约等由产品侧 ``30-products/<pid>/reconciliation/`` 台账维护；
    skill 只指过去，不按产品硬编码（2026-11-27 泛化）。台账目录解析不到时不写路径。
    """
    pointer = _paths.reconciliation_pointer_for_project(project)
    where = (
        f"以 `{pointer}` 下的 open 项台账与 owner 决策记录为准"
        if pointer
        else "由产品侧 reconciliation 台账维护"
    )
    return ReviewItem(
        priority="高优先级",
        title="产品级待确认项：见产品 reconciliation 台账",
        problem=(
            f"{project} 能力全为 present-unconfirmed（目标能力，未经代码证据确认）；"
            f"产品待决策项、跨产品契约等产品级待确认项不在 skill 侧维护，{where}"
        ),
        reason="status=present-unconfirmed（目标能力，未经代码证据确认）",
        evidence=pointer or "（暂无）",
        suggestion="核对产品侧 open 项台账，收敛后回写 owner-decisions 与版本规划",
    )


def _build_item(capability: Mapping[str, object]) -> ReviewItem:
    name = str(capability.get("name", capability.get("id", "")))
    gaps = capability.get("gaps", [])
    gap_text = "; ".join(str(item) for item in gaps) if isinstance(gaps, list) else ""
    status = str(capability.get("reconciled_status", "missing"))
    confidence = str(capability.get("confidence", "low"))
    problem = gap_text or f"{name} 需要人工确认"
    reason = f"status={status}, confidence={confidence}"
    suggestion = "确认后回写词表 / 版本规划"
    if status == "partial":
        suggestion = "补齐缺口后纳入版本"
    elif status == "explicitly-not-do":
        suggestion = "确认是否保留为排除项"
    elif confidence == "low":
        suggestion = "先人工确认再入主清单"
    return ReviewItem(
        priority=_priority_for(capability),
        title=name,
        problem=problem,
        reason=reason,
        evidence=_join_evidence(capability),
        suggestion=suggestion,
    )


def build_report(reconcile: Mapping[str, object]) -> ReviewReport:
    project = str(reconcile.get("project", "商管系统"))
    items: list[ReviewItem] = []
    capabilities = reconcile.get("capabilities", [])
    archive_review = project == "lnkmember" and isinstance(capabilities, list) and any(
        isinstance(cap, Mapping) and "implementation_status" in cap for cap in capabilities
    )
    if isinstance(capabilities, list):
        for capability in capabilities:
            if not isinstance(capability, Mapping):
                continue
            confidence = str(capability.get("confidence", "low"))
            gaps = capability.get("gaps", [])
            has_gaps = isinstance(gaps, list) and len(gaps) > 0
            status = str(capability.get("reconciled_status", "missing"))
            provenance = str(capability.get("evidence_provenance", ""))
            if archive_review:
                if status == "partial":
                    items.append(replace(_build_item(capability), priority="归档部分覆盖",
                                         suggestion="复核各归档的覆盖范围，剩余产品范围由 OPC 裁定。"))
                elif capability.get("implementation_status") == "unknown":
                    items.append(replace(_build_item(capability), priority="实现证据待核实",
                                         problem="本体已定义，本轮未取得可确认实现的归档映射证据。",
                                         reason="implementation_status=unknown",
                                         suggestion="有新增证据时核对能力映射与归档门禁。"))
                continue
            if provenance in {"spec-only", "archive-only", "archive-and-spec-only"}:
                items.append(_build_item(capability))
                continue
            if confidence == "low" or status == "explicitly-not-do" or (status == "partial" and has_gaps):
                items.append(_build_item(capability))
                continue
            evidence = capability.get("evidence", [])
            if isinstance(evidence, list):
                kinds = {
                    str(entry.get("kind", ""))
                    for entry in evidence
                    if isinstance(entry, Mapping)
                } - {""}
                if kinds and kinds <= {"openspec-archive", "code"}:
                    item = _build_item(capability)
                    items.append(
                        replace(
                            item,
                            problem=(
                                f"{item.title} 仅有 {'/'.join(sorted(kinds))} 单一证据来源，"
                                "建议人工复核实现完整性（无现行 spec 佐证）"
                            ),
                        )
                    )
    statuses = {
        str(capability.get("reconciled_status", ""))
        for capability in capabilities
        if isinstance(capability, Mapping)
    }
    # 规划型基线（与产品无关）：能力全为 present-unconfirmed。2026-11-21 曾按 lnkretail
    # 硬编码四条产品待确认项，lnkmember 首版生成（2026-11-27）把 LnkRetail 的条目原样
    # 带进自己的清单，且硬编码副本相对产品台账已过时——产品级待确认项只留在产品侧，
    # 这里只追加一条指针。
    if not archive_review and capabilities and statuses == {"present-unconfirmed"}:
        items.append(_planning_pending_pointer_item(project))
    return ReviewReport(project=project, items=tuple(items), archive_review=archive_review)


def render_report(report: ReviewReport) -> str:
    grouped: dict[str, list[ReviewItem]] = {"高优先级": [], "中优先级": [], "低优先级": []}
    for item in report.items:
        grouped.setdefault(item.priority, []).append(item)

    lines = ["# 待确认项", ""]
    groups = ("高优先级", "中优先级", "低优先级")
    if report.archive_review:
        groups = ("归档部分覆盖", "实现证据待核实")
        lines.extend(["按证据覆盖分组。路线图与跨产品契约的裁定见产品侧开放事项台账。", ""])
    for priority in groups:
        lines.append(f"## {priority}")
        items = grouped.get(priority, [])
        if not items:
            lines.append("- （无）")
            lines.append("")
            continue
        for item in items:
            lines.extend(
                [
                    f"- [ ] `{item.title}`" if report.archive_review else f"- [ ] 项目：{report.project}",
                    f"  - 问题：{item.problem}",
                    f"  - 理由：{item.reason}",
                    f"  - 证据：{item.evidence}",
                    f"  - 建议：{item.suggestion}",
                ]
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render review/pending-items.md from reconciliation results")
    parser.add_argument("--reconcile", required=True)
    parser.add_argument("--output-dir", default="review")
    args = parser.parse_args()

    report = build_report(_load_json(args.reconcile))
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "pending-items.md").write_text(render_report(report), encoding="utf-8")
    print(f"rendered review to {output_dir / 'pending-items.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
