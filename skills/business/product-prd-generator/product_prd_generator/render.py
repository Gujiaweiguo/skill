from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from ._paths import _lanlnk_base, ontology_path_for_project, reconciliation_pointer_for_project
from .competitor_render import render_competitor_feature_list
from .data_model import (
    TableMeta,
    get_unmatched,
    group_by_module,
    parse_data_dict_files,
    pick_key_fields,
)
from .review_format import ReviewBriefInput, render_review_brief


VERSION_BY_STATUS = {
    "existing": "P3",
    "partial": "P1",
    "missing": "P2",
    "present-unconfirmed": "P1",
    "explicitly-not-do": "暂缓",
}


@dataclass(frozen=True, slots=True)
class RenderInputs:
    reconcile: dict[str, Any]  # noqa: ANY_OK
    doc_map: dict[str, Any] | None  # noqa: ANY_OK
    docs_root: str = ""


def _load_json(path: str) -> dict[str, Any]:  # noqa: ANY_OK
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _load_inputs(reconcile_path: str, doc_map_path: str | None, docs_root: str = "") -> RenderInputs:
    return RenderInputs(
        reconcile=_load_json(reconcile_path),
        doc_map=_load_json(doc_map_path) if doc_map_path else None,
        docs_root=docs_root,
    )


def _status_stats(capabilities: list[dict[str, Any]]) -> Counter[str]:  # noqa: ANY_OK
    return Counter(cap.get("reconciled_status", "missing") for cap in capabilities)


def _has_authorized_requirements(doc_map: dict[str, Any] | None) -> bool:  # noqa: ANY_OK
    """doc_map 中是否存在已授权需求输入（客户需求 / owner 决策）。"""
    if not isinstance(doc_map, dict):
        return False
    features = doc_map.get("features", [])
    if not isinstance(features, list):
        return False
    return any(
        isinstance(f, dict) and str(f.get("source_type", "")) in {"customer-requirements", "owner-decisions"}
        for f in features
    )


def _is_planning_mode(capabilities: list[dict[str, Any]], doc_map: dict[str, Any] | None = None) -> bool:  # noqa: ANY_OK
    """规划型 PRD 判定：代码基线 baseline-unavailable（全部能力 present-unconfirmed，
    无任何 existing/partial/missing 确认状态）且 docs 输入无已授权客户需求/owner 决策
    （为空或仅为历史参考资料）。此时不得输出确定性需求/差距/覆盖结论。"""
    stats = _status_stats(capabilities)
    if stats.get("present-unconfirmed", 0) <= 0:
        return False
    if stats.get("existing", 0) + stats.get("partial", 0) + stats.get("missing", 0) > 0:
        return False
    return not _has_authorized_requirements(doc_map)


