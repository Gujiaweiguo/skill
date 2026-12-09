from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from enum import Enum, unique
from pathlib import Path
from typing import Any

import yaml

from ._paths import (
    _lanlnk_base,
    canonical_product_id,
    codebase_features_path_for_project,
    ontology_path_for_project,
    overrides_path_for_project,
)
from . import archive_status
from .archive_evidence import apply_archive_evidence, load_archive_evidence
from .models import EvidenceKind, EvidenceRef, ReconcileResult, ReconciledCapability, RequirementRecord


@unique
class CapabilityStatus(str, Enum):
    EXISTING = "existing"
    PARTIAL = "partial"
    MISSING = "missing"
    EXPLICITLY_NOT_DO = "explicitly-not-do"


@unique
class Confidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


def _coerce_status(value: str) -> CapabilityStatus:
    try:
        return CapabilityStatus(value)
    except ValueError:
        return CapabilityStatus.MISSING


def _reconcile_pair(code_status: CapabilityStatus, doc_status: CapabilityStatus) -> tuple[CapabilityStatus, Confidence, tuple[str, ...]]:
    gaps: list[str] = []
    if code_status == CapabilityStatus.EXPLICITLY_NOT_DO:
        if doc_status != CapabilityStatus.EXPLICITLY_NOT_DO:
            gaps.append("doc describes a capability marked explicitly-not-do in code")
        return CapabilityStatus.EXPLICITLY_NOT_DO, Confidence.HIGH, tuple(gaps)
    if doc_status == CapabilityStatus.EXPLICITLY_NOT_DO:
        gaps.append("code implements a capability marked explicitly-not-do in doc")
        return CapabilityStatus.EXPLICITLY_NOT_DO, Confidence.LOW, tuple(gaps)
    if code_status == doc_status:
        confidence = Confidence.HIGH if code_status == CapabilityStatus.EXISTING else Confidence.MEDIUM
        return code_status, confidence, tuple(gaps)
    if code_status == CapabilityStatus.EXISTING and doc_status == CapabilityStatus.MISSING:
        gaps.append("doc gap: code has it but doc does not mention it")
        return CapabilityStatus.EXISTING, Confidence.MEDIUM, tuple(gaps)
    if code_status == CapabilityStatus.MISSING and doc_status == CapabilityStatus.EXISTING:
        gaps.append("phantom feature: doc claims it but code does not implement it")
        return CapabilityStatus.PARTIAL, Confidence.LOW, tuple(gaps)
    if code_status == CapabilityStatus.PARTIAL or doc_status == CapabilityStatus.PARTIAL:
        gaps.append("状态不对齐（代码/文档仅一侧 partial），按 partial 归一")
        return CapabilityStatus.PARTIAL, Confidence.MEDIUM, tuple(gaps)
    return code_status, Confidence.MEDIUM, tuple(gaps)


