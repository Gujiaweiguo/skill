"""Archive-evidence-driven capability status（按产品 opt-in）。

背景（lnkretail，Owner 裁定 D-020 第 14 项，2026-11-25 落地）：业务 change 归档后 specs
基线不再为空，空基线播种（全部本体能力记 ``present-unconfirmed``）不再触发，OpenSpec
scope ID 会直接成为能力条目。启用本口径的产品，能力清单重建为“产品本体能力清单”，
状态只由 **显式能力映射 + 归档目录 + SHA 绑定的门禁证据** 驱动：

- 被映射的归档 change 通过门禁核验 → 其覆盖的能力记 ``existing``；任一映射注明只覆盖
  部分场景（``coverage: partial``）的记 ``partial``。同一能力可由多个 change 覆盖，
  逐个保留证据；
- 门禁核验：归档目录齐全且 tasks 全部勾选；映射里的 40 位 ``verification_sha`` 是代码仓
  HEAD 的祖先，且归档的 verification-report 引用了它全文或不短于 7 位的缩写；
- 等价证据路径（Owner 2026-12-12）：归档目录缺 verification-report.md 时，若条目在
  ``gate_evidence.equivalent_report`` 里钉一份代码仓 HEAD 已提交、sha256 绑定的回执 JSON
  （回执须引用 verification_sha，且 archive_path / archive_commit 与映射一致），可作为
  等价证据放行；归档内已有 verification-report.md 时仍走原路径并忽略该声明；
- SHA 标记匹配（Owner 2026-12-13）：等价回执对 verification_sha 的引用除整串相等外，
  也接受它作为独立的完整 40 位十六进制标记出现在回执记录的 SHA 字符串值中（标记边界
  用 ``(?<![0-9a-zA-Z])<sha>(?![0-9a-zA-Z])``；缩写与夹在更长十六进制串里的片段不算）；
- 归档后任务豁免（Owner 2026-12-13）：tasks.md 有未勾选任务时，若条目在
  ``gate_evidence.unchecked_tasks_waiver`` 显式声明豁免（``approved_by`` 非空字符串）、
  未勾选任务全部是推送、回执类（Push / Receipt commit / 推送 / 回执提交 开头），且
  加入 tasks.md 的归档提交已是 ``refs/remotes/origin/main`` 的祖先（git 事实核验），视为
  tasks 条件满足并记录豁免数量；任一不成立即 fail closed，未声明时失败原因不变；
- 其余本体能力仍为 ``present-unconfirmed``（目标能力，业务实现未扫描）；
- scope ID（技术或业务）不直接进入能力清单；
- 不启用任何代码扫描。

启用方式（code-map rules，按产品）::

    archive_evidence_driven:
      enabled: true
      capability_map: $COMPANY_BASE/30-products/<pid>/ontology/archive-capability-map.yaml

未写该键的产品不进入本模块，行为与启用前一致。能力映射是产品数据，放在 docs 仓的
产品本体目录，由 docs 侧在回写裁定后维护；本模块只读取与核验，任一核验不通过即不晋升
（fail closed），原因写入运行日志。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .archive_evidence import _count_tasks
from .models import CapabilityStatus, Confidence, EvidenceKind, EvidenceRef, ReconciledCapability

CONFIG_KEY = "archive_evidence_driven"
SEED_STATUS = "present-unconfirmed"
_SKILL_ROOT = Path(__file__).resolve().parents[1]
_COVERAGES = ("full", "partial")
_SHA40 = re.compile(r"[0-9a-f]{40}")
_HEX_TOKEN = re.compile(r"(?<![0-9a-f])([0-9a-f]{7,40})(?![0-9a-f])")
_ARCHIVE_DIR = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2})-(?P<change_id>[A-Za-z0-9][A-Za-z0-9-]*)")
_REQUIRED_FILES = ("proposal.md", "tasks.md")
_BASE_TOKENS = ("${COMPANY_BASE}", "$COMPANY_BASE", "${LANLNK_BASE}", "$LANLNK_BASE")

_NOT_ARCHIVED_GAP = (
    "该能力为产品本体声明的目标能力，尚无归档 change 覆盖它的业务实现"
    "（code authority: present-unconfirmed；archive-evidence-driven）"
)
_PARTIAL_GAP = "归档门禁证据只覆盖该能力的部分场景"


@dataclass(frozen=True, slots=True)
class GateResult:
    ok: bool
    reason: str
    archive_date: str = ""
    verification_sha: str = ""
    evidence: str = "verification-report"
    tasks_waived: int = 0


@dataclass(frozen=True, slots=True)
class Cover:
    change_id: str
    archive_date: str
    verification_sha: str
    coverage: str
    scope: str
    evidence: str = "verification-report"
    tasks_waived: int = 0


@dataclass(frozen=True, slots=True)
class Promotion:
    """One capability as covered by one or more verified archived changes."""

    covers: tuple[Cover, ...]

    @property
    def coverage(self) -> str:
        return "full" if all(cover.coverage == "full" for cover in self.covers) else "partial"

    @property
    def scope(self) -> str:
        return "；".join(dict.fromkeys(cover.scope for cover in self.covers if cover.scope))


def _rules(project: str) -> Mapping[str, Any]:
    from .code_map import _load_code_map_rules  # lazy: keep the module import graph acyclic

    return _load_code_map_rules(project, _SKILL_ROOT)


def is_enabled(project: str) -> bool:
    """True only when the product's code-map rules opt in (``archive_evidence_driven.enabled: true``)."""
    config = _rules(project).get(CONFIG_KEY)
    return isinstance(config, Mapping) and config.get("enabled") is True