def _git_dirty(code_root: str) -> bool:
    try:
        completed = subprocess.run(
            ["git", "-C", code_root, "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(completed.stdout.strip())


def _git_has_commits(code_root: str) -> bool:
    try:
        completed = subprocess.run(
            ["git", "-C", code_root, "rev-parse", "--verify", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return True  # 无法判定时不改变既有行为
    return completed.returncode == 0


def _is_empty_baseline_coverage(scan_coverage: object) -> bool:
    if not isinstance(scan_coverage, dict):
        return False
    scanners = scan_coverage.get("scanners", {})
    if not isinstance(scanners, dict):
        return False
    specs = scanners.get("specs", {})
    if not isinstance(specs, dict):
        return False
    if int(specs.get("artifact_count", 0) or 0) != 0:
        return False
    limitations = specs.get("limitations", [])
    if not isinstance(limitations, list):
        return False
    return any("empty baseline" in str(item).lower() for item in limitations)


def _is_technical_only_baseline_coverage(scan_coverage: object) -> bool:
    """empty-baseline 且 specs 的 limitation 带 technical-only 标记：仓库为技术骨架
    （有提交与技术 scope），业务代码基线未建立。见 scan_coverage.build_scan_coverage。"""
    if not isinstance(scan_coverage, dict) or not _is_empty_baseline_coverage(scan_coverage):
        return False
    limitations = scan_coverage.get("scanners", {}).get("specs", {}).get("limitations", [])
    return isinstance(limitations, list) and any("technical-only" in str(item).lower() for item in limitations)


def _baseline_notes(
    doc_map: dict[str, Any] | None,
    code_root: str,
    scan_coverage: object = None,
) -> tuple[str, str]:
    """Build the 来源 line and baseline note from actual doc_map evidence.

    2026-10-26 lnkcard 修复：零提交骨架仓（git status 有未跟踪文件但无任何
    commit）不得写成"存在未提交修改"；空基线必须显式声明
    "仓库骨架存在、无提交/无业务代码/无测试、代码基线未建立/未扫描"
    （present-unconfirmed + scan coverage empty-baseline 语义）。
    """
    features = []
    if isinstance(doc_map, dict):
        raw_features = doc_map.get("features", [])
        if isinstance(raw_features, list):
            features = [f for f in raw_features if isinstance(f, dict)]
    has_customer = any(str(f.get("source_type", "")) == "customer-requirements" for f in features)
    has_competitor = any(str(f.get("source_type", "")) == "competitor" for f in features)
    has_owner = any(str(f.get("source_type", "")) == "owner-decisions" for f in features)
    sources = [f"当前产品代码基线（{code_root}）"]
    if has_customer:
        sources.insert(0, "客户需求")
    if has_owner:
        sources.insert(0, "owner 产品决策")
    if has_competitor:
        sources.insert(0 if (has_customer or has_owner) else 0, "竞品资料")
    dirty_note = ""
    empty_baseline = _is_empty_baseline_coverage(scan_coverage) or (
        code_root and not _git_has_commits(code_root)
    )
    if empty_baseline and _is_technical_only_baseline_coverage(scan_coverage):
        dirty_note = (
            "- 基线说明：代码仓库为技术骨架（已有提交与技术的 scope，无业务代码与业务 spec），"
            "业务代码基线未建立、本轮未做业务实现扫描（scan coverage: empty-baseline；"
            "code authority: present-unconfirmed）；目标能力不得据此判为已确认缺失或已完备"
        )
    elif empty_baseline:
        dirty_note = (
            "- 基线说明：代码仓库为骨架仓（仓库骨架存在、无提交/无业务代码/无测试），"
            "代码基线未建立、本轮未做代码扫描（scan coverage: empty-baseline；"
            "code authority: present-unconfirmed）；目标能力不得据此判为已确认缺失或已完备"
        )
    elif _git_dirty(code_root):
        dirty_note = "- 基线说明：代码仓库当前存在未提交修改，能力基线以功能清单 pinned 的 HEAD commit 为准"
    return " + ".join(sources), dirty_note


def _render_project_context(
    project: str,
    stats: Counter[str],
    code_root: str,
    sources_desc: str = "",
    dirty_note: str = "",
) -> str:
    total = sum(stats.values())
    sources_line = sources_desc or f"客户需求 + 竞品资料 + 当前产品代码基线（{code_root}）"
    extra = f"\n{dirty_note}" if dirty_note else ""
    pu = stats.get("present-unconfirmed", 0)
    pu_line = f" / present-unconfirmed {pu}" if pu else ""
    pu_row = f"\n| present-unconfirmed（目标能力，实现证据待核实） | {pu} |" if pu else ""
    return f"""## 1. 背景

- 项目：{project}
- 来源：{sources_line}
- 能力总数：{total}
- 状态分布：existing {stats.get("existing", 0)} / partial {stats.get("partial", 0)} / missing {stats.get("missing", 0)} / explicitly-not-do {stats.get("explicitly-not-do", 0)}{pu_line}{extra}

## 2. 当前产品基线

| 状态 | 数量 |
|---|---|
| existing | {stats.get("existing", 0)} |
| partial | {stats.get("partial", 0)} |
| missing | {stats.get("missing", 0)} |
| explicitly-not-do | {stats.get("explicitly-not-do", 0)} |{pu_row}
"""


def _approval_flows_from_file(docs_root: str) -> list[tuple[str, str, str, str, str]]:
    path = Path(docs_root) / "02-competitors/海鼎/业务流程/ERP业务权限审批-结构化.md"
    if not path.is_file():
        return []
    flows: list[tuple[str, str, str, str, str]] = []
    module = "跨模块流程"
    menu = "—"
    document = "—"
    pending = ""
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            module = line.removeprefix("## ").strip()
        elif line.startswith("### "):
            menu = line.removeprefix("### ").strip()
        elif line.startswith("#### "):
            document = line.removeprefix("#### ").strip()
        elif line.startswith("**") and line.endswith("**") and "审批链" in line:
            pending = line.strip("*")
        elif pending and line.startswith("审批流程："):
            flows.append((module, menu, document, pending, line))
            pending = ""
    return flows


def _render_approval_flow_evidence(requirements: list[dict[str, Any]], docs_root: str) -> str:  # noqa: ANY_OK
    file_flows = _approval_flows_from_file(docs_root)
    if file_flows:
        file_grouped: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
        for module, menu, document, name, flow in file_flows:
            file_grouped[module].append((menu, document, name, flow))
        lines = [
            "## 3B. 海鼎 ERP 审批流证据",
            "",
            "本节来自 `ERP业务权限审批.xlsx` 的结构化派生文件，用于补充流程、权限和审批链设计；原始 xlsx 与 markitdown 转换结果均已保留。",
            "",
            f"共 {len(file_flows)} 条审批链。",
            "",
        ]
        for module, items in sorted(file_grouped.items()):
            lines.extend([f"### {module}", ""])
            lines.append("| 二级菜单 | 单据/对象 | 审批事项 | 审批流程 | 来源 |")
            lines.append("| --- | --- | --- | --- | --- |")
            for menu, document, name, flow in sorted(items):
                lines.append(
                    f"| {menu.replace('|', '／')} | {document.replace('|', '／')} | {name.replace('|', '／')} | {flow.replace('|', '／')} | `02-competitors/海鼎/业务流程/ERP业务权限审批-结构化.md` |"
                )
            lines.append("")
        lines.extend(["---", ""])
        return "\n".join(lines)

    flows = [
        req for req in requirements
        if "ERP业务权限审批-结构化" in str(req.get("source_file", ""))
        and "审批链" in str(req.get("function", ""))
    ]
    if not flows:
        return ""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)  # noqa: ANY_OK
    for req in flows:
        scenario = str(req.get("scenario", "跨模块流程")) or "跨模块流程"
        grouped[scenario].append(req)
    lines = [
        "## 3B. 海鼎 ERP 审批流证据",
        "",
        "本节来自 `ERP业务权限审批.xlsx` 的结构化派生文件，用于补充流程、权限和审批链设计；原始 xlsx 与 markitdown 转换结果均已保留。",
        "",
        f"共 {len(flows)} 条审批链。",
        "",
    ]
    for scenario, items in sorted(grouped.items()):
        lines.extend([f"### {scenario}", ""])
        lines.append("| 审批事项 | 审批流程 | 来源 |")
        lines.append("| --- | --- | --- |")
        for req in sorted(items, key=lambda r: str(r.get("function", ""))):
            name = str(req.get("function", "")).replace("|", "／")
            nearby = str(req.get("nearby_text", "")).replace("|", "／").replace("\n", " ")
            source = str(req.get("source_file", "")).replace("|", "／")
            lines.append(f"| {name} | {nearby or '—'} | `{source}` |")
        lines.append("")
    lines.extend(["---", ""])
    return "\n".join(lines)


_PLANNING_NO_COVERAGE_TAIL = "Owner 蓝图裁决经 ontology 场景进入模块设计，不能据此得出需求覆盖结论。"


def _docs_input_empty(doc_map: dict[str, Any] | None, docs_root: str = "") -> bool:  # noqa: ANY_OK
    """规划型产品的 docs 输入是否为空：doc_map 没有任何 feature，且 docs-root 下没有 md。

    2026-11-27 lnkmember 首版实证：docs-root 只有 parsed/、features 为空，规划型模板却写
    “输入为历史系统参考资料”。措辞必须区分“输入为空”与“仅有历史参考资料”；拿不准
    （docs-root 未给出或无法读取）时按非空处理，沿用既有文案。
    """
    if isinstance(doc_map, dict):
        features = doc_map.get("features", [])
        if isinstance(features, list) and features:
            return False
    if not docs_root:
        return False
    try:
        return not any(Path(docs_root).rglob("*.md"))
    except OSError:
        return False


def _planning_no_coverage_note(docs_input_empty: bool) -> str:
    """规划型“无需求覆盖结论”备注；非空输入时与 2026-11-21 起的既有文案逐字相同。"""
    head = (
        "当前 docs 输入为空（无客户需求、无参考资料）"
        if docs_input_empty
        else "当前 docs 输入均为历史参考资料、无已授权客户需求"
    )
    return f"{head}；{_PLANNING_NO_COVERAGE_TAIL}"


def _render_customer_summary(
    doc_map: dict[str, Any] | None,  # noqa: ANY_OK
    planning: bool = False,
    docs_input_empty: bool = False,
) -> str:
    if not doc_map:
        return "## 2A. 需求与决策汇总\n\n（待 doc-map 提供 source_type=customer-requirements / owner-decisions 的 features 后填充）\n"
    grouped: dict[str, dict[str, list[str]]] = defaultdict(lambda: {"files": [], "items": []})
    by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)  # noqa: ANY_OK
    for feat in doc_map.get("features", []):
        # owner-decisions 是 owner 已确认的产品决策输入（如 lnkcard 首期范围），
        # 与客户需求一起进入汇总，保证决策在 PRD 输出可见。
        if feat.get("source_type") in {"customer-requirements", "owner-decisions"}:
            by_file[feat.get("source_file", "")].append(feat)
    for source_file, feats in sorted(by_file.items()):
        current_module = ""
        for feat in sorted(feats, key=lambda item: (int(item.get("depth", 99)), item.get("heading", ""))):
            term = feat.get("normalized_term", "")
            if not term:
                continue
            depth = int(feat.get("depth", 99))
            if depth == 1 or not current_module:
                current_module = term
                grouped[current_module]["files"].append(source_file)
                continue
            if term not in grouped[current_module]["items"]:
                grouped[current_module]["items"].append(term)
    if planning:
        section = "## 2A. 需求与决策输入" if docs_input_empty else "## 2A. 历史资料与已授权决策"
    else:
        section = "## 2A. 需求与决策汇总（客户需求 + owner 决策）"
    lines = [section, "", f"共 {len(grouped)} 个模块。", ""]
    for module, payload in grouped.items():
        files = ", ".join(dict.fromkeys(payload["files"]))
        items = payload["items"]
        lines.append(f"### {module}")
        lines.append(f"- 来源：{files}")
        if items:
            lines.append("- 需求：")
            for item in items:
                lines.append(f"  - {item}")
        else:
            lines.append("- 需求：无下级标题，待补充")
        lines.append("")
    if len(grouped) == 0:
        if planning:
            lines.append(f"- （暂无已授权客户需求模块。{_planning_no_coverage_note(docs_input_empty)}）")
            if docs_input_empty:
                lines.append("- 需求清单与结构类型概览待 docs 输入后补充；目标能力蓝图见第 3 节。")
            else:
                lines.append("- 历史系统资料抽取结果不作为客户需求，见 [需求清单.md](需求清单.md)（历史参考索引）与 3.2 结构类型概览（历史参考证据）。")
        else:
            lines.append("- （暂无）")
    return "\n".join(lines) + "\n"


def _structure_kind_label(kind: str) -> str:
    return {
        "clause-group": "合同条款组",
        "clause-field": "合同字段",
        "data-structure": "数据结构",
        "workflow": "流程",
        "permission": "权限",
        "feature": "功能",
    }.get(kind, kind or "功能")


def _render_structure_summary(requirements: list[dict[str, Any]]) -> str:  # noqa: ANY_OK
    if not requirements:
        return ""
    counts: Counter[str] = Counter(_structure_kind_label(str(req.get("kind", "feature"))) for req in requirements)
    lines = ["## 3.2 结构类型概览", "", "| 类型 | 数量 |", "|---|---|"]
    for label in ("合同条款组", "合同字段", "数据结构", "流程", "权限", "功能"):
        lines.append(f"| {label} | {counts.get(label, 0)} |")
    return "\n".join(lines) + "\n"


def _git_revision(code_root: str) -> tuple[str | None, str | None]:
    try:
        commit = subprocess.run(
            ["git", "-C", code_root, "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        commit_date = subprocess.run(
            ["git", "-C", code_root, "log", "-1", "--format=%cI"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (FileNotFoundError, subprocess.CalledProcessError):
        return None, None
    return commit or None, commit_date.split("T", maxsplit=1)[0] or None


def _render_feature_list(
    capabilities: list[dict[str, Any]],  # noqa: ANY_OK
    project: str = "商管系统",
    code_root: str = "",
) -> str:
    commit, commit_date = _git_revision(code_root)
    status_counts = Counter(
        cap.get("reconciled_status")
        for cap in capabilities
        if cap.get("reconciled_status") in {"existing", "partial", "missing", "explicitly-not-do", "present-unconfirmed"}
    )
    metadata = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "generator": "product-prd-generator",
        "generator_version": "0.1.0",
        "project": project,
        "code_root": code_root,
        "code_commit": commit,
        "code_commit_date": commit_date,
        "commits_since_last_prd": None,
        "item_count": len(capabilities),
        "status_distribution": {
            "existing": status_counts.get("existing", 0),
            "partial": status_counts.get("partial", 0),
            "missing": status_counts.get("missing", 0),
            "explicitly_not_do": status_counts.get("explicitly-not-do", 0),
            "present_unconfirmed": status_counts.get("present-unconfirmed", 0),
        },
        "high_confidence_count": sum(cap.get("confidence") == "high" for cap in capabilities),
    }
    front_matter = yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False)
    lines = ["# 功能清单", ""]
    if project == "lnkmember":
        lines.extend(["| 能力 ID | evidence_state | implementation_status | 置信度 | 证据数 |",
                      "|---|---|---|---|---|"])
    else:
        lines.extend(["| 功能名 | 状态 | 置信度 | 证据数 |", "|---|---|---|---|"])
    for cap in capabilities:
        name = cap.get("name", cap.get("id", ""))
        status = cap.get("reconciled_status", "missing")
        confidence = cap.get("confidence", "low")
        evidence_count = len(cap.get("evidence", []))
        if project == "lnkmember":
            evidence_state = cap.get("evidence_state", "not_scanned")
            implementation_status = cap.get("implementation_status", "unknown")
            lines.append(f"| `{cap['id']}` | {evidence_state} | {implementation_status} | {confidence} | {evidence_count} |")
        else:
            lines.append(f"| {name} | {status} | {confidence} | {evidence_count} |")
    return f"---\n{front_matter}---\n\n" + "\n".join(lines) + "\n"


def _render_gap_analysis(capabilities: list[dict[str, Any]], planning: bool = False, *, project: str = "") -> str:  # noqa: ANY_OK
    gapped = [cap for cap in capabilities if cap.get("gaps")]
    if project == "lnkmember":
        partial = [cap for cap in capabilities if cap.get("implementation_status") == "partial"]
        pending = [cap for cap in capabilities if cap.get("implementation_status") == "unknown"]
        lines = ["# 差距分析", "", f"## 归档部分覆盖（{len(partial)} 项）", "",
                 "以下范围按各归档记录。剩余场景的实现状态待核实。", ""]
        for cap in partial:
            lines.append(f"- **{cap['id']}** › " + "；".join(cap.get("gaps", [])))
        lines.extend(["", f"## 实现证据待核实（{len(pending)} 项）", "",
                      "本体已定义这些能力，本轮未取得可确认实现的归档映射证据。"
                      "实现状态为 `unknown`。逐项见 [待确认项](../review/pending-items.md)。"])
        return "\n".join(lines) + "\n"
    lines = ["# 差距分析", "", f"共 {len(gapped)} 项存在差距。", ""]
    if not gapped and planning:
        pu = sum(1 for cap in capabilities if cap.get("reconciled_status") == "present-unconfirmed")
        lines.append(
            f"说明：代码基线不可用（baseline-unavailable），本轮没有可确认的 existing/partial/missing 差距；"
            f"{pu} 项 present-unconfirmed 为目标能力清单，不是已确认 gap 数量。"
            "差距结论待 W0 领域/契约基线建立后形成。"
        )
        lines.append("")
    for cap in gapped:
        name = cap.get("name", cap.get("id", ""))
        status = cap.get("reconciled_status", "missing")
        gaps = "; ".join(cap.get("gaps", []))
        lines.append(f"- **{name}** ({status}): {gaps}")
    return "\n".join(lines) + "\n"


def _render_evidence_table(capabilities: list[dict[str, Any]], *, project: str = "") -> str:  # noqa: ANY_OK
    lines = ["# 需求证据表", "", "| 功能名 | 证据类型 | 证据引用 |", "|---|---|---|"]
    for cap in capabilities:
        name = cap.get("name", cap.get("id", ""))
        for ev in cap.get("evidence", []):
            ref = ev.get("ref", "")
            if project == "lnkmember" and ev.get("note"):
                ref = f"{ref}（{ev['note']}）"
            lines.append(f"| {name} | {ev.get('kind', '')} | {_md_cell(ref)} |" if project == "lnkmember"
                         else f"| {name} | {ev.get('kind', '')} | {ref} |")
    return "\n".join(lines) + "\n"


def _render_version_plan(capabilities: list[dict[str, Any]]) -> str:  # noqa: ANY_OK
    buckets: dict[str, list[str]] = {label: [] for label in ("P0", "P1", "P2", "P3", "暂缓")}
    roadmap_counts: dict[str, int] = {label: 0 for label in ("P0", "P1", "P2", "P3", "暂缓")}
    delivered = 0
    for cap in capabilities:
        if not cap.get("gaps"):
            continue
        status = cap.get("reconciled_status", "missing")
        # 已交付（existing）能力不进任何未来规划 bucket，仅节首聚合计数
        if status == "existing":
            delivered += 1
            continue
        version = VERSION_BY_STATUS.get(status, "P2")
        # roadmap 播种项是规划元数据：正文聚合为一行，明细由功能清单/差距分析承载
        if cap.get("roadmap_seeded"):
            roadmap_counts[version] += 1
            continue
        name = cap.get("name", cap.get("id", ""))
        gaps = "; ".join(cap.get("gaps", []))
        buckets[version].append(f"{name}：{gaps}" if gaps else name)
    lines = ["## 6. 版本规划", "", "说明：仅列出存在 gap 的能力；已实现且无 gap 的项不进入版本规划。", ""]
    if delivered:
        lines.append(
            f"已交付（existing）{delivered} 项，不再列入规划；明细见功能清单.md 与「当前产品基线」节"
        )
        lines.append("")
    for label in ("P0", "P1", "P2", "P3", "暂缓"):
        items = buckets[label]
        roadmap_n = roadmap_counts[label]
        lines.append(f"### {label}（{len(items) + roadmap_n} 项）")
        if roadmap_n:
            lines.append(
                f"- roadmap 目标能力 {roadmap_n} 项：本体声明的未实施目标"
                "（明细见功能清单与差距分析），按需求证据优先级排序后进入后续版本规划"
            )
        if items:
            for item in items:
                lines.append(f"- {item}")
        elif not roadmap_n:
            lines.append("- （无）")
        lines.append("")
    return "\n".join(lines)


def _render_image_refs(capabilities: list[dict[str, Any]]) -> str:  # noqa: ANY_OK
    lines = ["## 7. 界面 / 流程参考", ""]
    seen: set[str] = set()
    for cap in capabilities:
        for ev in cap.get("evidence", []):
            if ev.get("kind") == "image":
                ref = ev.get("ref", "")
                if ref and ref not in seen:
                    seen.add(ref)
                    lines.append(f"- {ref}")
    if len(seen) == 0:
        lines.append("- （暂无图片证据，待 raw/ 转换后补充）")
    return "\n".join(lines) + "\n"


def _render_risks(capabilities: list[dict[str, Any]]) -> str:  # noqa: ANY_OK
    low_conf = [cap for cap in capabilities if cap.get("confidence") == "low"]
    # roadmap 播种项的 gap 合并为一条聚合风险：规划项非运行时缺陷，明细见差距分析
    roadmap = [cap for cap in low_conf if cap.get("roadmap_seeded")]
    others = [cap for cap in low_conf if not cap.get("roadmap_seeded")]
    lines = ["## 8. 风险与待确认项", "", f"低置信度能力：{len(low_conf)} 项", ""]
    if roadmap:
        lines.append(
            f"- {len(roadmap)} 项本体目标能力未实施（roadmap）：为规划项非运行时缺陷，明细见差距分析.md"
        )
    for cap in others:
        name = cap.get("name", cap.get("id", ""))
        gaps = "; ".join(cap.get("gaps", []))
        lines.append(f"- **{name}**: {gaps}")
    return "\n".join(lines) + "\n"


def _md_cell(value: object) -> str:
    return str(value or "—").replace("|", "／").replace("\n", " ").strip() or "—"


def _customer_refs(cap: dict[str, Any]) -> list[str]:  # noqa: ANY_OK
    refs: list[str] = []
    for ev in cap.get("evidence", []):
        if ev.get("kind") != "doc":
            continue
        ref = str(ev.get("ref", "")).strip()
        if ref.startswith("customer:"):
            ref = ref.replace("customer:", "", 1).strip()
        if ref and ref not in refs:
            refs.append(ref)
    return refs


def _handoff_priority(cap: dict[str, Any]) -> str:  # noqa: ANY_OK
    status = str(cap.get("reconciled_status", "missing"))
    customers = _customer_refs(cap)
    evidence_count = len(cap.get("evidence", []))
    if status == "missing" and len(customers) >= 2:
        return "P0"
    if status == "partial" and len(customers) >= 2:
        return "P1"
    if status == "missing" and evidence_count >= 1:
        return "P1"
    if status == "partial":
        return "P1"
    return "P2"


def _slugify_change_id(raw: str, fallback_index: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    if slug:
        return slug[:64]
    return f"prd-gap-{fallback_index:02d}"


def _build_handoff_changes(capabilities: list[dict[str, Any]]) -> list[dict[str, Any]]:  # noqa: ANY_OK
    candidates = [
        cap for cap in capabilities
        if cap.get("gaps")
        and str(cap.get("reconciled_status", "")) in {"missing", "partial"}
        and str(cap.get("confidence", "low")) != "low"
    ]
    priority_rank = {"P0": 0, "P1": 1, "P2": 2}
    changes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, cap in enumerate(candidates, 1):
        cap_id = str(cap.get("id") or cap.get("name") or "")
        name = str(cap.get("name") or cap_id or f"gap-{idx}")
        priority = _handoff_priority(cap)
        change_id = _slugify_change_id(cap_id or name, idx)
        base_id = change_id
        suffix = 2
        while change_id in seen_ids:
            tail = f"-{suffix}"
            change_id = f"{base_id[:64 - len(tail)]}{tail}"
            suffix += 1
        seen_ids.add(change_id)
        changes.append({
            "change_id": change_id,
            "title": name,
            "priority": priority,
            "current_status": str(cap.get("reconciled_status", "missing")),
            "confidence": str(cap.get("confidence", "low")),
            "customers": _customer_refs(cap),
            "evidence_count": len(cap.get("evidence", [])),
            "gaps": [str(g) for g in cap.get("gaps", [])],
            "mi_action": (
                "目标项目确认后优先进入本轮 OpenSpec"
                if priority == "P0"
                else "目标项目确认后进入后续 OpenSpec 或 backlog"
            ),
        })
    return sorted(changes, key=lambda c: (priority_rank.get(str(c["priority"]), 9), str(c["change_id"])))


_PLANNING_CHANGES_STATUS = "baseline-unavailable"
_PLANNING_CHANGES_REASON = (
    "代码基线不可用（baseline-unavailable：仓库骨架存在、无提交/无业务代码/无测试），"
    "没有可确认的 existing/partial/missing gap；changes 为空不等于无需实施。"
    "当前不生成 OpenSpec change，后续先做 W0 领域/契约基线，"
    "待基线建立且需求获得授权后再评估差距与 change 拆分。"
)
_PLANNING_CHANGES_REASON_TECHNICAL_ONLY = (
    "业务代码基线不可用（baseline-unavailable：仓库为技术骨架，已有提交与技术的 scope，无业务代码与业务 spec），"
    "没有可确认的 existing/partial/missing gap；changes 为空不等于无需实施。"
    "当前不生成 OpenSpec change，后续先做 W0 领域/契约基线，"
    "待基线建立且需求获得授权后再评估差距与 change 拆分。"
)


def _planning_changes_reason(scan_coverage: object) -> str:
    return (
        _PLANNING_CHANGES_REASON_TECHNICAL_ONLY
        if _is_technical_only_baseline_coverage(scan_coverage)
        else _PLANNING_CHANGES_REASON
    )


def _render_prd_handoff(inputs: RenderInputs, output_dir: Path, code_root: str, planning: bool = False) -> str:
    project = str(inputs.reconcile.get("project", "商管系统"))
    capabilities = inputs.reconcile.get("capabilities", [])
    if project == "lnkmember":
        return (
            "# LnkMember 产品级基线评审入口\n\n"
            "OPC 审阅与独立实施授权均待确认。\n\n"
            "- [产品 PRD 候选](产品PRD.md)\n"
            "- [功能清单](功能清单.md) / [需求证据表](需求证据表.md) / [差距分析](差距分析.md)\n"
            "- [能力证据待确认项](../review/pending-items.md)\n"
        )
    stats = _status_stats(capabilities)
    changes = _build_handoff_changes(capabilities)
    planning = planning or _is_planning_mode(capabilities, inputs.doc_map)
    by_priority: dict[str, list[dict[str, Any]]] = {"P0": [], "P1": [], "P2": []}
    for change in changes:
        by_priority.setdefault(str(change["priority"]), []).append(change)

    lines = [
        f"# {project} PRD 实施交接包",
        "",
        f"> 本文件由 product-prd-generator 自动生成，供目标业务系统项目（如 `{code_root}`）评估并拆 OpenSpec change。PRD 侧只提供证据、优先级和建议拆分；最终是否新建 change、如何实现、如何验证，由目标项目会话决定。",
        "",
        "## 1. 交接边界",
        "",
        "- PRD 侧负责：目标蓝图、客户/竞品证据、当前能力差距、建议优先级、建议 change 粒度。",
        "- 目标项目侧负责：读取本项目 `AGENTS.md`、`openspec/specs/`、代码和测试基线，确认是否已有覆盖，创建并执行 OpenSpec change。",
        "- 禁止在 PRD 会话中直接修改目标项目代码或创建目标项目 change。",
        "",
        "## 2. 源产物",
        "",
        f"- `产品PRD.md`：{(output_dir / '产品PRD.md').resolve()}",
        f"- `功能清单.md`：{(output_dir / '功能清单.md').resolve()}",
        f"- `差距分析.md`：{(output_dir / '差距分析.md').resolve()}",
        f"- `需求证据表.md`：{(output_dir / '需求证据表.md').resolve()}",
        f"- `suggested-openspec-changes.yaml`：{(output_dir / 'suggested-openspec-changes.yaml').resolve()}",
        f"- `mi-consumption-prompt.md`：{(output_dir / 'mi-consumption-prompt.md').resolve()}",
        "",
        "## 3. 当前能力概览",
        "",
        "| 状态 | 数量 |",
        "|---|---:|",
        f"| existing | {stats.get('existing', 0)} |",
        f"| partial | {stats.get('partial', 0)} |",
        f"| missing | {stats.get('missing', 0)} |",
        f"| present-unconfirmed（目标能力，实现证据待核实） | {stats.get('present-unconfirmed', 0)} |",
        f"| explicitly-not-do | {stats.get('explicitly-not-do', 0)} |",
        "",
        "## 4. 目标项目执行入口",
        "",
        "| 场景 | 目标项目 Agent | 做法 |",
        "|---|---|---|",
        "| 首版 PRD / 大差异 / 多 change | Prometheus | 先输出 Implementation Plan v1，不直接创建 change（openspec-ff-change） |",
        "| 增量 gap / 单个明确缺口 | Sisyphus | 先核对现有 spec/code，再创建一个普通 change |",
        "| change 执行 | Atlas | apply change（openspec-apply-change / `opsx apply`）后补齐实现、测试、证据 |",
        "| verify 失败 / 根因复杂 | Hephaestus - Deep Agent | 只修当前 change 的失败项 |",
        "",
        "## 5. 建议 OpenSpec 拆分",
        "",
    ]
    if not changes:
        if planning:
            lines.append(_planning_changes_reason(inputs.reconcile.get("scan_coverage")))
        else:
            lines.append("当前未发现需要交接给目标项目的 missing/partial gap。")
    for priority in ("P0", "P1", "P2"):
        items = by_priority.get(priority, [])
        lines.extend([f"### {priority}（{len(items)} 项）", ""])
        if not items:
            lines.extend(["- （无）", ""])
            continue
        lines.append("| 建议 change id | 能力 | 当前状态 | 客户证据 | gap 摘要 |")
        lines.append("|---|---|---|---|---|")
        for item in items:
            customers = ", ".join(item["customers"][:4]) if item["customers"] else "—"
            raw_summary = "; ".join(item["gaps"])
            gap_summary = (raw_summary[:117] + "…") if len(raw_summary) > 120 else (raw_summary or "—")
            lines.append(
                f"| `{_md_cell(item['change_id'])}` | {_md_cell(item['title'])} | {_md_cell(item['current_status'])} | {_md_cell(customers)} | {_md_cell(gap_summary)} |"
            )
        lines.append("")
    lines.extend([
        "## 6. 回写要求",
        "",
        "目标项目 change 归档后，PRD 侧应回写：",
        "",
        "1. 更新 `功能清单.md` / 覆盖度矩阵中的状态。",
        "2. 在 `差距分析.md` 或增量 gap 报告中标注已处理、合并、暂缓或误判。",
        "3. 如发现 code_map 漏扫，优先修 code_map / ontology 映射，不把漏扫误写成新需求。",
        "",
    ])
    return "\n".join(lines)


def _render_mi_consumption_prompt(project: str, output_dir: Path, code_root: str) -> str:
    handoff = (output_dir / "PRD实施交接包.md").resolve()
    changes = (output_dir / "suggested-openspec-changes.yaml").resolve()
    return f"""# {project} / 目标项目消费提示词

在目标项目目录（如 `{code_root}`）启动 OpenCode 后使用。

```text
请先读取当前项目 AGENTS.md、openspec/specs/、相关代码和测试基线，再消费 PRD 交接包，不要直接创建 change。

PRD 项目：{project}
PRD 实施交接包：{handoff}
建议 OpenSpec 拆分：{changes}

请先输出目标项目 Implementation Plan v1：
1) 哪些 gap 已被现有 spec/code 覆盖，只是 PRD code_map 漏判
2) 哪些是真缺口，按 P0/P1/P2 分级
3) 哪些建议合并成一个 change，哪些必须拆开
4) 建议的普通 <CHANGE_ID> 清单、依赖顺序、验收标准和回归范围
5) 哪些问题需要我确认

如果 P0/P1 项超过 3 个、存在跨模块依赖或需要多轮迁移，请使用 Prometheus 先规划；如果只是单个明确缺口，请切 Sisyphus 创建普通 OpenSpec change。
等我确认 Plan 后，再创建或更新 OpenSpec change。
```
"""


def _write_handoff_outputs(inputs: RenderInputs, output_dir: Path, code_root: str) -> None:
    project = str(inputs.reconcile.get("project", "商管系统"))
    capabilities = inputs.reconcile.get("capabilities", [])
    changes = [] if project == "lnkmember" else _build_handoff_changes(capabilities)
    planning = _is_planning_mode(capabilities, inputs.doc_map)
    payload = {
        "project": project,
        "generated_by": "product-prd-generator",
        "handoff_boundary": "PRD side provides evidence and suggested grouping; target project owns OpenSpec decisions and implementation.",
        "source_files": {
            "prd": "产品PRD.md",
            "feature_list": "功能清单.md",
            "gap_analysis": "差距分析.md",
            "evidence_table": "需求证据表.md",
        },
        "changes": changes,
    }
    if project == "lnkmember":
        payload["changes_status"] = "pending-opc-review"
        payload["handoff_boundary"] = "OPC baseline review only; implementation requires separate authorization."
    elif planning and not changes:
        payload["changes_status"] = _PLANNING_CHANGES_STATUS
        payload["changes_reason"] = _planning_changes_reason(inputs.reconcile.get("scan_coverage"))
    (output_dir / "PRD实施交接包.md").write_text(
        _render_prd_handoff(inputs, output_dir, code_root), encoding="utf-8"
    )
    (output_dir / "suggested-openspec-changes.yaml").write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    prompt = (
        "# LnkMember 评审候选\n\n后续实施以 OPC 裁定与独立实施授权为准。\n"
        if project == "lnkmember" else _render_mi_consumption_prompt(project, output_dir, code_root)
    )
    (output_dir / "mi-consumption-prompt.md").write_text(prompt, encoding="utf-8")


def _render_unmatched_requirements(  # noqa: ANY_OK
    capabilities: list[dict[str, Any]], planning: bool = False, docs_input_empty: bool = False
) -> str:
    missing = [cap for cap in capabilities if cap.get("reconciled_status") == "missing"]
    if not missing:
        if planning:
            pu = sum(1 for cap in capabilities if cap.get("reconciled_status") == "present-unconfirmed")
            return (
                "## 5. 需求覆盖结论\n\n"
                f"{_planning_no_coverage_note(docs_input_empty)}\n\n"
                f"- 现有 {pu} 项均为目标能力清单（present-unconfirmed），不是已确认 gap 数量；"
                "代码基线不可用（baseline-unavailable），没有可确认的 existing/partial/missing gap。\n"
                "- 需求覆盖结论待 W0 领域/契约基线建立且客户需求获得授权后才能形成。\n"
            )
        return "## 5. 客户需求未覆盖\n\n当前所有客户需求均在代码能力范围内有对应。\n"
    missing.sort(key=lambda c: (-len(c.get("evidence", [])), c.get("name", "")))
    # roadmap 播种项：本体目标需求暂无代码承接，属规划元数据——正文聚合，
    # 明细由需求清单.md / 差距分析.md 承载，不逐条重复。
    roadmap = [cap for cap in missing if cap.get("roadmap_seeded")]
    others = [cap for cap in missing if not cap.get("roadmap_seeded")]
    lines = [
        "## 5. 客户需求未覆盖",
        "",
        f"共 {len(missing)} 项客户明确提出但当前代码无对应能力的需求：",
        "",
    ]
    if roadmap:
        lines.append(
            f"- roadmap 目标能力 {len(roadmap)} 项：本体声明的目标需求暂无代码承接，"
            "明细见需求清单.md 与差距分析.md"
        )
    for cap in others:
        name = cap.get("name", cap.get("id", ""))
        evidence = cap.get("evidence", [])
        clients = [e.get("ref", "").replace("customer:", "") for e in evidence if e.get("kind") == "doc"]
        client_str = ", ".join(clients[:4])
        if len(clients) > 4:
            client_str += f" 等 {len(clients)} 个客户"
        lines.append(f"- **{name}** ← {client_str}")
    return "\n".join(lines) + "\n"


def _req_source_cell(req: dict[str, Any]) -> str:  # noqa: ANY_OK
    """来源列：客户名缺失时回退原始资料路径（禁止空来源列）。"""
    return str(req.get("source_customer", "") or req.get("source_file", "") or "—").replace("|", "\\|")


def _render_requirement_list(requirements: list[dict[str, Any]], planning: bool = False) -> str:  # noqa: ANY_OK
    """Six-dimension requirement table with auto-suggested priority (Rule 3B)."""
    if not requirements:
        return ""
    priority_order = {"高": 0, "中": 1, "低": 2}
    kind_order = {"合同条款组": 0, "合同字段": 1, "数据结构": 2, "流程": 3, "权限": 4, "功能": 5}
    reqs_sorted = sorted(
        requirements,
        key=lambda r: (
            kind_order.get(_structure_kind_label(str(r.get("kind", "feature"))), 4),
            priority_order.get(r.get("priority", "低"), 3),
            r.get("scenario", ""),
            r.get("sub_scenario", ""),
        ),
    )
    kind_counts = Counter(_structure_kind_label(str(r.get("kind", "feature"))) for r in reqs_sorted)
    high = sum(1 for r in reqs_sorted if r.get("priority") == "高")
    med = sum(1 for r in reqs_sorted if r.get("priority") == "中")
    low = sum(1 for r in reqs_sorted if r.get("priority") == "低")
    if planning:
        section_title = "## 3.5 需求清单（历史参考索引）"
        count_line = f"共 {len(reqs_sorted)} 条历史参考条目（历史系统资料抽取，非已授权客户需求；来源列为原始资料相对路径）。"
    else:
        section_title = "## 3.5 需求清单（六维框架）"
        count_line = f"共 {len(reqs_sorted)} 条需求。优先级分布：高 {high} / 中 {med} / 低 {low}。"
    lines = [
        section_title,
        "",
        f"结构分布：合同条款组 {kind_counts.get('合同条款组', 0)} / 合同字段 {kind_counts.get('合同字段', 0)} / 数据结构 {kind_counts.get('数据结构', 0)} / 流程 {kind_counts.get('流程', 0)} / 权限 {kind_counts.get('权限', 0)} / 功能 {kind_counts.get('功能', 0)}。",
        count_line,
        f"本节列出前 100 条（按优先级排序），完整清单见 [需求清单.md](需求清单.md)。",
        "",
        "| 类型 | 场景 | 子场景 | 功能 | 条款路径 | 痛点/描述 | 来源 | 优先级 | 代码状态 | 匹配能力 |",
        "|------|------|--------|------|------|-----------|------|--------|---------|---------|",
    ]
    for req in reqs_sorted[:100]:
        kind = _structure_kind_label(str(req.get("kind", "feature")))
        scenario = req.get("scenario", "未分类")
        sub = req.get("sub_scenario", "") or "—"
        func = req.get("function", "")
        clause_path = req.get("clause_path", "") or "—"
        nearby = req.get("nearby_text", "") or "—"
        if len(nearby) > 60:
            nearby = nearby[:60] + "…"
        customer = _req_source_cell(req)
        priority = req.get("priority", "低")
        status = req.get("code_status", "unmatched")
        matched = req.get("matched_capability", "") or "—"
        lines.append(f"| {kind} | {scenario} | {sub} | {func} | {clause_path} | {nearby} | {customer} | {priority} | {status} | {matched} |")
    return "\n".join(lines) + "\n"


def _render_requirement_list_file(requirements: list[dict[str, Any]], planning: bool = False) -> str:  # noqa: ANY_OK
    """Standalone 需求清单.md with groupable six-dimension table."""
    if not requirements:
        return "# 需求清单\n\n（暂无结构化需求）\n"
    priority_order = {"高": 0, "中": 1, "低": 2}
    reqs_sorted = sorted(
        requirements,
        key=lambda r: (
            r.get("scenario", ""),
            r.get("sub_scenario", ""),
            priority_order.get(r.get("priority", "低"), 3),
        ),
    )
    if planning:
        lines = [
            "# 需求清单（历史参考索引）",
            "",
            f"共 {len(reqs_sorted)} 条历史参考条目（历史系统资料抽取，非已授权客户需求，不构成需求授权）。",
            "来源列为原始资料相对路径（provenance），供审计追溯；需求授权与优先级确认待客户/owner 输入后进行。",
            "",
            "| 类型 | 场景 | 子场景 | 功能 | 条款路径 | 痛点/描述 | 来源 | 优先级 | 代码状态 | 匹配能力 |",
            "|------|------|--------|------|------|-----------|------|--------|---------|---------|",
        ]
    else:
        lines = [
            "# 需求清单（六维框架）",
            "",
            f"共 {len(reqs_sorted)} 条需求。",
            "",
            "| 类型 | 场景 | 子场景 | 功能 | 条款路径 | 痛点/描述 | 来源 | 优先级 | 代码状态 | 匹配能力 |",
            "|------|------|--------|------|------|-----------|------|--------|---------|---------|",
        ]
    for req in reqs_sorted:
        kind = _structure_kind_label(str(req.get("kind", "feature")))
        scenario = req.get("scenario", "未分类")
        sub = req.get("sub_scenario", "") or "—"
        func = req.get("function", "")
        clause_path = req.get("clause_path", "") or "—"
        nearby = req.get("nearby_text", "") or "—"
        if len(nearby) > 80:
            nearby = nearby[:80] + "…"
        customer = _req_source_cell(req)
        priority = req.get("priority", "低")
        status = req.get("code_status", "unmatched")
        matched = req.get("matched_capability", "") or "—"
        lines.append(f"| {kind} | {scenario} | {sub} | {func} | {clause_path} | {nearby} | {customer} | {priority} | {status} | {matched} |")
    return "\n".join(lines) + "\n"


def _load_ontology(project: str = "商管系统") -> dict[str, Any]:  # noqa: ANY_OK
    ontology_path = ontology_path_for_project(project)
    if not ontology_path.is_file():
        return {}
    if ontology_path.suffix.lower() != ".yaml":
        return {}
    return yaml.safe_load(ontology_path.read_text(encoding="utf-8")) or {}


def _classify_module(req: dict[str, Any], ontology: dict[str, Any]) -> str:  # noqa: ANY_OK
    modules = ontology.get("modules", {})
    if not isinstance(modules, dict):
        return "未分类"
    scenario = str(req.get("scenario", ""))
    function = str(req.get("function", ""))
    combined = scenario + " " + function
    best_module = "未分类"
    best_score = 0
    for mod_name, mod_data in modules.items():
        if not isinstance(mod_data, dict):
            continue
        for alias in mod_data.get("aliases", []):
            if isinstance(alias, str) and alias in combined:
                score = len(alias)
                if score > best_score:
                    best_score = score
                    best_module = mod_name
    return best_module


def _render_module_summary(requirements: list[dict[str, Any]], project: str = "商管系统", planning: bool = False) -> str:  # noqa: ANY_OK
    ontology = _load_ontology(project)
    if not ontology:
        return ""
    module_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "matched": 0, "unmatched": 0, "高": 0, "中": 0, "低": 0}
    )
    for req in requirements:
        module = _classify_module(req, ontology)
        stats = module_stats[module]
        stats["total"] += 1
        if req.get("matched_capability"):
            stats["matched"] += 1
        else:
            stats["unmatched"] += 1
        stats[req.get("priority", "低")] += 1
    if not requirements:
        return "## 3A. 需求模块汇总\n\n（本次生成未纳入需求材料，无需求-模块映射。）\n"
    if planning:
        lines = [
            "## 3A. 历史参考条目分布（非客户需求）",
            "",
            f"按业务模块聚合 {len(requirements)} 条历史参考条目（历史系统资料抽取，非已授权客户需求）：",
            "",
            "| 模块 | 条目数 | 已匹配 | 未匹配 | 高 | 中 | 低 |",
            "|------|--------|--------|--------|---|---|---|",
        ]
    else:
        lines = [
            "## 3A. 需求模块汇总",
            "",
            f"按业务模块聚合 {len(requirements)} 条需求：",
            "",
            "| 模块 | 需求数 | 已匹配 | 未匹配 | 高 | 中 | 低 |",
            "|------|--------|--------|--------|---|---|---|",
        ]
    for module in sorted(module_stats, key=lambda m: -module_stats[m]["total"]):
        s = module_stats[module]
        lines.append(f"| {module} | {s['total']} | {s['matched']} | {s['unmatched']} | {s['高']} | {s['中']} | {s['低']} |")
    return "\n".join(lines) + "\n"


def _render_priority_review(
    requirements: list[dict[str, Any]],  # noqa: ANY_OK
    planning: bool = False,
    pending_pointer: str = "",
    docs_input_empty: bool = False,
) -> str:
    """高优先级需求 review 清单 — standalone file for human review。

    规划型兜底与产品无关（2026-11-27 泛化）：能力级待确认项指向 pending-items.md；
    产品级待确认项只指向产品自己的 reconciliation 台账（``pending_pointer``，解析不到
    就不写），不在文案里列举任何产品的待决策项。
    """
    high_reqs = sorted(
        [r for r in requirements if r.get("priority") == "高"],
        key=lambda r: (r.get("scenario", ""), r.get("source_customer", "")),
    )
    if not high_reqs:
        if planning:
            sentence = "目标能力均为 present-unconfirmed。能力级待确认项逐项见 review/pending-items.md"
            if pending_pointer:
                sentence += (
                    f"；产品级待确认项（待决策项、跨产品契约等）以 `{pending_pointer}` 下的 "
                    "open 项台账与 owner 决策记录为准，不在本 PRD 内复制"
                )
            lines = [
                "# 高优先级需求 review 清单",
                "",
                (
                    "当前无已授权高优先级客户需求（docs 输入为空，无任何客户需求或参考资料）。"
                    if docs_input_empty
                    else "当前无已授权高优先级客户需求（docs 输入均为历史参考资料，未经客户/owner 授权）。"
                ),
                "",
                sentence + "。需求授权后本清单再行更新。",
            ]
            return "\n".join(lines) + "\n"
        return "# 高优先级需求 review 清单\n\n当前无高优先级需求。\n"
    lines = [
        "# 高优先级需求 review 清单",
        "",
        f"共 {len(high_reqs)} 条高优先级需求，请逐条确认：",
        "",
    ]
    for i, req in enumerate(high_reqs, 1):
        kind = _structure_kind_label(str(req.get("kind", "feature")))
        func = req.get("function", "")
        scenario = req.get("scenario", "未分类")
        sub = req.get("sub_scenario", "")
        clause_path = req.get("clause_path", "")
        nearby = req.get("nearby_text", "")
        customer = req.get("source_customer", "") or (
            "owner 决策" if req.get("source_type") == "owner-decisions" else "未知"
        )
        status = req.get("code_status", "unmatched")
        matched = req.get("matched_capability", "") or "未匹配"
        lines.append(f"## {i}. {func}")
        lines.append(f"- 类型：{kind}")
        lines.append(f"- 场景：{scenario}" + (f" > {sub}" if sub else ""))
        if clause_path:
            lines.append(f"- 条款路径：{clause_path}")
        lines.append(f"- 来源：{customer}")
        lines.append(f"- 代码状态：{status}")
        lines.append(f"- 匹配能力：{matched}")
        if nearby:
            lines.append(f"- 描述：{nearby[:120]}")
        lines.append("- [ ] 确认为真实需求")
        lines.append("- [ ] 优先级合理")
        lines.append("- [ ] 备注：")
        lines.append("")
    return "\n".join(lines) + "\n"


# ── Blueprint rendering ───────────────────────────────────────────────────

_BLUEPRINT_FILES = [
    "蓝图方案", "蓝图规划", "华侨城集团资产数字化",
    "创鸿集团", "创鸿商业管理", "奥克斯商管",
]


def _classify_doc_type(source_file: str) -> str:
    for p in _BLUEPRINT_FILES:
        if p in source_file:
            return "blueprint"
    if "功能手册" in source_file or "功能清单" in source_file:
        return "manual"
    if "操作手册" in source_file or "操作指引" in source_file:
        return "operation"
    if "管理制度" in source_file:
        return "management"
    return "reference"


_ROLE_KEYWORDS = [
    "招商专员", "招商经理", "招商总监",
    "财务专员", "财务经理", "财务总监",
    "物业专员", "物业经理", "物业总监",
    "营运专员", "营运经理", "营运总监",
    "工程部", "信息部", "项目管理", "项目总",
    "专员", "经理", "总监", "主管",
]


def _extract_roles(text: str) -> list[str]:
    found: list[str] = []
    for role in _ROLE_KEYWORDS:
        if role in text and role not in found:
            if role in ("专员", "经理", "总监", "主管"):
                if not any(r != role and r.endswith(role) for r in found):
                    found.append(role)
            else:
                found.append(role)
    return found[:3]


_STATUS_ICON = {"existing": "✅", "partial": "⚠️", "missing": "❌", "unmatched": "🔍", "present-unconfirmed": "🎯"}

_DEPT_MAP: dict[str, list[str]] = {
    "招商": ["招商", "招商专员", "招商经理", "招商总监", "招商中心", "租赁部"],
    "营运": ["营运", "营运专员", "营运经理", "营运总监", "运营", "经营"],
    "物业": ["物业", "物业专员", "物业经理", "物业总监", "物管", "工程部"],
    "财务": ["财务", "财务专员", "财务经理", "财务总监", "财务管理部"],
    "推广": ["推广", "企划", "市场推广", "策划"],
    "信息": ["信息", "信息部", "IT", "系统管理员"],
    "项目": ["项目总", "副总", "项目管理"],
}


def _extract_depts(text: str) -> str:
    found: list[str] = []
    for dept, keywords in _DEPT_MAP.items():
        if any(kw in text for kw in keywords) and dept not in found:
            found.append(dept)
    return "、".join(found) if found else "—"


def _infer_platform(text: str) -> str:
    if any(kw in text for kw in ["移动", "APP", "手机", "微信", "小程序", "移动端", "租户服务平台"]):
        return "移动端"
    return "PC端"


def _render_mod_tables(mod_tables: list[TableMeta]) -> list[str]:
    if not mod_tables:
        return []
    lines = [
        f"**数据模型**（{len(mod_tables)} 张表）：",
        "",
        "| 表名 | 中文名 | 字段数 | 关键字段 |",
        "| --- | --- | --- | --- |",
    ]
    for t in sorted(mod_tables, key=lambda x: x.name):
        kf = pick_key_fields(t.fields)
        lines.append(f"| `{t.name}` | {t.cn} | {len(t.fields)} | {kf or '—'} |")
    lines.append("")
    return lines


def _render_blueprint_modules(
    requirements: list[dict[str, Any]],  # noqa: ANY_OK
    capabilities: list[dict[str, Any]],  # noqa: ANY_OK
    ontology: dict[str, Any],  # noqa: ANY_OK
    tables_by_module: dict[str, list[TableMeta]] | None = None,
    project: str = "商管系统",
) -> str:
    """Render PRD by business module — blueprint style with field-level specs."""
    modules = ontology.get("modules", {})
    if not isinstance(modules, dict) or not modules:
        return ""
    cap_by_id: dict[str, dict[str, Any]] = {str(c.get("id", "")): c for c in capabilities}  # noqa: ANY_OK
    module_reqs: dict[str, list[dict[str, Any]]] = defaultdict(list)  # noqa: ANY_OK
    for req in requirements:
        mod = _classify_module(req, ontology)
        module_reqs[mod].append(req)
    mod_names = list(modules.keys())
    lines = ["## 3. 业务模块详细设计", ""]
    if project == "lnkmember":
        lines.extend(["以下场景来自产品本体。能力级归档覆盖见功能清单与差距分析。", ""])

    # Load field specs for resource management (商管 only; other products return {})
    field_specs = _load_field_specs(project)

    for idx, (mod_name, mod_data) in enumerate(modules.items()):
        if not isinstance(mod_data, dict):
            continue
        reqs = module_reqs.get(mod_name, [])
        sub_funcs = mod_data.get("sub_functions", {})
        mod_cap_ids: set[str] = set()
        for sub in sub_funcs.values():
            if isinstance(sub, dict):
                mod_cap_ids.update(str(c) for c in sub.get("capabilities", []))
        mod_caps = [cap_by_id[c] for c in mod_cap_ids if c in cap_by_id]
        existing_count = sum(1 for c in mod_caps if c.get("reconciled_status") == "existing")
        missing_count = sum(1 for c in mod_caps if c.get("reconciled_status") == "missing")
        mod_tables = (tables_by_module or {}).get(mod_name, [])
        lines.append(f"### 3.{idx + 1} {mod_name}")
        lines.append("")
        desc = mod_data.get("description", "")
        if desc:
            lines.append(f"> {desc}")
            lines.append("")
        aliases = mod_data.get("aliases", [])
        if aliases:
            lines.append(f"**关键词**：{', '.join(str(a) for a in aliases[:6])}")
            lines.append("")
        header = f"**需求**：{len(reqs)} 条 | **能力**：{len(mod_caps)} 项（✅{existing_count} / ❌{missing_count}）"
        if project == "lnkmember":
            counts = Counter(cap.get("implementation_status", "unknown") for cap in mod_caps)
            distribution = " / ".join(f"{key} {counts[key]}" for key in ("existing", "partial", "unknown"))
            header = f"**能力**：{len(mod_caps)} 项（{distribution}）"
        if mod_tables:
            header += f" | **数据表**：{len(mod_tables)} 张"
        lines.append(header)
        lines.append("")
        if reqs:
            kind_counts = Counter(_structure_kind_label(str(req.get("kind", "feature"))) for req in reqs)
            lines.append(
                f"**结构类型**：数据结构 {kind_counts.get('数据结构', 0)} / 流程 {kind_counts.get('流程', 0)} / 权限 {kind_counts.get('权限', 0)} / 功能 {kind_counts.get('功能', 0)}"
            )
            lines.append("")

        # If field specs exist for this module's sub_functions, render field-level tables
        mod_has_specs = field_specs and any(
            sub_name in field_specs or sub_name.removesuffix("管理") in field_specs
            for sub_name in sub_funcs
        )
        if mod_has_specs:
            for sub_name, sub_data in sub_funcs.items():
                if not isinstance(sub_data, dict):
                    continue
                spec = field_specs.get(sub_name) or field_specs.get(sub_name.removesuffix("管理"))
                if spec and isinstance(spec, dict):
                    lines.extend(_render_field_spec_module(sub_name, spec, cap_by_id))
                else:
                    cap_ids = sub_data.get("capabilities", [])
                    if cap_ids:
                        cap = cap_by_id.get(str(cap_ids[0]))
                        if cap:
                            status = str(cap.get("reconciled_status", "missing"))
                            icon = _STATUS_ICON.get(status, "✅")
                            lines.append(f"#### {sub_name}")
                            lines.append(f"- {icon} {cap.get('name', cap_ids[0])[:30]}")
                            lines.append("")
            lines.extend(_render_mod_tables(mod_tables))
            lines.append("---")
            lines.append("")
            continue

        # Otherwise: group requirements by sub_function (existing approach)
        sub_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)  # noqa: ANY_OK
        ungrouped: list[dict[str, Any]] = []
        for req in reqs:
            func_text = str(req.get("function", "")) + " " + str(req.get("nearby_text", ""))
            matched_sub = False
            for sub_name, sub_data in sub_funcs.items():
                if not isinstance(sub_data, dict):
                    continue
                for term in sub_data.get("terms", []):
                    if isinstance(term, str) and term in func_text:
                        sub_groups[sub_name].append(req)
                        matched_sub = True
                        break
                if matched_sub:
                    break
            if not matched_sub:
                ungrouped.append(req)

        for sub_name, sub_data in sub_funcs.items():
            if not isinstance(sub_data, dict):
                continue
            sub_r = sub_groups.get(sub_name, [])
            sub_role = str(sub_data.get("role", "—"))
            curated = sub_data.get("scenarios", [])
            lines.append(f"#### {sub_name}" + (f"（{sub_role}）" if sub_role != "—" else ""))
            lines.append("")

            if curated and isinstance(curated, list):
                for sc in curated:
                    if not isinstance(sc, dict):
                        continue
                    sc_name = str(sc.get("name", ""))
                    sc_desc = str(sc.get("description", ""))
                    sc_source = str(sc.get("source", ""))
                    cap_ids = sub_data.get("capabilities", [])
                    cap = cap_by_id.get(str(cap_ids[0])) if cap_ids else None
                    status = str(cap.get("reconciled_status", "existing")) if cap else "existing"
                    icon = _STATUS_ICON.get(status, "✅")
                    lines.append(f"> **{sc_name}**")
                    lines.append(f"> {sc_desc}")
                    if sc_source:
                        source_line = f"> — 本体来源：{sc_source}" if project == "lnkmember" else (
                            f"> — 来源：{sc_source} | 状态：{icon} {status}"
                        )
                        lines.append(source_line)
                    lines.append("")
                if sub_r:
                    lines.append("*客户需求证据*：")
                    seen_t: set[str] = set()
                    for req in sorted(sub_r, key=lambda r: r.get("priority", "低"))[:5]:
                        term = req.get("normalized_term", "")
                        if term in seen_t:
                            continue
                        seen_t.add(term)
                        func = str(req.get("function", ""))[:30]
                        customer = str(req.get("source_customer", "")) or "—"
                        lines.append(f"- {func}（{customer}）")
                    lines.append("")
            elif sub_r:
                lines.append("| 类型 | 角色 | 场景 | 场景描述 | 状态 | 来源 | 端点 |")
                lines.append("|------|------|------|---------|------|------|------|")
                seen_t2: set[str] = set()
                for req in sorted(sub_r, key=lambda r: r.get("priority", "低")):
                    term = req.get("normalized_term", "")
                    if term in seen_t2:
                        continue
                    seen_t2.add(term)
                    kind = _structure_kind_label(str(req.get("kind", "feature")))
                    func = str(req.get("function", ""))[:30].replace("|", "／")
                    nearby = str(req.get("nearby_text", ""))[:50].replace("|", "／").replace("\n", " ") or "—"
                    combined_text = str(req.get("nearby_text", "")) + " " + str(req.get("function", ""))
                    depts = _extract_depts(combined_text)
                    desc_s = f"{func}：{nearby[:40]}" if nearby != "—" else func
                    status = str(req.get("code_status", "unmatched"))
                    icon = _STATUS_ICON.get(status, "🔍")
                    customer = str(req.get("source_customer", "")) or "—"
                    platform = _infer_platform(combined_text)
                    lines.append(f"| {kind} | {depts} | {sub_name} | {desc_s} | {icon} {status} | {customer} | {platform} |")
                lines.append("")
                gaps = [req for req in sub_r if req.get("code_status") in ("missing", "unmatched")]
                if gaps:
                    gap_funcs = sorted(set(str(r.get("function", ""))[:25] for r in gaps))[:8]
                    if gap_funcs:
                        lines.append(f"**差距**：{', '.join(gap_funcs)}")
                        lines.append("")
            else:
                cap_ids = sub_data.get("capabilities", [])
                if cap_ids:
                    cap = cap_by_id.get(str(cap_ids[0]))
                    if cap:
                        status = str(cap.get("reconciled_status", "missing"))
                        icon = _STATUS_ICON.get(status, "🔍")
                        lines.append(f"- {icon} **{cap.get('name', cap_ids[0])[:30]}** ({cap_ids[0]})")
                        terms = sub_data.get("terms", [])
                        if terms:
                            lines.append(f"  术语：{', '.join(str(t) for t in terms[:5])}")
                        lines.append("")

        if ungrouped:
            ungrouped_funcs = sorted(set(str(r.get("function", ""))[:25] for r in ungrouped))[:10]
            if ungrouped_funcs:
                lines.append(f"**其他**：{', '.join(ungrouped_funcs)}")
                lines.append("")
        lines.extend(_render_mod_tables(mod_tables))
        lines.append("---")
        lines.append("")
    return "\n".join(lines)


def _load_field_specs(project: str = "商管系统") -> dict[str, Any]:  # noqa: ANY_OK
    import os
    from ._paths import is_lnkre_product
    if not is_lnkre_product(project):
        # config/field-specs 是商管域专属实体库；其他产品按子功能名匹配会
        # 把商管字段表错误渲染进无关产品（如 lnkreport 的"组织管理"）。
        return {}
    base = _lanlnk_base() / "config" / "field-specs"
    specs: dict[str, Any] = {}  # noqa: ANY_OK
    # Source 1: resource-field-specs.yaml (flat entity keys)
    p1 = base / "resource-field-specs.yaml"
    if p1.is_file():
        data = yaml.safe_load(p1.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            specs.update(data)
    # Source 2: module-field-specs.yaml (nested module→entity, flatten)
    p2 = base / "module-field-specs.yaml"
    if p2.is_file():
        data = yaml.safe_load(p2.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for entities in data.values():
                if isinstance(entities, dict):
                    specs.update(entities)
    return specs


def _render_field_spec_module(
    resource_name: str,
    spec: dict[str, Any],  # noqa: ANY_OK
    cap_by_id: dict[str, dict[str, Any]],  # noqa: ANY_OK
) -> list[str]:
    """Render document-driven field specs: 实体→部门→单据→字段→约束→流程."""
    lines: list[str] = []
    role = str(spec.get("role", "—"))
    documents = spec.get("documents", {})

    lines.append(f"#### {resource_name}")
    lines.append(f"相关部门：{role}")
    lines.append("")

    if not documents:
        fields = spec.get("fields", [])
        if fields:
            lines.extend(_render_field_table(fields))
        return lines

    for doc_name, doc_data in documents.items():
        if not isinstance(doc_data, dict):
            continue
        scenario = str(doc_data.get("scenario", ""))
        fields = doc_data.get("fields", [])
        constraints = doc_data.get("constraints", [])
        workflow = str(doc_data.get("workflow", ""))

        lines.append(f"##### {doc_name}")
        lines.append("")
        if scenario:
            lines.append(f"**场景**：{scenario}")
            lines.append("")

        if fields:
            lines.extend(_render_field_table(fields))

        markdown_blocks = doc_data.get("markdown", [])
        if markdown_blocks:
            for block in markdown_blocks:
                if isinstance(block, str):
                    lines.append(block)
            lines.append("")

        if constraints:
            lines.append("**约束**：")
            lines.append("")
            for c in constraints:
                if isinstance(c, str):
                    lines.append(f"- {c}")
            lines.append("")

        delete_rule = str(doc_data.get("delete_rule", spec.get("delete_rule", "")))
        if delete_rule:
            lines.append(f"**删除规则**：{delete_rule}")
            lines.append("")

        doc_sources = doc_data.get("sources", [])
        if doc_sources:
            lines.append("**来源参考**：")
            for s in doc_sources:
                lines.append(f"- {s}")
            lines.append("")

        if workflow:
            lines.append(f"**流程**：{workflow}")
            lines.append("")

    return lines


def _render_field_table(fields: list[dict[str, Any]]) -> list[str]:  # noqa: ANY_OK
    lines = [
        "| 字段 | 类型 | 必填 | 可修改 | 用途 |",
        "|------|------|------|--------|------|",
    ]
    for f in fields:
        if not isinstance(f, dict):
            continue
        fname = str(f.get("name", ""))
        ftype = str(f.get("type", ""))
        req = "✅" if f.get("required") else "选填"
        edit = "✅" if f.get("editable") else "❌"
        fdesc = str(f.get("desc", ""))[:55]
        lines.append(f"| {fname} | {ftype} | {req} | {edit} | {fdesc} |")
    lines.append("")
    return lines


def _render_data_model_index(tables_by_module: dict[str, list[TableMeta]], unmatched: list[TableMeta]) -> str:
    if not tables_by_module and not unmatched:
        return ""
    total = sum(len(v) for v in tables_by_module.values()) + len(unmatched)
    lines = [
        "## 3A. 数据模型汇总",
        "",
        f"> 海鼎 CRE 4.1.0 数据字典共 {total} 张表，已融合到各业务模块（3.1-3.12）。本节为索引。",
        "",
        "| 模块 | 表数 |",
        "| --- | --- |",
    ]
    for mod, tables in sorted(tables_by_module.items(), key=lambda x: -len(x[1])):
        lines.append(f"| {mod} | {len(tables)} |")
    if unmatched:
        lines.append(f"| 其他（未归类） | {len(unmatched)} |")
    lines.extend(["", "---", ""])
    return "\n".join(lines)


def _render_engineering_notes(
    capabilities: list[dict[str, Any]],  # noqa: ANY_OK
    ontology: dict[str, Any],  # noqa: ANY_OK
) -> str:
    """List capabilities that map to no ontology business module.

    These are deploy/compat/test engineering specs or cross-domain IDs; they
    stay in the feature list but are not expanded in §3 modules. Keeps the
    inventory arithmetic (modules + engineering = total) explicit.
    """
    if not isinstance(ontology, dict) or not ontology.get("modules"):
        return ""
    mapped: set[str] = set()
    for module in ontology["modules"].values():
        if not isinstance(module, dict):
            continue
        for sub in module.get("sub_functions", {}).values():
            if isinstance(sub, dict):
                mapped.update(str(c) for c in sub.get("capabilities", []))
    unmapped = [str(c.get("id", "")) for c in capabilities if str(c.get("id", "")) not in mapped]
    if not unmapped:
        return ""
    return (
        f"其中 {len(unmapped)} 项未映射到 §3 业务模块（部署/兼容/测试等工程类能力），"
        f"仅在功能清单中列出：\n\n- {'、'.join(unmapped)}\n"
    )


def _lnkmember_baseline_sections(ontology: dict[str, Any], prd_root: Path) -> tuple[str, str]:
    product_root = prd_root.parent
    register = product_root / "reconciliation" / "owner-decisions-20261122.md"
    sources = [
        ("产品 PRD 权威入口", prd_root / "README.md"),
        ("产品本体", product_root / "ontology" / "ontology.yaml"),
        ("Owner 裁定与交付台账（含 §60–§65）", register),
        ("「我的券」切片 PRD v1.0", prd_root / "increments" / "PRD-member-coupon-query-增量-v1.0.md"),
        ("后台小批量定向发券切片 PRD v0.2", prd_root / "increments" / "PRD-targeted-coupon-batch-v0.2.md"),
        ("开放事项台账", product_root / "reconciliation" / "open-items-ledger-20261123.md"),
    ]
    context = [
        "## 产品级基线候选", "",
        "公司 `lanlnk`，产品 `lnkmember`，治理模式 `initial/full`。产品级 PRD authority 待 OPC 审阅确定。",
        "两个切片 PRD 分别保有其范围内的权威规则和验收。当前实现以绑定 SHA 的归档和显式能力映射为依据。",
        "`member-coupon-query` 的完整覆盖仅适用于该本体能力。切片回写中的 `aligned / partial` 记录产品级覆盖。",
        "直接代码与测试扫描关闭。`not_scanned / unknown` 表示本轮实现证据待核实。",
        "真实微信、真机、nginx、生产初始化与部署属于投用事项，受控环境的归档验证仅覆盖其报告所列场景。", "",
    ]
    context.extend(f"- [{label}]({path})" if path.is_file() else f"- {label}待提供" for label, path in sources)
    waves = ["## 6. 版本规划", "", "波次沿用 MD-006 与本体登记。域内优先级、实施时点及启动验收条件待 OPC 裁定。", ""]
    waves.extend(f"- **{wave}** › {scope}" for wave, scope in ontology.get("waves", {}).items())
    return "\n".join([*context, ""]), "\n".join([*waves, ""])


def render_prd(inputs: RenderInputs, code_root: str = "") -> str:
    project = inputs.reconcile.get("project", "商管系统")
    capabilities = inputs.reconcile.get("capabilities", [])
    requirements = inputs.reconcile.get("requirements", [])
    stats = _status_stats(capabilities)
    planning = _is_planning_mode(capabilities, inputs.doc_map)
    docs_input_empty = planning and _docs_input_empty(inputs.doc_map, inputs.docs_root)
    ontology = _load_ontology(str(project))
    all_tables = parse_data_dict_files(inputs.docs_root)
    tables_by_mod = group_by_module(all_tables)
    unmatched_tables = get_unmatched(all_tables)
    review_brief = render_review_brief(ReviewBriefInput(
        project=str(project),
        status_stats=stats,
        requirement_count=len(requirements),
        tables_by_module=tables_by_mod,
        unmatched_table_count=len(unmatched_tables),
        planning=planning,
        docs_input_empty=docs_input_empty,
    ))
    sources_desc, dirty_note = _baseline_notes(inputs.doc_map, code_root, inputs.reconcile.get("scan_coverage"))
    context, wave_plan = ("", "")
    if project == "lnkmember":
        context, wave_plan = _lnkmember_baseline_sections(ontology, Path(inputs.docs_root))
        review_brief = (
            "## 0. OPC 审阅指南\n\n"
            "1. 按功能清单核对归档覆盖，按差距分析复核各部分覆盖项的证据边界。\n"
            "2. 结合本体目标与开放事项台账，裁定既定波次内的范围、顺序和启动条件。\n"
            "3. 确认产品级基线的接受条件及后续证据更新方式。\n"
        )
        sources_desc = f"本体、切片 PRD、Owner 裁定及 SHA 门禁归档（{code_root}）"
    parts = [
        f"# {project} 产品 PRD\n",
        context,
        review_brief,
        _render_project_context(str(project), stats, code_root, sources_desc, dirty_note),
        _render_customer_summary(inputs.doc_map, planning, docs_input_empty) if project != "lnkmember" else "",
        _render_structure_summary(requirements),
        _render_blueprint_modules(requirements, capabilities, ontology, tables_by_mod, project=str(project)) if ontology else _render_requirement_list(requirements),
        _render_data_model_index(tables_by_mod, unmatched_tables),
        _render_approval_flow_evidence(requirements, inputs.docs_root),
        _render_module_summary(requirements, project=str(project), planning=planning) if project != "lnkmember" else "",
        "## 4. 功能清单",
        "",
        f"共 {len(capabilities)} 项能力，详见 [功能清单.md](功能清单.md)。",
        "",
        _render_engineering_notes(capabilities, ontology),
        ("## 5. 实现证据覆盖\n\n详见 [差距分析.md](差距分析.md)。\n" if project == "lnkmember"
         else _render_unmatched_requirements(capabilities, planning, docs_input_empty)),
        wave_plan or _render_version_plan(capabilities),
        _render_image_refs(capabilities),
        ("## 8. 待确认项\n\n能力证据见 [待确认项](../review/pending-items.md)。"
         "跨产品契约与开放事项沿用产品侧台账。\n" if project == "lnkmember" else _render_risks(capabilities)),
        "## 9. 附录",
        "",
        "- 差距分析详见 [差距分析.md](差距分析.md)",
        "- 证据表详见 [需求证据表.md](需求证据表.md)",
        "- 需求清单详见 [需求清单.md](需求清单.md)",
    ]
    return "\n".join(parts) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Render PRD markdown from capability-reconciliation.json")
    parser.add_argument("--reconcile", required=True)
    parser.add_argument("--doc-map", default="")
    parser.add_argument("--docs-root", default="")
    parser.add_argument("--output-dir", default="")
    parser.add_argument("--project", default="商管系统")
    parser.add_argument("--code-root", default="")
    args = parser.parse_args()

    if not args.output_dir or not args.docs_root or not args.code_root:
        from ._paths import default_output_paths, resolve_code_root

        defaults = default_output_paths(args.project)
        args.output_dir = args.output_dir or str(defaults[0])
        args.docs_root = args.docs_root or str(defaults[2])
        args.code_root = args.code_root or str(resolve_code_root(args.project))

    doc_map_path = args.doc_map if args.doc_map else None
    inputs = _load_inputs(args.reconcile, doc_map_path, args.docs_root)
    capabilities = inputs.reconcile.get("capabilities", [])
    requirements = inputs.reconcile.get("requirements", [])
    planning = _is_planning_mode(capabilities, inputs.doc_map)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    (output_dir / "产品PRD.md").write_text(render_prd(inputs, code_root=args.code_root), encoding="utf-8")
    (output_dir / "功能清单.md").write_text(
        _render_feature_list(capabilities, project=args.project, code_root=args.code_root),
        encoding="utf-8",
    )
    (output_dir / "竞品功能清单.md").write_text(render_competitor_feature_list(capabilities), encoding="utf-8")
    (output_dir / "差距分析.md").write_text(_render_gap_analysis(capabilities, planning, project=args.project), encoding="utf-8")
    (output_dir / "需求证据表.md").write_text(_render_evidence_table(capabilities, project=args.project), encoding="utf-8")
    (output_dir / "需求清单.md").write_text(_render_requirement_list_file(requirements, planning), encoding="utf-8")
    docs_input_empty = planning and _docs_input_empty(inputs.doc_map, inputs.docs_root)
    pending_pointer = (
        reconciliation_pointer_for_project(str(inputs.reconcile.get("project", args.project))) if planning else ""
    )
    (output_dir / "高优先级需求review清单.md").write_text(
        ("# OPC 基线评审\n\n需求优先级待 OPC 裁定。能力证据见 [待确认项](../review/pending-items.md)。\n"
         if args.project == "lnkmember" else _render_priority_review(requirements, planning, pending_pointer, docs_input_empty)),
        encoding="utf-8",
    )
    _write_handoff_outputs(inputs, output_dir, code_root=args.code_root)

    print(f"rendered 10 files to {output_dir}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