def reconcile(code_map: Mapping[str, object], doc_map: Mapping[str, object]) -> ReconcileResult:
    project = str(code_map.get("project", doc_map.get("project", "商管系统")))
    source_revision = str(code_map.get("commit_sha", ""))
    raw_scan_coverage = code_map.get("scan_coverage", {})
    scan_coverage = dict(raw_scan_coverage) if isinstance(raw_scan_coverage, Mapping) else {}
    by_id: dict[str, ReconciledCapability] = {}

    spec_capabilities = code_map.get("spec_capabilities", [])
    if isinstance(spec_capabilities, list):
        for cap in spec_capabilities:
            if not isinstance(cap, Mapping):
                continue
            cap_id = str(cap.get("id", ""))
            code_status = _coerce_status(str(cap.get("status", CapabilityStatus.MISSING.value)))
            evidence_items = cap.get("evidence", [])
            evidence: tuple[EvidenceRef, ...] = ()
            if isinstance(evidence_items, list):
                evidence = tuple(
                    EvidenceRef(kind=str(e.get("kind", "")), ref=str(e.get("ref", "")))
                    for e in evidence_items
                    if isinstance(e, Mapping)
                )
            reconciled, confidence, pair_gaps = _reconcile_pair(code_status, CapabilityStatus.MISSING)
            by_id[cap_id] = ReconciledCapability(
                id=cap_id,
                name=str(cap.get("name", cap_id)),
                code_status=code_status.value,
                doc_status=CapabilityStatus.MISSING.value,
                reconciled_status=reconciled.value,
                confidence=confidence.value,
                gaps=tuple(["spec has no doc evidence yet", *pair_gaps]),
                evidence=evidence,
            )

    matrix_rows = code_map.get("matrix_rows", [])
    if isinstance(matrix_rows, list):
        for row in matrix_rows:
            if not isinstance(row, Mapping):
                continue
            cap_id = str(row.get("id", ""))
            code_status = _coerce_status(str(row.get("mi_status", CapabilityStatus.MISSING.value)))
            if cap_id in by_id:
                existing = by_id[cap_id]
                reconciled, confidence, pair_gaps = _reconcile_pair(code_status, _coerce_status(existing.doc_status))
                by_id[cap_id] = ReconciledCapability(
                    id=cap_id,
                    name=existing.name,
                    code_status=code_status.value,
                    doc_status=existing.doc_status,
                    reconciled_status=reconciled.value,
                    confidence=confidence.value,
                    gaps=existing.gaps + pair_gaps,
                    evidence=existing.evidence,
                )
            else:
                reconciled, confidence, pair_gaps = _reconcile_pair(code_status, CapabilityStatus.MISSING)
                by_id[cap_id] = ReconciledCapability(
                    id=cap_id,
                    name=str(row.get("function_point", cap_id)),
                    code_status=code_status.value,
                    doc_status=CapabilityStatus.MISSING.value,
                    reconciled_status=reconciled.value,
                    confidence=confidence.value,
                    gaps=tuple(["matrix row without matching spec id", *pair_gaps]),
                    evidence=(),
                )

    doc_features = doc_map.get("features", [])
    if isinstance(doc_features, list):
        for feat in doc_features:
            if not isinstance(feat, Mapping):
                continue
            term = str(feat.get("normalized_term", ""))
            term_key = term.replace(" ", "-").lower()  # code_map ids are kebab-case; doc_map terms use spaces
            match_key = term_key if term_key in by_id else (term if term in by_id else None)
            if match_key is not None:
                existing = by_id[match_key]
                doc_status = CapabilityStatus.EXISTING
                reconciled, confidence, pair_gaps = _reconcile_pair(_coerce_status(existing.code_status), doc_status)
                evidence_items = feat.get("evidence", [])
                evidence = existing.evidence
                if isinstance(evidence_items, list):
                    evidence = evidence + tuple(
                        EvidenceRef(kind=str(e.get("kind", "")), ref=str(e.get("ref", "")))
                        for e in evidence_items
                        if isinstance(e, Mapping)
                    )
                stale_markers = ("spec has no doc evidence yet", "doc gap: code has it but doc does not mention it")
                # When a doc feature matches a spec capability, remove stale
                # "no doc evidence" gaps — they are no longer true. Without
                # this cleanup every matched capability carries a false gap.
                retained_gaps = tuple(g for g in existing.gaps if not any(m in g for m in stale_markers))
                by_id[match_key] = ReconciledCapability(
                    id=existing.id,
                    name=existing.name,
                    code_status=existing.code_status,
                    doc_status=doc_status.value,
                    reconciled_status=reconciled.value,
                    confidence=confidence.value,
                    gaps=retained_gaps + pair_gaps,
                    evidence=evidence,
                )

    _add_unmatched_customer_requirements(by_id, doc_features)

    _add_spec_referenced_capabilities(by_id, doc_map, _ontology_capability_ids(project))

    _add_ontology_declared_capabilities(
        by_id, project, scan_coverage, roadmap_seeding=bool(code_map.get("ontology_roadmap_seeding", False))
    )

    direct_evidence = code_map.get("direct_evidence", {})
    direct_matches = direct_evidence.get("matches", []) if isinstance(direct_evidence, Mapping) else []
    if isinstance(direct_matches, list):
        _add_direct_evidence_capabilities(by_id, direct_matches)

    spec_capability_ids = {
        str(cap.get("id", ""))
        for cap in spec_capabilities
        if isinstance(cap, Mapping)
    } if isinstance(spec_capabilities, list) else set()
    _apply_ontology_coverage(by_id, project, spec_capability_ids)

    _add_codebase_features(by_id, project)

    code_root_str = str(code_map.get("source_path", ""))
    if code_root_str:
        archive_evidence = load_archive_evidence(Path(code_root_str))
        if archive_evidence:
            # 与 code_map 的 specs.exclude 同步：技术骨架 scope 不进对账结果（2026-11-23 lnkretail）
            excluded_scopes = frozenset(str(item) for item in (code_map.get("excluded_spec_scopes") or []))
            apply_archive_evidence(by_id, archive_evidence, excluded_capabilities=excluded_scopes)

    direct_evidence = code_map.get("direct_evidence", {})
    direct_matches_list = direct_matches if isinstance(direct_matches, list) else []
    for match in direct_matches_list:
            if not isinstance(match, Mapping):
                continue
            cap_id = str(match.get("capability_id", ""))
            existing = by_id.get(cap_id)
            if existing is None:
                continue
            kind = str(match.get("kind", ""))
            ref = str(match.get("ref", ""))
            evidence_id = str(match.get("evidence_id", ""))
            term = str(match.get("term", ""))
            anchor_id = str(match.get("spec_capability_id", ""))
            role = str(match.get("role", "other"))
            note = (
                "static source match; runtime not verified"
                if kind == EvidenceKind.CODE.value
                else "test-file match; test execution not verified"
            )
            by_id[cap_id] = ReconciledCapability(
                id=existing.id,
                name=existing.name,
                code_status=existing.code_status,
                doc_status=existing.doc_status,
                reconciled_status=existing.reconciled_status,
                confidence=existing.confidence,
                gaps=existing.gaps,
                evidence=existing.evidence
                + (
                    EvidenceRef(
                        kind=kind,
                        ref=ref,
                        note=(
                            f"{note}; capability_id={cap_id}; spec_anchor={anchor_id}; "
                            f"term={term}; role={role}; evidence_id={evidence_id}"
                        ),
                    ),
                ),
            )

    _apply_capability_overrides(by_id, project)

    _spec_doc_status_sweep(by_id)
    for cap_id, capability in by_id.items():
        if capability.evidence_provenance in {"spec-only", "archive-only", "archive-and-spec-only"}:
            if any(e.note == "coverage-ledger" for e in capability.evidence):
                # coverage 台账升级项：spec 交付已由产品本体台账确认，不再追加
                # "spec evidence 未验证运行时" 的评审保留性 gap
                continue
            review_gap = "spec/archive evidence does not directly verify current runtime or tests"
            if review_gap not in capability.gaps:
                by_id[cap_id] = ReconciledCapability(
                    id=capability.id,
                    name=capability.name,
                    code_status=capability.code_status,
                    doc_status=capability.doc_status,
                    reconciled_status=capability.reconciled_status,
                    confidence=capability.confidence,
                    gaps=capability.gaps + (review_gap,),
                    evidence=capability.evidence,
                )

    if archive_status.is_enabled(project):
        # 归档证据驱动口径（按产品 opt-in，见 archive_status）：未启用的产品不进入此分支
        archive_status.apply_archive_driven_inventory(by_id, project, code_map)

    requirements = _build_requirement_records(doc_map, by_id)

    return ReconcileResult(
        project=project,
        capabilities=tuple(by_id.values()),
        requirements=requirements,
        source_path=code_root_str,
        source_revision=source_revision,
        scan_coverage=scan_coverage,
    )