def resolve_capability_map_path(config: Mapping[str, Any]) -> Path | None:
    """Resolve a capability map from a company base or the skill references directory."""
    raw = config.get("capability_map")
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    base = os.environ.get("COMPANY_BASE") or os.environ.get("LANLNK_BASE")
    if any(token in text for token in _BASE_TOKENS):
        if not base:
            return None
        for token in _BASE_TOKENS:
            text = text.replace(token, base)
        return Path(text)
    path = Path(text)
    return path if path.is_absolute() else _SKILL_ROOT / "references" / path


def load_capability_map(config: Mapping[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
    """Load the product capability map; any problem returns ``(None, notes)`` so nothing is promoted."""
    path = resolve_capability_map_path(config)
    if path is None:
        return None, ["capability_map 未配置，或公司基座环境变量未设置：不晋升任何能力"]
    if not path.is_file():
        return None, [f"capability_map 不存在：{path}"]
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("changes"), list):
        return None, [f"capability_map 形状不符（需 product_id 与 changes 列表）：{path}"]
    return data, []


def _is_ancestor(sha: str, code_root: Path) -> bool:
    try:
        completed = subprocess.run(
            ["git", "-C", str(code_root), "merge-base", "--is-ancestor", sha, "HEAD"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


_EQUIV_SHA_KEYS = ("verification_sha", "verification", "feature_commit", "feature_commits", "supporting_commits")
_EQUIV_ID_KEYS = ("change_id", "change", "id")
_WAIVER_TASK = re.compile(r"^(?:push\b|receipt\s+commit|推送|回执提交)", re.IGNORECASE)
_SECTION_NUMBER = re.compile(r"^\s*\d+(\.\d+)*\s+")


def _sha_token_in_values(sha: str, shas: set[str]) -> bool:
    """True when sha appears as a standalone full 40-hex token inside any reference value."""
    token = re.compile(r"(?<![0-9a-zA-Z])" + re.escape(sha) + r"(?![0-9a-zA-Z])")
    return any(token.search(value) for value in shas)


def _equivalent_report_problem(
    eq: object,
    change_id: str,
    archive_rel: str,
    sha: str,
    code_root: Path,
) -> str | None:
    """Fail-closed checks for a pinned committed equivalent report; None means acceptable."""
    if not isinstance(eq, Mapping):
        return "gate_evidence.equivalent_report 须为映射（path / sha256）"
    path = str(eq.get("path") or "").strip()
    if not path or path.startswith("/") or "\\" in path or ".." in Path(path).parts:
        return f"equivalent_report.path 须为代码仓内的相对路径：{path}"
    declared = str(eq.get("sha256") or "").strip().lower()
    if len(declared) != 64 or any(c not in "0123456789abcdef" for c in declared):
        return "equivalent_report.sha256 须为 64 位十六进制"
    try:
        completed = subprocess.run(
            ["git", "-C", str(code_root), "--literal-pathspecs", "show", f"HEAD:{path}"],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return f"等价证据不是代码仓 HEAD 已提交的文件：{path}"
    if completed.returncode != 0:
        return f"等价证据不是代码仓 HEAD 已提交的文件：{path}"
    if hashlib.sha256(completed.stdout).hexdigest() != declared:
        return f"等价证据 sha256 与代码仓 HEAD 的文件不符：{path}"
    try:
        receipt = json.loads(completed.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return f"等价证据不是 JSON 对象：{path}"
    if not isinstance(receipt, dict):
        return f"等价证据不是 JSON 对象：{path}"
    eq_change = eq.get("change_id")
    target = change_id
    if isinstance(eq_change, str) and eq_change.strip():
        target = eq_change.strip()
    record: Mapping[str, Any] | None = None
    changes = receipt.get("changes")
    if isinstance(changes, list):
        for item in changes:
            if not isinstance(item, Mapping):
                continue
            for key in _EQUIV_ID_KEYS:
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    if value.strip() == target:
                        record = item
                    break
            if record is not None:
                break
    if record is None:
        return f"等价证据中没有该 change 的记录：{target}"
    shas: set[str] = set()
    for key in _EQUIV_SHA_KEYS:
        value = record.get(key)
        if isinstance(value, str):
            shas.add(value)
        elif isinstance(value, list):
            shas.update(item for item in value if isinstance(item, str))
    if sha not in shas and not _sha_token_in_values(sha, shas):
        return f"等价证据未引用 verification_sha：{path}"
    archive_path = record.get("archive_path")
    if isinstance(archive_path, str) and archive_path.strip():
        if archive_path.rstrip("/") != archive_rel.rstrip("/"):
            return f"等价证据的 archive_path 与 archive_dir 不一致：{archive_path}"
    archive_commit = record.get("archive_commit")
    if isinstance(archive_commit, str) and archive_commit.strip():
        if not _is_ancestor(archive_commit.strip(), code_root):
            return "等价证据的 archive_commit 不是代码仓 HEAD 的祖先"
    return None


def _git_text(code_root: Path, *args: str) -> tuple[str, bool]:
    """Run git in code_root; returns (stdout, ok). ok is False when git is unavailable or fails."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(code_root), *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "", False
    return completed.stdout, completed.returncode == 0


def _waive_unchecked_tasks(
    entry: Mapping[str, Any],
    archive_rel: str,
    tasks_path: Path,
    code_root: Path,
    completed: int,
    total: int,
) -> tuple[int, str]:
    """Declarative waiver for post-archive push/receipt tasks; (waived, reason). reason == "" means ok."""
    gate = entry.get("gate_evidence")
    waiver = gate.get("unchecked_tasks_waiver") if isinstance(gate, Mapping) else None
    if waiver is None:
        return 0, f"tasks 未全部完成（{completed}/{total}）"
    approved_by = waiver.get("approved_by") if isinstance(waiver, Mapping) else None
    if not isinstance(approved_by, str) or not approved_by.strip():
        return 0, "gate_evidence.unchecked_tasks_waiver.approved_by 不能为空"
    body = tasks_path.read_text(encoding="utf-8")
    unchecked_lines = [
        match.group(0)[match.group(0).find("[ ]") + 3 :].strip()
        for match in re.finditer(r"^-\s+\[ \][^\n]*", body, re.MULTILINE)
    ]
    for line_text in unchecked_lines:
        task = _SECTION_NUMBER.sub("", line_text, count=1).strip()
        if not _WAIVER_TASK.match(task):
            return 0, f"未勾选的任务不属于归档后的推送、回执类：{line_text}"
    archive_commit, log_ok = _git_text(
        code_root, "--literal-pathspecs", "log", "-1", "--format=%H", "--diff-filter=A", "--", f"{archive_rel}/tasks.md"
    )
    archive_commit = archive_commit.strip()
    if not log_ok or not _SHA40.fullmatch(archive_commit):
        return 0, f"无法确定归档提交：{archive_rel}/tasks.md"
    _, ancestor_ok = _git_text(
        code_root, "merge-base", "--is-ancestor", archive_commit, "refs/remotes/origin/main"
    )
    if not ancestor_ok:
        return 0, f"归档提交 {archive_commit[:8]} 不在 origin/main 中，或 git 不可用"
    return len(unchecked_lines), ""


def evaluate_gate(entry: Mapping[str, Any], code_root: Path) -> GateResult:
    """Verify one mapped archived change against its archive directory and gate evidence."""
    change_id = str(entry.get("change_id", "")).strip()
    archive_rel = str(entry.get("archive_dir", "")).strip()
    if not change_id or not archive_rel:
        return GateResult(False, "change_id 或 archive_dir 缺失")
    match = _ARCHIVE_DIR.fullmatch(Path(archive_rel).name)
    if match is None or match.group("change_id") != change_id:
        return GateResult(False, "archive_dir 目录名须为 <YYYY-MM-DD>-<change_id> 且与 change_id 一致")
    archive_dir = code_root / archive_rel
    if not archive_dir.is_dir():
        return GateResult(False, f"归档目录不存在：{archive_rel}")
    for file_name in _REQUIRED_FILES:
        if not (archive_dir / file_name).is_file():
            return GateResult(False, f"归档目录缺 {file_name}")
    gate = entry.get("gate_evidence")
    report_path = archive_dir / "verification-report.md"
    if not report_path.is_file() and not (isinstance(gate, Mapping) and "equivalent_report" in gate):
        return GateResult(False, "归档目录缺 verification-report.md")
    completed, total = _count_tasks(archive_dir / "tasks.md")
    if total == 0:
        return GateResult(False, f"tasks 未全部完成（{completed}/{total}）")
    tasks_waived = 0
    if completed != total:
        tasks_waived, problem = _waive_unchecked_tasks(
            entry, archive_rel, archive_dir / "tasks.md", code_root, completed, total
        )
        if problem:
            return GateResult(False, problem)
    sha = str(gate.get("verification_sha", "")).strip() if isinstance(gate, Mapping) else ""
    if not _SHA40.fullmatch(sha):
        return GateResult(False, "gate_evidence.verification_sha 须为 40 位提交 SHA")
    evidence = "verification-report"
    if report_path.is_file():
        report = report_path.read_text(encoding="utf-8")
        if not any(sha.startswith(token) for token in _HEX_TOKEN.findall(report)):
            return GateResult(False, "verification_sha 未出现在归档的 verification-report.md（全文或不短于 7 位的缩写）")
    else:
        problem = _equivalent_report_problem(
            gate.get("equivalent_report") if isinstance(gate, Mapping) else None,
            change_id,
            archive_rel,
            sha,
            code_root,
        )
        if problem is not None:
            return GateResult(False, problem)
        evidence = "equivalent-report"
    if not _is_ancestor(sha, code_root):
        return GateResult(False, "verification_sha 不是代码仓 HEAD 的祖先，或 git 不可用")
    return GateResult(True, "ok", match.group("date"), sha, evidence, tasks_waived)


def evaluate_promotions(
    capability_map: Mapping[str, Any],
    code_root: Path,
    known_ids: set[str] | frozenset[str],
) -> tuple[dict[str, Promotion], list[str]]:
    """Turn verified map entries into ``{capability_id: Promotion}``; everything else is a note."""
    covers: dict[str, list[Cover]] = {}
    notes: list[str] = []
    for entry in capability_map.get("changes", []):
        if not isinstance(entry, Mapping):
            notes.append("changes 条目不是映射，已忽略")
            continue
        change_id = str(entry.get("change_id", "")).strip()
        label = change_id or "<unnamed>"
        gate = evaluate_gate(entry, code_root)
        if not gate.ok:
            notes.append(f"{label}：门禁核验未通过（{gate.reason}），其能力不晋升")
            continue
        if gate.tasks_waived > 0:
            notes.append(
                f"{label}：未勾选的归档后任务 {gate.tasks_waived} 项按声明豁免（归档提交已在 origin/main）"
            )
        for item in entry.get("capabilities") or []:
            if not isinstance(item, Mapping):
                notes.append(f"{label}：capability 条目不是映射，已忽略")
                continue
            cap_id = str(item.get("id", "")).strip()
            coverage = str(item.get("coverage", "full")).strip().lower()
            if cap_id not in known_ids:
                notes.append(f"{label}：{cap_id or '<empty>'} 不在本体能力清单中，已忽略")
            elif coverage not in _COVERAGES:
                notes.append(f"{label}：{cap_id} 的 coverage 须为 full 或 partial，已忽略")
            elif any(cover.change_id == change_id for cover in covers.get(cap_id, [])):
                notes.append(f"{label}：{cap_id} 在同一 change 内重复列出，忽略后一条")
            else:
                covers.setdefault(cap_id, []).append(
                    Cover(
                        change_id=change_id,
                        archive_date=gate.archive_date,
                        verification_sha=gate.verification_sha,
                        coverage=coverage,
                        scope=str(item.get("scope", "")).strip(),
                        evidence=gate.evidence,
                        tasks_waived=gate.tasks_waived,
                    )
                )
    return {cap_id: Promotion(tuple(items)) for cap_id, items in covers.items()}, notes


def build_inventory(
    by_id: dict[str, ReconciledCapability],
    ontology_capabilities: tuple[tuple[str, str], ...],
    promotions: Mapping[str, Promotion],
    ontology_ref: str,
) -> dict[str, ReconciledCapability]:
    """Return the ontology capability inventory with archive-evidence-driven statuses."""
    inventory: dict[str, ReconciledCapability] = {}
    for cap_id, cap_name in ontology_capabilities:
        prior = by_id.get(cap_id)
        if prior is not None and prior.reconciled_status == CapabilityStatus.EXPLICITLY_NOT_DO.value:
            inventory[cap_id] = prior  # product override (explicitly-not-do) outranks archive evidence
            continue
        promotion = promotions.get(cap_id)
        if promotion is None:
            if prior is not None and prior.reconciled_status == SEED_STATUS:
                inventory[cap_id] = prior  # already seeded as a target capability by the empty-baseline path
                continue
            inventory[cap_id] = ReconciledCapability(
                id=cap_id,
                name=cap_name,
                code_status=CapabilityStatus.MISSING.value,
                doc_status=CapabilityStatus.EXISTING.value,
                reconciled_status=SEED_STATUS,
                confidence=Confidence.LOW.value,
                gaps=(_NOT_ARCHIVED_GAP,),
                evidence=(EvidenceRef(kind="doc", ref=ontology_ref),),
            )
            continue
        status = CapabilityStatus.EXISTING if promotion.coverage == "full" else CapabilityStatus.PARTIAL
        gaps: tuple[str, ...] = ()
        if promotion.coverage == "partial":
            gaps = (f"{_PARTIAL_GAP}：{promotion.scope}" if promotion.scope else _PARTIAL_GAP,)
        inventory[cap_id] = ReconciledCapability(
            id=cap_id,
            name=cap_name,
            code_status=status.value,
            doc_status=CapabilityStatus.EXISTING.value,
            reconciled_status=status.value,
            confidence=Confidence.MEDIUM.value,
            gaps=gaps,
            evidence=(EvidenceRef(kind="doc", ref=ontology_ref),)
            + tuple(
                EvidenceRef(
                    kind=EvidenceKind.OPENSPEC_ARCHIVE,
                    ref=f"{cover.change_id}@{cover.archive_date}",
                    note=(
                        f"archive-verified; gate sha {cover.verification_sha[:12]}; coverage={cover.coverage}"
                        + ("" if cover.evidence == "verification-report" else "; evidence=equivalent-report")
                        + (f"; tasks-waived={cover.tasks_waived}" if cover.tasks_waived > 0 else "")
                    ),
                )
                for cover in promotion.covers
            ),
        )
    return inventory


def apply_archive_driven_inventory(
    by_id: dict[str, ReconciledCapability],
    project: str,
    code_map: Mapping[str, object],
) -> list[str]:
    """Hook body: rebuild ``by_id`` in place. Returns notes (also printed to the run log)."""
    from .reconcile import _iter_ontology_capabilities, _resolve_project_ontology  # lazy: avoid import cycle

    notes: list[str] = []
    ontology_path = _resolve_project_ontology(project)
    if ontology_path is None:
        notes.append(f"{CONFIG_KEY}: 产品本体不可解析，未重建能力清单")
        return notes
    data = yaml.safe_load(ontology_path.read_text(encoding="utf-8"))
    ontology_capabilities = _iter_ontology_capabilities(data)
    config = _rules(project).get(CONFIG_KEY)
    capability_map, map_notes = load_capability_map(config if isinstance(config, Mapping) else {})
    notes.extend(map_notes)
    promotions: dict[str, Promotion] = {}
    if capability_map is not None:
        promotions, gate_notes = evaluate_promotions(
            capability_map,
            Path(str(code_map.get("source_path", ""))),
            {cap_id for cap_id, _ in ontology_capabilities},
        )
        notes.extend(gate_notes)
    inventory = build_inventory(by_id, ontology_capabilities, promotions, f"ontology:{ontology_path.name}")
    by_id.clear()
    by_id.update(inventory)
    print(
        f"  archive-evidence-driven inventory: {len(inventory)} ontology capabilities; "
        f"promoted {len(promotions)} (existing {sum(1 for p in promotions.values() if p.coverage == 'full')}, "
        f"partial {sum(1 for p in promotions.values() if p.coverage != 'full')}); "
        f"not-archived {len(inventory) - len(promotions)} present-unconfirmed"
    )
    for note in notes:
        print(f"  archive-evidence-driven note: {note}")
    return notes