def _add_unmatched_customer_requirements(
    by_id: dict[str, ReconciledCapability],
    doc_features: object,
) -> None:
    # Discovers customer requirements that have NO matching code capability,
    # creates them as `missing`. Capped at 80, sorted by depth (shallow =
    # core modules first) then by client count. Heavy noise filtering because
    # raw doc headings include IDs, metadata, and generic chapter names.
    if not isinstance(doc_features, list):
        return
    features_list: list[Mapping[str, object]] = [f for f in doc_features if isinstance(f, Mapping)]
    import re as _re

    noise = _re.compile(
        r"^("
        r"\d"
        r"|.*需求说明$"
        r"|.*业务流程图$"
        r"|.*[（(].*[)）]\s*$"
        r"|参考文档"
        r"|文档历史"
        r"|文档控制"
        r"|审核"
        r"|前言"
        r"|引言"
        r"|目录"
        r"|版本"
        r"|附录"
        r"|其他"
        r"|Unnamed"
        r"|NaN"
        r"|总结"
        r"|技术参数"
        r"|技术标准"
        r"|Notes"
        r"|谢谢"
        r"|[A-Z]{1,4}[\d\-\.]+"  # FW01, GC01, L02-01 等编号
        r"|#.*"  # markdown 残留
        r"|\|.*"  # 表格分隔符残留
        r"|EBITDA"
        r"|ATM"
        r"|OA"
        r"|SAP"
        r"|EAS"
        r"|DevOps"
        r"|API"
        r"|BI\b"
        r"|K2"
        r"|NaN"
        r"|.*公司"
        r"|.*科技"
        r"|.*集团"
        r"|文档编号"
        r"|密级"
        r"|修改原因"
        r"|根据.*"
        r"|.*确认表"
        r"|.*确认单"
        r"|.*汇报"
        r"|建立.*"
        r"|蓝图设计"
        r"|企业概况"
        r"|业务蓝图"
        r"|.*目标和价值"
        r"|.*业务流程$"
        r"|.*范围"
        r"|.*要求$"
        r"|.*管理$"
        r"|.*原则$"
        r"|.*规范$"
        r"|.*标准$"
        r"|.*说明$"
        r")"
    )
    sources_by_term: dict[str, dict[str, Any]] = {}  # type: ignore[unused-ignore]  # noqa: ANY_OK
    for feat in features_list:
        if str(feat.get("source_type", "")) != "customer-requirements":
            continue
        term = str(feat.get("normalized_term", ""))
        if not term or term in by_id or len(term) < 4 or noise.match(term):
            continue
        depth = int(str(feat.get("depth", 99)))
        if depth > 3:
            continue
        source_file = str(feat.get("source_file", ""))
        client = source_file.split("/")[2] if "/" in source_file else source_file
        entry = sources_by_term.setdefault(term, {"clients": [], "depth": depth})
        entry["clients"].append(client)
        if depth < entry["depth"]:
            entry["depth"] = depth

    sorted_terms = sorted(sources_by_term.items(), key=lambda kv: (kv[1]["depth"], -len(set(kv[1]["clients"]))))
    for term, data in sorted_terms[:80]:
        unique_clients = sorted(set(data["clients"]))
        evidence = tuple(
            EvidenceRef(kind="doc", ref=f"customer:{c}") for c in unique_clients
        )
        by_id[term] = ReconciledCapability(
            id=term,
            name=term,
            code_status=CapabilityStatus.MISSING.value,
            doc_status=CapabilityStatus.EXISTING.value,
            reconciled_status=CapabilityStatus.MISSING.value,
            confidence=Confidence.LOW.value,
            gaps=(f"客户提出但代码无对应能力 ({len(unique_clients)} 个客户: {', '.join(unique_clients[:3])})",),
            evidence=evidence,
        )


def _iter_ontology_capabilities(data: object) -> tuple[tuple[str, str], ...]:
    """Generic product-ontology capability extraction.

    Supports the product-level generic structure ``modules -> sub_functions ->
    capabilities`` (e.g. lnkcard / lnkcre business ontology), where ``modules``
    and ``sub_functions`` may be mappings (keyed by id) or lists of mappings,
    and ``capabilities`` entries may be plain id strings or mappings with an
    ``id``/``name``. Yields ``(capability_id, display_name)`` pairs; the
    display name prefers the sub_function's ``name``, falling back to the
    capability id.
    """
    if not isinstance(data, Mapping):
        return ()

    def _values(node: object) -> list[Any]:
        if isinstance(node, Mapping):
            return list(node.values())
        if isinstance(node, list):
            return list(node)
        return []

    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for module in _values(data.get("modules", {})):
        if not isinstance(module, Mapping):
            continue
        for sub_function in _values(module.get("sub_functions", {})):
            if not isinstance(sub_function, Mapping):
                continue
            sub_name = str(sub_function.get("name", "")).strip()
            capabilities = sub_function.get("capabilities", [])
            if not isinstance(capabilities, list):
                continue
            for capability in capabilities:
                if isinstance(capability, str):
                    cap_id, cap_name = capability, ""
                elif isinstance(capability, Mapping):
                    cap_id = str(capability.get("id", capability.get("capability_id", "")))
                    cap_name = str(capability.get("name", ""))
                else:
                    continue
                if not cap_id or cap_id in seen:
                    continue
                seen.add(cap_id)
                out.append((cap_id, cap_name or sub_name or cap_id))
    return tuple(out)


def _resolve_project_ontology(project: str) -> Path | None:
    """Resolve the product ontology for reconcile, including the generation zone.

    canonical authority 未建立时（如 lnkcard initial-baseline：ontology.yaml
    仍在生成区 out/prd/<cid>/output/，尚未晋升 30-products/<pid>/ontology/），
    ``ontology_path_for_project`` 会 raise unresolved。这里兜底读取**本产品**
    生成区 ontology——skill 自产自用，不是跨产品回落（不触碰商管默认件）。
    """
    path: Path | None = None
    try:
        path = ontology_path_for_project(project)
    except Exception:
        path = None
    if path is not None and path.is_file():
        return path
    try:
        base = _lanlnk_base()
        cid = canonical_product_id(project)
    except BaseException:
        return None
    legacy = base / "out" / "prd" / cid / "output" / "ontology.yaml"
    return legacy if legacy.is_file() else None


def _ontology_capability_ids(project: str) -> frozenset[str]:
    """Load declared ontology capability IDs used to validate doc references."""
    path = _resolve_project_ontology(project)
    if path is None:
        return frozenset()
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return frozenset(cap_id for cap_id, _ in _iter_ontology_capabilities(data))


_EMPTY_BASELINE_GAP = (
    "代码基线未建立（empty-baseline）：代码仓库为骨架仓（无提交/无业务代码/无测试），"
    "该能力为产品本体声明的目标能力，未经代码扫描确认（code authority: present-unconfirmed）"
)

_TECHNICAL_ONLY_BASELINE_GAP = (
    "业务代码基线未建立（technical-only baseline）：代码仓库为技术骨架"
    "（已有提交与技术的 scope，无业务代码与业务 spec），"
    "该能力为产品本体声明的目标能力，未经业务实现扫描确认（code authority: present-unconfirmed）"
)


def _is_technical_only_baseline(scan_coverage: object) -> bool:
    """True when the specs scanner counted zero artifacts only because every spec
    scope was excluded as technical-only (code-map rules ``specs.exclude``).

    2026-11-23 lnkretail：技术骨架已建立（有提交、有技术 scope），业务模块未实现。
    与零提交骨架仓同属 empty-baseline（按 present-unconfirmed 播种，不记 missing），
    但措辞必须如实——不得写成“无提交/无测试”。
    """
    if not isinstance(scan_coverage, Mapping) or not _is_empty_code_baseline(scan_coverage):
        return False
    specs = scan_coverage.get("scanners", {}).get("specs", {})
    if not isinstance(specs, Mapping):
        return False
    limitations = specs.get("limitations", [])
    if not isinstance(limitations, list):
        return False
    return any("technical-only" in str(item).lower() for item in limitations)


def _is_empty_code_baseline(scan_coverage: object) -> bool:
    """True when the code scan ran but found zero spec/code artifacts.

    Reads the scan-coverage JSON carried in code_map: the specs scanner
    completed with ``artifact_count == 0`` and an explicit ``empty baseline``
    limitation. Empty set must NOT be read as a verified complete baseline,
    nor as per-capability confirmed absence.

    2026-11-21 lnkretail: specs root missing entirely (status
    ``inaccessible``) with ``artifact_count == 0`` is the same empty
    code baseline — the scan ran and confirmed zero artifacts, so the
    ontology roadmap/present-unconfirmed seeding path must run (NOT
    per-capability missing).
    """
    if not isinstance(scan_coverage, Mapping):
        return False
    scanners = scan_coverage.get("scanners", {})
    if not isinstance(scanners, Mapping):
        return False
    specs = scanners.get("specs", {})
    if not isinstance(specs, Mapping):
        return False
    if int(specs.get("artifact_count", 0) or 0) != 0:
        return False
    if str(specs.get("status", "")).lower() == "inaccessible":
        return True
    limitations = specs.get("limitations", [])
    if not isinstance(limitations, list):
        return False
    return any("empty baseline" in str(item).lower() for item in limitations)


_ROADMAP_SEEDING_GAP = (
    "本体声明的 roadmap 目标能力，未在已扫描的 OpenSpec specs/归档中命中"
    "（代码基线已 populated）；为规划项，非已确认缺失的运行时能力"
)


def _add_ontology_declared_capabilities(
    by_id: dict[str, ReconciledCapability],
    project: str,
    scan_coverage: object,
    roadmap_seeding: bool = False,
) -> None:
    """Seed the capability inventory from the product ontology on an empty code baseline.

    2026-10-26 lnkcard incident fix: with an empty code repo (no commits, no
    specs) the inventory used to collapse to 0 capabilities ("能力项 0 /
    差距分析共 0 项"). On an empty baseline, every capability declared by the
    product ontology (modules -> sub_functions -> capabilities) enters the
    inventory as ``present-unconfirmed``: the ontology declares the target,
    code presence is unverified — NOT confirmed-missing, NOT complete.

    Guard: only runs when scan coverage explicitly reports an empty baseline,
    so products with real code baselines keep their spec/matrix-driven flow.

    Third branch (roadmap seeding): for early-stage products whose code
    baseline is already populated but which declare many more ontology target
    capabilities than the scanned specs (e.g. lnkcard: 4 specs vs 26 ontology
    targets), a per-product switch in code-map-rules yaml
    (``ontology_roadmap_seeding: true``) seeds the unmatched ontology
    capabilities as ``missing`` roadmap items — planning targets, NOT
    confirmed runtime gaps.
    """
    empty_baseline = _is_empty_code_baseline(scan_coverage)
    if not empty_baseline and not roadmap_seeding:
        return
    ontology_path = _resolve_project_ontology(project)
    if ontology_path is None:
        return
    data = yaml.safe_load(ontology_path.read_text(encoding="utf-8"))
    ref = f"ontology:{ontology_path.name}"
    technical_only = empty_baseline and _is_technical_only_baseline(scan_coverage)
    seed_gap = _TECHNICAL_ONLY_BASELINE_GAP if technical_only else _EMPTY_BASELINE_GAP
    added = 0
    for cap_id, cap_name in _iter_ontology_capabilities(data):
        if cap_id in by_id:
            continue
        if empty_baseline:
            by_id[cap_id] = ReconciledCapability(
                id=cap_id,
                name=cap_name,
                code_status=CapabilityStatus.MISSING.value,
                doc_status=CapabilityStatus.EXISTING.value,
                reconciled_status="present-unconfirmed",
                confidence=Confidence.LOW.value,
                gaps=(seed_gap,),
                evidence=(EvidenceRef(kind="doc", ref=ref),),
            )
        else:
            by_id[cap_id] = ReconciledCapability(
                id=cap_id,
                name=cap_name,
                code_status=CapabilityStatus.MISSING.value,
                doc_status=CapabilityStatus.EXISTING.value,
                reconciled_status=CapabilityStatus.MISSING.value,
                confidence=Confidence.LOW.value,
                gaps=(_ROADMAP_SEEDING_GAP,),
                evidence=(EvidenceRef(kind="doc", ref=ref),),
                roadmap_seeded=True,
            )
        added += 1
    if added and empty_baseline:
        kind = "technical-only" if technical_only else "empty"
        print(f"  ontology declared capabilities: +{added} present-unconfirmed ({kind} code baseline)")
    elif added:
        print(f"  ontology declared capabilities: +{added} missing (roadmap seeding, populated baseline)")


_DIRECT_STATIC_ONLY_GAP = (
    "static evidence only: direct source/test match confirms code presence, "
    "but no spec/archive coverage and runtime behavior unverified"
)


def _add_direct_evidence_capabilities(
    by_id: dict[str, ReconciledCapability],
    direct_matches: object,
) -> None:
    """Pre-seed capabilities hit only by direct evidence, conservatively.

    2026-11-01 lnkcard fix: direct scanner matches against ontology capability
    ids (e.g. immutable-value-ledger) used to be dropped when the capability
    was not already in ``by_id`` — with a populated baseline and no roadmap
    seeding, ontology capabilities never enter the inventory, so
    ``_apply_ontology_coverage`` printed a "not declared in ontology modules"
    warning and the static evidence was silently lost.

    Seeded state is deliberately conservative: a code/test match proves static
    presence only — it does NOT make the capability existing/verified.
    """
    if not isinstance(direct_matches, list):
        return
    added = 0
    for match in direct_matches:
        if not isinstance(match, Mapping):
            continue
        cap_id = str(match.get("capability_id", ""))
        if not cap_id or cap_id in by_id:
            continue
        by_id[cap_id] = ReconciledCapability(
            id=cap_id,
            name=cap_id,
            code_status=CapabilityStatus.PARTIAL.value,
            doc_status=CapabilityStatus.MISSING.value,
            reconciled_status=CapabilityStatus.PARTIAL.value,
            confidence=Confidence.LOW.value,
            gaps=(_DIRECT_STATIC_ONLY_GAP,),
            evidence=(),
        )
        added += 1
    if added:
        print(f"  direct evidence: +{added} capabilities seeded (static evidence only)")


def _is_ledger_only_evidence(cap: ReconciledCapability) -> bool:
    """True when every evidence ref originates from the ontology/coverage ledger itself.

    A capability whose evidence consists only of the ontology doc ref (roadmap
    seeding) and/or coverage-ledger spec refs (note == "coverage-ledger") has no
    independent direct evidence (code/runtime/non-ledger spec), so a later
    ledger entry may re-grade it (full/partial/note). Anything else — code
    evidence, runtime evidence, a plain spec ref — means the current state was
    confirmed by non-ledger sources and must be conservatively preserved.
    """
    for e in cap.evidence:
        if e.kind == "spec" and e.note == "coverage-ledger":
            continue
        if e.kind == "doc" and e.ref.startswith("ontology:"):
            continue
        return False
    return True


def _apply_ontology_coverage(
    by_id: dict[str, ReconciledCapability],
    project: str,
    spec_capability_ids: set[str],
) -> None:
    """Apply the structured coverage ledger from the product ontology.

    The ontology's optional top-level ``coverage`` key maps spec scopes to
    delivered ontology capabilities::

        coverage:
          <spec_scope>:
            change: <openspec change id>
            commit: <sha>
            capabilities:
              - id: <ontology capability id>
                coverage: full | partial
                note: <optional gap note>

    ID namespaces of spec scopes and ontology capabilities do not overlap;
    only this ledger knows the semantic mapping. When a scope was actually
    scanned (present in ``spec_capability_ids``), its declared capabilities
    are upgraded: full → existing/high/no gaps, partial → partial with the
    note as gap. Roadmap-seeded items stop being roadmap items once
    delivered. Scopes not in the scanned set are skipped entirely — an
    archived-but-not-scanned scope must not fabricate coverage.
    """
    ontology_path = _resolve_project_ontology(project)
    if ontology_path is None:
        return
    data = yaml.safe_load(ontology_path.read_text(encoding="utf-8"))
    if not isinstance(data, Mapping):
        return
    coverage = data.get("coverage", {})
    if not isinstance(coverage, Mapping):
        return
    for raw_scope, entry in coverage.items():
        scope = str(raw_scope)
        if scope not in spec_capability_ids:
            continue
        capabilities = entry.get("capabilities", []) if isinstance(entry, Mapping) else []
        if not isinstance(capabilities, list):
            continue
        upgraded = 0
        spec_ref = EvidenceRef(kind="spec", ref=f"spec:{scope}/spec.md", note="coverage-ledger")
        for item in capabilities:
            if not isinstance(item, Mapping):
                continue
            cap_id = str(item.get("id", ""))
            level = str(item.get("coverage", ""))
            note = str(item.get("note", "") or "")
            current = by_id.get(cap_id)
            if current is None:
                print(f"  coverage ledger warning: capability '{cap_id}' not declared in ontology modules (scope {scope}), skipped")
                continue
            # roadmap 播种项可直接升级；已升级过的项，若其现有证据全部来自
            # coverage 台账（ontology doc ref + coverage-ledger spec ref）且无
            # 任何直接证据（code/runtime/非台账 spec），允许后续 scope 的台账
            # 条目改级（full/partial/note）——2026-10-27 lnkcard incident：
            # 同一 capability 被 Change C（partial）与 Change D（更新 note）先后
            # 声明时，先命中条目不得阻止后续台账更新。非台账已确认能力保守不覆盖。
            if not current.roadmap_seeded and not _is_ledger_only_evidence(current):
                continue
            if level == "full":
                by_id[cap_id] = ReconciledCapability(
                    id=current.id,
                    name=current.name,
                    code_status=CapabilityStatus.EXISTING.value,
                    doc_status=current.doc_status,
                    reconciled_status=CapabilityStatus.EXISTING.value,
                    confidence=Confidence.HIGH.value,
                    gaps=(),
                    evidence=current.evidence + (spec_ref,),
                )
                upgraded += 1
            elif level == "partial":
                gap = note or "部分覆盖：scope 声明 partial"
                by_id[cap_id] = ReconciledCapability(
                    id=current.id,
                    name=current.name,
                    code_status=CapabilityStatus.PARTIAL.value,
                    doc_status=current.doc_status,
                    reconciled_status=CapabilityStatus.PARTIAL.value,
                    confidence=current.confidence,
                    gaps=(gap,),
                    evidence=current.evidence + (spec_ref,),
                )
                upgraded += 1
        if upgraded:
            print(f"  coverage ledger: {upgraded} capabilities upgraded via scope {scope}")


def _spec_doc_status_sweep(by_id: dict[str, ReconciledCapability]) -> None:
    """Promote doc_status to existing when spec evidence is present.

    doc_map scans the docs repo (lanlnk), not the code repo's openspec/specs/.
    A capability with ``kind=spec`` evidence has an authoritative spec file in
    the code repo — doc_status must not stay missing for it. Without this
    sweep, capabilities like ``skill-release-canonical`` (which has a 96-line
    spec.md in langchat repo) are falsely flagged as doc gaps.
    """
    stale_markers = ("spec has no doc evidence yet", "doc gap: code has it but doc does not mention it")
    for cap_id, cap in by_id.items():
        if cap.doc_status != CapabilityStatus.MISSING.value:
            continue
        if not any(e.kind == "spec" for e in cap.evidence):
            continue
        reconciled, confidence, pair_gaps = _reconcile_pair(
            _coerce_status(cap.code_status), CapabilityStatus.EXISTING
        )
        retained_gaps = tuple(g for g in cap.gaps if not any(m in g for m in stale_markers))
        by_id[cap_id] = ReconciledCapability(
            id=cap.id,
            name=cap.name,
            code_status=cap.code_status,
            doc_status=CapabilityStatus.EXISTING.value,
            reconciled_status=reconciled.value,
            confidence=confidence.value,
            gaps=retained_gaps + pair_gaps,
            evidence=cap.evidence,
        )


def _add_spec_referenced_capabilities(
    by_id: dict[str, ReconciledCapability],
    doc_map: Mapping[str, object],
    ontology_ids: frozenset[str] = frozenset(),
) -> None:
    """Create missing capabilities for ontology spec IDs referenced in requirements.

    When customer requirements normalize to ontology spec IDs (e.g.
    platform-foundation, inventory-management) but code_map has no corresponding
    spec, they never enter by_id and thus never match. This creates them as
    code_status=missing so they appear in the matrix and gap analysis.
    """
    import re as _re
    spec_id_pattern = _re.compile(r"^[a-z][a-z0-9-]*$|^L\d+$")

    raw_reqs = doc_map.get("requirements", [])
    if not isinstance(raw_reqs, list):
        raw_reqs = doc_map.get("features", [])
    if not isinstance(raw_reqs, list):
        return

    term_customers: dict[str, set[str]] = {}
    for req in raw_reqs:
        if not isinstance(req, Mapping):
            continue
        if str(req.get("source_type", "")) != "customer-requirements":
            continue
        term = str(req.get("normalized_term", ""))
        if not term or term in by_id or not spec_id_pattern.match(term):
            continue
        if ontology_ids and term not in ontology_ids:
            continue
        customer = str(req.get("source_customer", ""))
        if customer:
            term_customers.setdefault(term, set()).add(customer)

    for term, customers in term_customers.items():
        client_list = sorted(customers)
        evidence = tuple(
            EvidenceRef(kind="doc", ref=f"customer:{c}") for c in client_list
        )
        by_id[term] = ReconciledCapability(
            id=term,
            name=term,
            code_status=CapabilityStatus.MISSING.value,
            doc_status=CapabilityStatus.EXISTING.value,
            reconciled_status=CapabilityStatus.MISSING.value,
            confidence=Confidence.LOW.value,
            gaps=(f"匹配 ontology spec 但代码无实现 ({len(client_list)} 个客户: {', '.join(client_list[:3])})",),
            evidence=evidence,
        )


def _add_codebase_features(by_id: dict[str, ReconciledCapability], project: str) -> None:
    """Load actual codebase features and add as existing. Overwrites false missing."""
    features_path = codebase_features_path_for_project(project)
    if not features_path.is_file():
        return
    data = json.loads(features_path.read_text(encoding="utf-8"))
    added = 0
    for section in ("pc", "staff_mobile", "tenant_mobile"):
        for feat in data.get(section, []):
            cn = str(feat.get("cn", "")).strip()
            if not cn or len(cn) < 2:
                continue
            if cn in by_id:
                existing = by_id[cn]
                if existing.reconciled_status == CapabilityStatus.MISSING.value:
                    by_id[cn] = ReconciledCapability(
                        id=cn, name=cn,
                        code_status=CapabilityStatus.EXISTING.value,
                        doc_status=existing.doc_status,
                        reconciled_status=CapabilityStatus.EXISTING.value,
                        confidence=Confidence.HIGH.value,
                        gaps=(),
                        evidence=existing.evidence,
                    )
                    added += 1
                continue
            by_id[cn] = ReconciledCapability(
                id=cn,
                name=cn,
                code_status=CapabilityStatus.EXISTING.value,
                doc_status=CapabilityStatus.MISSING.value,
                reconciled_status=CapabilityStatus.EXISTING.value,
                confidence=Confidence.HIGH.value,
                gaps=(),
                evidence=(),
            )
            added += 1
    if added:
        print(f"  codebase features: +{added} existing (added or corrected from missing)")


def _override_evidence(spec: Mapping[str, object]) -> tuple[EvidenceRef, ...]:
    out: list[EvidenceRef] = []
    evidence = spec.get("evidence", [])
    if isinstance(evidence, list):
        for item in evidence:
            if isinstance(item, Mapping):
                ref = str(item.get("ref", ""))
                if ref:
                    out.append(EvidenceRef(kind=str(item.get("kind", "code")), ref=ref))
    return tuple(out)


def _apply_capability_overrides(
    by_id: dict[str, ReconciledCapability], project: str
) -> None:
    """Apply project-scoped manual overrides after archive evidence.

    File: $LANLNK_BASE/raw/prd-<project>/parsed/capability-overrides.yaml

    Schema::

        partial:                     # demote known capability to partial + gaps
          <cap-id>:
            gaps: ["..."]
            evidence: [{kind: code, ref: "path"}]
        existing:                    # add (or attach code evidence to) capability
          <cap-id>:
            name: "显示名"
            evidence: [{kind: code, ref: "path"}]

    Use cases: archive-declared deliberate stubs must not read as delivered
    capability; code-only capabilities without spec/archive IDs must enter
    the inventory with code evidence.
    """
    path = overrides_path_for_project(project)
    if not path.is_file():
        return
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, Mapping):
        return

    partial = data.get("partial", {})
    if isinstance(partial, Mapping):
        for raw_id, spec in partial.items():
            if not isinstance(spec, Mapping):
                continue
            cap_id = str(raw_id)
            current = by_id.get(cap_id)
            if current is None:
                continue
            extra_gaps = tuple(str(g) for g in spec.get("gaps", []) if g)  # type: ignore[union-attr]
            by_id[cap_id] = ReconciledCapability(
                id=current.id,
                name=current.name,
                code_status=CapabilityStatus.PARTIAL.value,
                doc_status=current.doc_status,
                reconciled_status=CapabilityStatus.PARTIAL.value,
                confidence=Confidence.MEDIUM.value,
                gaps=current.gaps + extra_gaps,
                evidence=current.evidence + _override_evidence(spec),
            )

    additions = data.get("existing", {})
    if isinstance(additions, Mapping):
        for raw_id, spec in additions.items():
            if not isinstance(spec, Mapping):
                continue
            cap_id = str(raw_id)
            extra_evidence = _override_evidence(spec)
            current = by_id.get(cap_id)
            if current is not None:
                seen = {(e.kind, e.ref) for e in current.evidence}
                merged = current.evidence + tuple(
                    e for e in extra_evidence if (e.kind, e.ref) not in seen
                )
                by_id[cap_id] = ReconciledCapability(
                    id=current.id,
                    name=current.name,
                    code_status=current.code_status,
                    doc_status=current.doc_status,
                    reconciled_status=current.reconciled_status,
                    confidence=current.confidence,
                    gaps=current.gaps,
                    evidence=merged,
                )
                continue
            by_id[cap_id] = ReconciledCapability(
                id=cap_id,
                name=str(spec.get("name", cap_id)),
                code_status=CapabilityStatus.EXISTING.value,
                doc_status=CapabilityStatus.MISSING.value,
                reconciled_status=CapabilityStatus.EXISTING.value,
                confidence=Confidence.HIGH.value,
                gaps=(),
                evidence=extra_evidence,
            )


def to_json(result: ReconcileResult) -> dict[str, object]:
    return {
        "project": result.project,
        "source_path": result.source_path,
        "source_revision": result.source_revision,
        "scan_coverage": result.scan_coverage,
        "capabilities": [
            {
                "id": cap.id,
                "name": cap.name,
                "code_status": cap.code_status,
                "doc_status": cap.doc_status,
                "reconciled_status": cap.reconciled_status,
                "confidence": cap.confidence,
                "evidence_provenance": cap.evidence_provenance,
                "roadmap_seeded": cap.roadmap_seeded,
                "gaps": list(cap.gaps),
                "evidence": [{"kind": e.kind, "ref": e.ref, **({"note": e.note} if result.project == "lnkmember" and e.note else {})} for e in cap.evidence],
                **({
                    "evidence_state": "not_scanned" if cap.reconciled_status == "present-unconfirmed" else "observed",
                    "implementation_status": "unknown" if cap.reconciled_status == "present-unconfirmed" else cap.reconciled_status,
                    **({"code_status": "unknown"} if cap.reconciled_status == "present-unconfirmed" else {}),
                } if result.project == "lnkmember" else {}),
            }
            for cap in result.capabilities
        ],
        "requirements": [
            {
                "source_file": r.source_file,
                "source_type": r.source_type,
                "source_customer": r.source_customer,
                "kind": r.kind,
                "clause_parent": r.clause_parent,
                "clause_path": r.clause_path,
                "scenario": r.scenario,
                "sub_scenario": r.sub_scenario,
                "function": r.function,
                "nearby_text": r.nearby_text,
                "normalized_term": r.normalized_term,
                "matched_capability": r.matched_capability,
                "code_status": r.code_status,
                "priority": r.priority,
            }
            for r in result.requirements
        ],
    }


def _load_json(path: str) -> Mapping[str, object]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, Mapping):
        return {}
    return data


_VALUE_KEYWORDS = ("效率", "降低", "提升", "减少", "提高", "自动", "优化", "避免", "防止", "加快", "简化")
_INTERFACE_KEYWORDS = ("接口", "对接", "集成", "OA", "单点登录", "webhook", "API对接")


def _calculate_priority(
    customer_count: int,
    code_status: str,
    nearby_text: str,
    function: str = "",
    source_type: str = "",
) -> str:
    """Rule 3B: auto-suggest priority based on customer count, code status, value keywords.
    'unmatched' (can't match term) scores lower than 'missing' (confirmed absent).
    Interface/integration requirements get a penalty (user feedback: lower priority).
    owner-decisions 输入是 owner 已确认的产品决策，直接按高优先候选计（2026-10-26
    lnkcard：首期范围/排除项必须可见）；present-unconfirmed 是目标能力，高于普通
    unmatched。"""
    score = min(customer_count, 3)
    if source_type == "owner-decisions":
        # owner 已确认决策（如 lnkcard 首期范围）默认进入高优先级评审视野
        score += 3
    if code_status == "missing":
        score += 2
    elif code_status in ("partial", "unmatched", "present-unconfirmed"):
        score += 1
    combined_text = function + " " + nearby_text
    if any(kw in nearby_text for kw in _VALUE_KEYWORDS):
        score += 1
    if any(kw in combined_text for kw in _INTERFACE_KEYWORDS):
        score = max(0, score - 1)
    if score >= 4:
        return "高"
    if score >= 2:
        return "中"
    return "低"


def _build_requirement_records(
    doc_map: Mapping[str, object],
    by_id: dict[str, ReconciledCapability],
) -> tuple[RequirementRecord, ...]:
    """Build RequirementRecords from doc_map requirements, matched against capabilities."""
    raw_reqs = doc_map.get("requirements", [])
    if not raw_reqs and isinstance(doc_map.get("features"), list):
        raw_reqs = doc_map["features"]
    if not isinstance(raw_reqs, list):
        return ()

    term_customers: dict[str, set[str]] = {}
    for feat in raw_reqs:
        if not isinstance(feat, Mapping):
            continue
        term = str(feat.get("normalized_term", ""))
        customer = str(feat.get("source_customer", ""))
        if term and customer:
            term_customers.setdefault(term, set()).add(customer)

    records: list[RequirementRecord] = []
    for feat in raw_reqs:
        if not isinstance(feat, Mapping):
            continue
        term = str(feat.get("normalized_term", ""))
        if not term:
            continue
        matched = by_id.get(term)
        matched_cap = matched.id if matched else ""
        code_status = matched.reconciled_status if matched else "unmatched"
        customers = term_customers.get(term, set())
        nearby = str(feat.get("nearby_text", ""))
        priority = _calculate_priority(
            len(customers), code_status, nearby, str(feat.get("function", "")),
            source_type=str(feat.get("source_type", "")),
        )
        records.append(RequirementRecord(
            source_file=str(feat.get("source_file", "")),
            source_type=str(feat.get("source_type", "")),
            source_customer=str(feat.get("source_customer", "")),
            kind=str(feat.get("kind", "feature")),
            clause_parent=str(feat.get("clause_parent", "")),
            clause_path=str(feat.get("clause_path", "")),
            scenario=str(feat.get("scenario", "未分类")),
            sub_scenario=str(feat.get("sub_scenario", "")),
            function=str(feat.get("function", feat.get("heading", ""))),
            nearby_text=nearby,
            normalized_term=term,
            matched_capability=matched_cap,
            code_status=code_status,
            priority=priority,
        ))
    return tuple(records)


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile code-map and doc-map into unified capability view.")
    parser.add_argument("--code-map", required=True)
    parser.add_argument("--doc-map", required=True)
    parser.add_argument("--output", default="-")
    args = parser.parse_args()

    result = reconcile(_load_json(args.code_map), _load_json(args.doc_map))
    payload = json.dumps(to_json(result), ensure_ascii=False, indent=2)
    if args.output == "-":
        print(payload)
    else:
        Path(args.output).write_text(payload, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
