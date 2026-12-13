"""Tests for the opt-in archive-evidence-driven capability status.

Each test builds a synthetic code repo with one or two archived changes under tmp_path.
Run with `uv run pytest tests/test_archive_status.py -v`.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from product_prd_generator import archive_status, reconcile
from product_prd_generator.models import EvidenceKind, ReconciledCapability

ARCHIVE_REL = "openspec/changes/archive/2026-11-24-s1-demo"
SECOND_REL = "openspec/changes/archive/2026-11-25-s1-second"


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _archive_files(archive: Path, tasks: str, citation: str) -> None:
    archive.mkdir(parents=True)
    (archive / "proposal.md").write_text("# demo\n", encoding="utf-8")
    (archive / "tasks.md").write_text(tasks, encoding="utf-8")
    (archive / "verification-report.md").write_text(
        f"## Formal evidence\n\nEvidence bound to `{citation}`.\n", encoding="utf-8"
    )


def _repo(
    tmp_path: Path,
    *,
    tasks: str = "- [x] 1.1 done\n",
    cite: str | None = None,
    cite_len: int = 40,
    git: bool = True,
) -> tuple[Path, str]:
    root = tmp_path / "code"
    root.mkdir(parents=True)
    head = "0" * 40
    if git:
        _git(root, "init", "-q")
        (root / "README.md").write_text("demo\n")
        _git(root, "add", "README.md")
        _git(root, "commit", "-q", "-m", "init")
        head = _git(root, "rev-parse", "HEAD")
    _archive_files(root / ARCHIVE_REL, tasks, (cite or head)[:cite_len])
    if git:
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "archive")
    return root, head


def _second_archive(root: Path, sha: str) -> None:
    _archive_files(root / SECOND_REL, "- [x] 2.1 done\n", sha)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "second archive")


def _entry(sha: str, capabilities: list[dict[str, str]] | None = None, **overrides: object) -> dict[str, object]:
    entry: dict[str, object] = {
        "change_id": "s1-demo",
        "archive_dir": ARCHIVE_REL,
        "gate_evidence": {"verification_sha": sha},
        "capabilities": [{"id": "cap-a", "coverage": "full"}] if capabilities is None else capabilities,
    }
    entry.update(overrides)
    return entry


def _cap(cap_id: str, status: str = "existing") -> ReconciledCapability:
    return ReconciledCapability(
        id=cap_id, name=cap_id, code_status=status, doc_status="existing",
        reconciled_status=status, confidence="high",
    )


def _cover(coverage: str = "full", scope: str = "", change_id: str = "s1-demo") -> archive_status.Cover:
    return archive_status.Cover(change_id, "2026-11-24", "a" * 40, coverage, scope)


RECEIPT_REL = "reconciliation/s1-demo-receipt.json"


def _receipt_payload(
    head: str,
    archive_commit: str,
    *,
    verification_sha: str | None = None,
    archive_path: str = ARCHIVE_REL,
    change_id: str = "s1-demo",
) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "return_id": "x",
        "product_id": "lnkretail",
        "package_consumed": True,
        "changes": [{
            "change_id": change_id,
            "feature_commits": [head],
            "verification_sha": verification_sha if verification_sha is not None else head,
            "archive_commit": archive_commit,
            "archive_path": archive_path,
        }],
    }


def _eq_repo(
    tmp_path: Path,
    *,
    tasks: str = "- [x] 1.1 done\n",
    commit_receipt: bool = True,
    receipt: dict[str, object] | None = None,
    receipt_factory: object = None,
) -> tuple[Path, str, str, str]:
    """A repo whose archive lacks verification-report.md; the receipt JSON is the evidence.

    Returns (root, head, archive_commit, receipt_sha256). The sha256 is computed from the
    exact receipt bytes (identical to the committed blob that `git show HEAD:<path>` returns).
    """
    root = tmp_path / "code"
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    (root / "README.md").write_text("demo\n")
    _git(root, "add", "README.md")
    _git(root, "commit", "-q", "-m", "init")
    head = _git(root, "rev-parse", "HEAD")
    archive = root / ARCHIVE_REL
    archive.mkdir(parents=True)
    (archive / "proposal.md").write_text("# demo\n", encoding="utf-8")
    (archive / "tasks.md").write_text(tasks, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "archive")
    archive_commit = _git(root, "rev-parse", "HEAD")
    if receipt is not None:
        payload = receipt
    elif callable(receipt_factory):
        payload = receipt_factory(head, archive_commit)
    else:
        payload = _receipt_payload(head, archive_commit)
    receipt_path = root / RECEIPT_REL
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    if commit_receipt:
        _git(root, "add", RECEIPT_REL)
        _git(root, "commit", "-q", "-m", "receipt")
    return root, head, archive_commit, hashlib.sha256(receipt_path.read_bytes()).hexdigest()


def _eq_entry(
    sha: str,
    digest: str,
    *,
    path: str = RECEIPT_REL,
    **equivalent: object,
) -> dict[str, object]:
    eq: dict[str, object] = {"path": path, "sha256": digest}
    eq.update(equivalent)
    return _entry(sha, gate_evidence={"verification_sha": sha, "equivalent_report": eq})


# --- equivalent report gate -------------------------------------------------


def test_gate_passes_with_pinned_committed_equivalent_report(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(tmp_path)
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert result.ok, result.reason
    assert result.evidence == "equivalent-report"
    assert (result.archive_date, result.verification_sha) == ("2026-11-24", head)


def test_gate_without_equivalent_report_keeps_original_reason(tmp_path: Path) -> None:
    root, head, _, _digest = _eq_repo(tmp_path)
    result = archive_status.evaluate_gate(_entry(head), root)
    assert not result.ok
    assert result.reason == "归档目录缺 verification-report.md"


def test_gate_rejects_equivalent_report_sha256_mismatch(tmp_path: Path) -> None:
    root, head, _, _digest = _eq_repo(tmp_path)
    result = archive_status.evaluate_gate(_eq_entry(head, "b" * 64), root)
    assert not result.ok
    assert result.reason == f"等价证据 sha256 与代码仓 HEAD 的文件不符：{RECEIPT_REL}"


def test_gate_rejects_receipt_only_in_working_tree(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(tmp_path / "uncommitted", commit_receipt=False)
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert not result.ok
    assert result.reason == f"等价证据不是代码仓 HEAD 已提交的文件：{RECEIPT_REL}"


def test_gate_rejects_receipt_not_referencing_verification_sha(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(
        tmp_path, receipt_factory=lambda h, ac: _receipt_payload("0" * 40, ac, verification_sha="2" * 40)
    )
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert not result.ok
    assert result.reason == f"等价证据未引用 verification_sha：{RECEIPT_REL}"


def test_gate_rejects_inconsistent_archive_path(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(
        tmp_path, receipt_factory=lambda h, ac: _receipt_payload(h, ac, archive_path="openspec/changes/archive/2026-11-24-other")
    )
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert not result.ok
    assert result.reason == "等价证据的 archive_path 与 archive_dir 不一致：openspec/changes/archive/2026-11-24-other"


def test_gate_rejects_parent_traversal_path(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(tmp_path)
    result = archive_status.evaluate_gate(_eq_entry(head, digest, path=f"../{RECEIPT_REL}"), root)
    assert not result.ok
    assert result.reason == f"equivalent_report.path 须为代码仓内的相对路径：../{RECEIPT_REL}"


def test_gate_rejects_absolute_path(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(tmp_path)
    result = archive_status.evaluate_gate(_eq_entry(head, digest, path="/etc/passwd"), root)
    assert not result.ok
    assert result.reason == "equivalent_report.path 须为代码仓内的相对路径：/etc/passwd"


def test_gate_rejects_non_hex64_sha256(tmp_path: Path) -> None:
    root, head, _, _digest = _eq_repo(tmp_path)
    result = archive_status.evaluate_gate(_eq_entry(head, "zz" * 32), root)
    assert not result.ok
    assert result.reason == "equivalent_report.sha256 须为 64 位十六进制"


def test_gate_rejects_missing_change_record(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(
        tmp_path, receipt_factory=lambda h, ac: _receipt_payload(h, ac, change_id="other-change")
    )
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert not result.ok
    assert result.reason == "等价证据中没有该 change 的记录：s1-demo"


def test_gate_rejects_non_ancestor_archive_commit(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(
        tmp_path, receipt_factory=lambda h, ac: _receipt_payload(h, "e" * 40)
    )
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert not result.ok
    assert result.reason == "等价证据的 archive_commit 不是代码仓 HEAD 的祖先"


def test_gate_rejects_non_mapping_equivalent_report(tmp_path: Path) -> None:
    root, head, _, _digest = _eq_repo(tmp_path)
    result = archive_status.evaluate_gate(
        _entry(head, gate_evidence={"verification_sha": head, "equivalent_report": ["nope"]}), root
    )
    assert not result.ok
    assert result.reason == "gate_evidence.equivalent_report 须为映射（path / sha256）"


def test_equivalent_evidence_does_not_relax_tasks(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(tmp_path / "unchecked", tasks="- [x] 1.1\n- [ ] 1.2\n")
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert not result.ok
    assert "tasks" in result.reason


def test_verification_report_path_unchanged_and_note_kept(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    result = archive_status.evaluate_gate(_entry(head), root)
    assert result.ok, result.reason
    assert result.evidence == "verification-report"
    promotions, notes = archive_status.evaluate_promotions(
        {"changes": [_entry(head)]}, root, {"cap-a"}
    )
    assert notes == []
    built = archive_status.build_inventory({}, (("cap-a", "A"),), promotions, "ontology:o.yaml")
    note = built["cap-a"].evidence[1].note
    assert note == f"archive-verified; gate sha {head[:12]}; coverage=full"
    assert "evidence=" not in note


def test_equivalent_report_evidence_note_is_marked(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(tmp_path)
    promotions, notes = archive_status.evaluate_promotions(
        {"changes": [_eq_entry(head, digest)]}, root, {"cap-a"}
    )
    assert notes == []
    built = archive_status.build_inventory({}, (("cap-a", "A"),), promotions, "ontology:o.yaml")
    note = built["cap-a"].evidence[1].note
    assert "evidence=equivalent-report" in note
    assert promotions["cap-a"].covers[0].evidence == "equivalent-report"


# --- gate verification -----------------------------------------------------


def test_gate_passes_for_archived_change_with_cited_ancestor_sha(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    result = archive_status.evaluate_gate(_entry(head), root)
    assert result.ok, result.reason
    assert (result.archive_date, result.verification_sha) == ("2026-11-24", head)


@pytest.mark.parametrize("cite_len", [7, 8, 12])
def test_gate_accepts_an_abbreviation_cited_in_the_report(tmp_path: Path, cite_len: int) -> None:
    root, head = _repo(tmp_path, cite_len=cite_len)
    result = archive_status.evaluate_gate(_entry(head), root)
    assert result.ok, result.reason


def test_gate_fails_closed(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    assert "verification-report" in archive_status.evaluate_gate(_entry("c" * 40), root).reason
    assert "verification-report" in archive_status.evaluate_gate(_entry(head[:6] + "0" * 34), root).reason
    assert "40 位" in archive_status.evaluate_gate(_entry("abc123"), root).reason
    assert "目录名" in archive_status.evaluate_gate(_entry(head, change_id="other-id"), root).reason

    unchecked, unchecked_head = _repo(tmp_path / "unchecked", tasks="- [x] 1.1\n- [ ] 1.2\n")
    assert "tasks" in archive_status.evaluate_gate(_entry(unchecked_head), unchecked).reason

    not_ancestor, _ = _repo(tmp_path / "not-ancestor", cite="c" * 40)
    assert "祖先" in archive_status.evaluate_gate(_entry("c" * 40), not_ancestor).reason

    missing, missing_head = _repo(tmp_path / "missing")
    subprocess.run(["rm", "-rf", str(missing / ARCHIVE_REL)], check=True)
    assert "归档目录不存在" in archive_status.evaluate_gate(_entry(missing_head), missing).reason

    no_git, _ = _repo(tmp_path / "nogit", cite="a" * 40, git=False)
    assert "祖先" in archive_status.evaluate_gate(_entry("a" * 40), no_git).reason


# --- promotion evaluation --------------------------------------------------


def test_evaluate_promotions_keeps_only_verified_known_capabilities(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    capability_map = {
        "changes": [
            _entry(head, [
                {"id": "cap-a", "coverage": "full"},
                {"id": "cap-b", "coverage": "partial", "scope": "settlement-price scene only"},
                {"id": "not-in-ontology", "coverage": "full"},
                {"id": "cap-c", "coverage": "maybe"},
                "not-a-mapping",
            ]),
            _entry("c" * 40, [{"id": "cap-d", "coverage": "full"}]),  # gate fails: sha not cited
        ]
    }
    promotions, notes = archive_status.evaluate_promotions(capability_map, root, {"cap-a", "cap-b", "cap-c", "cap-d"})
    assert set(promotions) == {"cap-a", "cap-b"}
    assert (promotions["cap-a"].coverage, promotions["cap-a"].covers[0].verification_sha) == ("full", head)
    assert (promotions["cap-b"].coverage, promotions["cap-b"].scope) == ("partial", "settlement-price scene only")
    joined = "; ".join(notes)
    for needle in ("not-in-ontology", "cap-c 的 coverage", "不是映射", "s1-demo：门禁核验未通过"):
        assert needle in joined


def test_repeated_capability_within_one_change_is_reported_not_merged(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    capability_map = {"changes": [
        _entry(head, [{"id": "cap-a", "coverage": "full"}, {"id": "cap-a", "coverage": "partial"}]),
        _entry(head, [{"id": "cap-a", "coverage": "partial"}]),
    ]}
    promotions, notes = archive_status.evaluate_promotions(capability_map, root, {"cap-a"})
    assert [cover.coverage for cover in promotions["cap-a"].covers] == ["full"]
    assert sum("重复" in note for note in notes) == 2


def test_capability_covered_by_several_changes_keeps_every_piece_of_evidence(tmp_path: Path) -> None:
    root, head = _repo(tmp_path)
    _second_archive(root, head)
    capability_map = {"changes": [
        _entry(head, [{"id": "cap-a", "coverage": "full"}]),
        _entry(head, [{"id": "cap-a", "coverage": "partial", "scope": "in-transit only"}],
                change_id="s1-second", archive_dir=SECOND_REL),
    ]}
    promotions, notes = archive_status.evaluate_promotions(capability_map, root, {"cap-a"})
    assert notes == []
    promotion = promotions["cap-a"]
    assert [(cover.change_id, cover.coverage) for cover in promotion.covers] == [("s1-demo", "full"), ("s1-second", "partial")]
    assert (promotion.coverage, promotion.scope) == ("partial", "in-transit only")
    built = archive_status.build_inventory({}, (("cap-a", "A"),), promotions, "ontology:o.yaml")
    archive_refs = [e.ref for e in built["cap-a"].evidence if e.kind == EvidenceKind.OPENSPEC_ARCHIVE]
    assert archive_refs == ["s1-demo@2026-11-24", "s1-second@2026-11-25"]
    assert built["cap-a"].gaps == (f"{archive_status._PARTIAL_GAP}：in-transit only",)


# --- inventory rebuild -----------------------------------------------------


def test_build_inventory_promotes_seeds_and_keeps_override() -> None:
    promotions = {
        "cap-a": archive_status.Promotion((_cover("full"),)),
        "cap-b": archive_status.Promotion((_cover("partial", "scene x only"),)),
    }
    by_id = {"identity": _cap("identity"), "cap-c": _cap("cap-c", "explicitly-not-do")}
    inventory = archive_status.build_inventory(
        by_id, (("cap-a", "A"), ("cap-b", "B"), ("cap-c", "C"), ("cap-d", "D")), promotions, "ontology:ontology.yaml"
    )
    assert list(inventory) == ["cap-a", "cap-b", "cap-c", "cap-d"]
    assert "identity" not in inventory
    assert (inventory["cap-a"].reconciled_status, inventory["cap-a"].gaps) == ("existing", ())
    assert (inventory["cap-b"].reconciled_status, inventory["cap-b"].gaps) == (
        "partial", (f"{archive_status._PARTIAL_GAP}：scene x only",)
    )
    assert inventory["cap-a"].evidence[1].kind == EvidenceKind.OPENSPEC_ARCHIVE
    assert inventory["cap-a"].evidence[1].ref == "s1-demo@2026-11-24"
    assert inventory["cap-c"].reconciled_status == "explicitly-not-do"
    seeded = inventory["cap-d"]
    assert (seeded.reconciled_status, seeded.code_status, seeded.doc_status, seeded.confidence) == (
        archive_status.SEED_STATUS, "missing", "existing", "low"
    )
    assert seeded.gaps == (archive_status._NOT_ARCHIVED_GAP,)


def test_build_inventory_resets_spec_scan_status_when_not_promoted() -> None:
    inventory = archive_status.build_inventory({"cap-a": _cap("cap-a")}, (("cap-a", "A"),), {}, "ontology:o.yaml")
    assert inventory["cap-a"].reconciled_status == archive_status.SEED_STATUS
    assert inventory["cap-a"].gaps == (archive_status._NOT_ARCHIVED_GAP,)


def test_build_inventory_keeps_existing_target_capability_seed() -> None:
    seeded = ReconciledCapability(
        id="cap-a", name="A", code_status="missing", doc_status="existing",
        reconciled_status=archive_status.SEED_STATUS, confidence="low", gaps=("empty-baseline: 骨架仓",),
    )
    inventory = archive_status.build_inventory({"cap-a": seeded}, (("cap-a", "A"),), {}, "ontology:o.yaml")
    assert inventory["cap-a"] is seeded


# --- opt-in switch and map location ----------------------------------------


@pytest.mark.parametrize(
    "rules, expected",
    [({}, False), ({"archive_evidence_driven": {"enabled": False}}, False),
     ({"archive_evidence_driven": {"enabled": "true"}}, False),
     ({"archive_evidence_driven": {"enabled": True}}, True)],
)
def test_is_enabled_only_by_explicit_opt_in(monkeypatch: pytest.MonkeyPatch, rules: dict[str, object], expected: bool) -> None:
    monkeypatch.setattr(archive_status, "_rules", lambda project: rules)
    assert archive_status.is_enabled("any-product") is expected


def test_capability_map_path_expands_company_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COMPANY_BASE", raising=False)
    monkeypatch.delenv("LANLNK_BASE", raising=False)
    text = "$COMPANY_BASE/30-products/p/ontology/archive-capability-map.yaml"
    assert archive_status.resolve_capability_map_path({"capability_map": text}) is None
    monkeypatch.setenv("LANLNK_BASE", "/base")
    assert archive_status.resolve_capability_map_path({"capability_map": text}) == Path(
        "/base/30-products/p/ontology/archive-capability-map.yaml"
    )
    assert archive_status.resolve_capability_map_path({"capability_map": "/abs/map.yaml"}) == Path("/abs/map.yaml")
    assert archive_status.resolve_capability_map_path({}) is None
    expected = Path(archive_status.__file__).resolve().parents[1] / "references" / "archive-capability-map-lnkmember.yaml"
    assert archive_status.resolve_capability_map_path({"capability_map": expected.name}) == expected


def test_load_capability_map_fails_closed(tmp_path: Path) -> None:
    assert archive_status.load_capability_map({})[0] is None
    assert archive_status.load_capability_map({"capability_map": str(tmp_path / "absent.yaml")})[0] is None
    bad = tmp_path / "bad.yaml"
    bad.write_text("product_id: p\n", encoding="utf-8")
    assert archive_status.load_capability_map({"capability_map": str(bad)})[0] is None


# --- hook end to end -------------------------------------------------------


def test_apply_rebuilds_by_id_in_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ontology = tmp_path / "ontology.yaml"
    ontology.write_text(
        "modules:\n  - id: m1\n    sub_functions:\n      - id: s1\n        name: S1\n"
        "        capabilities:\n          - id: cap-a\n          - id: cap-b\n",
        encoding="utf-8",
    )
    root, head = _repo(tmp_path)
    capability_map = tmp_path / "archive-capability-map.yaml"
    capability_map.write_text(
        "product_id: p\nchanges:\n  - change_id: s1-demo\n"
        f"    archive_dir: {ARCHIVE_REL}\n    gate_evidence:\n      verification_sha: {head}\n"
        "    capabilities:\n      - { id: cap-a, coverage: full }\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(reconcile, "_resolve_project_ontology", lambda project: ontology)
    monkeypatch.setattr(
        archive_status, "_rules",
        lambda project: {"archive_evidence_driven": {"enabled": True, "capability_map": str(capability_map)}},
    )
    by_id = {"identity": _cap("identity")}
    notes = archive_status.apply_archive_driven_inventory(by_id, "p", {"source_path": str(root)})
    assert notes == []
    assert list(by_id) == ["cap-a", "cap-b"]
    assert by_id["cap-a"].reconciled_status == "existing"
    assert by_id["cap-b"].reconciled_status == archive_status.SEED_STATUS


# --- rule A: full-length SHA token inside reference fields ------------------


def _text_receipt(head: str, archive_commit: str, text: str) -> dict[str, object]:
    """A receipt whose only SHA-bearing field is verification_sha (as free text)."""
    return {
        "schema_version": "1.0",
        "return_id": "x",
        "product_id": "lnkretail",
        "package_consumed": True,
        "changes": [{
            "change_id": "s1-demo",
            "verification_sha": text,
            "archive_commit": archive_commit,
            "archive_path": ARCHIVE_REL,
        }],
    }


def test_gate_accepts_full_sha_token_inside_reference_text(tmp_path: Path) -> None:
    root, head, archive_commit, digest = _eq_repo(
        tmp_path,
        receipt_factory=lambda h, ac: _text_receipt(
            h, ac, f"回执绑定验证提交 {h} 与归档提交 {ac}，均为全量 SHA"
        ),
    )
    assert head != archive_commit
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert result.ok, result.reason
    assert result.evidence == "equivalent-report"


def test_gate_rejects_abbreviation_only_in_reference_text(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(
        tmp_path,
        receipt_factory=lambda h, ac: _text_receipt(h, ac, f"验证提交缩写 {h[:7]}，详见归档 {ac}"),
    )
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert not result.ok
    assert result.reason == f"等价证据未引用 verification_sha：{RECEIPT_REL}"


def test_gate_rejects_sha_embedded_in_longer_hex_digest(tmp_path: Path) -> None:
    root, head, _, digest = _eq_repo(
        tmp_path,
        receipt_factory=lambda h, ac: _text_receipt(h, ac, "a" * 12 + h + "b" * 12),
    )
    result = archive_status.evaluate_gate(_eq_entry(head, digest), root)
    assert not result.ok
    assert result.reason == f"等价证据未引用 verification_sha：{RECEIPT_REL}"


# --- rule B: declared waiver for post-archive push/receipt tasks ------------


def _origin_repo(tmp_path: Path, *, tasks: str) -> tuple[Path, str]:
    root, head = _repo(tmp_path, tasks=tasks)
    _git(root, "update-ref", "refs/remotes/origin/main", _git(root, "rev-parse", "HEAD"))
    return root, head


def _waiver_entry(sha: str, **waiver: object) -> dict[str, object]:
    gate: dict[str, object] = {
        "verification_sha": sha,
        "unchecked_tasks_waiver": waiver or {"approved_by": "owner-2026-12-13"},
    }
    return _entry(sha, gate_evidence=gate)


WAIVER_TASKS = "- [x] 1.1 done\n- [ ] 11.8 Push — awaits authorization.\n"


def test_waiver_passes_for_push_task_with_origin_ref(tmp_path: Path) -> None:
    root, head = _origin_repo(tmp_path, tasks=WAIVER_TASKS)
    result = archive_status.evaluate_gate(_waiver_entry(head), root)
    assert result.ok, result.reason
    assert result.tasks_waived == 1
    assert result.evidence == "verification-report"


def test_waiver_passes_for_receipt_commit_and_push_and_chinese_markers(tmp_path: Path) -> None:
    root, head = _origin_repo(
        tmp_path, tasks="- [ ] Receipt commit.\n- [ ] Push.\n- [ ] 推送与回执提交。\n"
    )
    result = archive_status.evaluate_gate(_waiver_entry(head), root)
    assert result.ok, result.reason
    assert result.tasks_waived == 3


def test_waiver_promotes_and_marks_tasks_waived(tmp_path: Path) -> None:
    root, head = _origin_repo(tmp_path, tasks=WAIVER_TASKS)
    promotions, notes = archive_status.evaluate_promotions(
        {"changes": [_waiver_entry(head)]}, root, {"cap-a"}
    )
    assert "cap-a" in promotions
    assert promotions["cap-a"].covers[0].tasks_waived == 1
    assert any("按声明豁免" in note for note in notes)
    assert not any("门禁核验未通过" in note for note in notes)
    built = archive_status.build_inventory({}, (("cap-a", "A"),), promotions, "ontology:o.yaml")
    note = built["cap-a"].evidence[1].note
    assert "tasks-waived=1" in note
    assert built["cap-a"].reconciled_status == "existing"


def test_waiver_not_declared_keeps_original_reason(tmp_path: Path) -> None:
    root, head = _origin_repo(tmp_path, tasks=WAIVER_TASKS)
    result = archive_status.evaluate_gate(_entry(head), root)
    assert not result.ok
    assert result.reason == "tasks 未全部完成（1/2）"


def test_waiver_rejects_non_push_task(tmp_path: Path) -> None:
    root, head = _origin_repo(tmp_path, tasks="- [x] 1.1 done\n- [ ] 2.3 Implement retry\n")
    result = archive_status.evaluate_gate(_waiver_entry(head), root)
    assert not result.ok
    assert result.reason == "未勾选的任务不属于归档后的推送、回执类：2.3 Implement retry"


def test_waiver_rejects_empty_approved_by(tmp_path: Path) -> None:
    root, head = _origin_repo(tmp_path, tasks=WAIVER_TASKS)
    result = archive_status.evaluate_gate(_waiver_entry(head, approved_by="  "), root)
    assert not result.ok
    assert result.reason == "gate_evidence.unchecked_tasks_waiver.approved_by 不能为空"


def test_waiver_rejects_missing_approved_by(tmp_path: Path) -> None:
    root, head = _origin_repo(tmp_path, tasks=WAIVER_TASKS)
    result = archive_status.evaluate_gate(
        _entry(head, gate_evidence={"verification_sha": head, "unchecked_tasks_waiver": {}}), root
    )
    assert not result.ok
    assert result.reason == "gate_evidence.unchecked_tasks_waiver.approved_by 不能为空"


def test_waiver_rejects_archive_commit_not_in_origin_main(tmp_path: Path) -> None:
    root, head = _repo(tmp_path, tasks=WAIVER_TASKS)  # no refs/remotes/origin/main
    result = archive_status.evaluate_gate(_waiver_entry(head), root)
    assert not result.ok
    archive_commit = _git(root, "log", "-1", "--format=%H", "--diff-filter=A", "--", f"{ARCHIVE_REL}/tasks.md")
    assert result.reason == f"归档提交 {archive_commit[:8]} 不在 origin/main 中，或 git 不可用"


def test_waiver_ignored_when_all_tasks_checked(tmp_path: Path) -> None:
    root, head = _origin_repo(tmp_path, tasks="- [x] 1.1 done\n")
    promotions, notes = archive_status.evaluate_promotions(
        {"changes": [_waiver_entry(head)]}, root, {"cap-a"}
    )
    assert notes == []
    assert promotions["cap-a"].covers[0].tasks_waived == 0
    built = archive_status.build_inventory({}, (("cap-a", "A"),), promotions, "ontology:o.yaml")
    note = built["cap-a"].evidence[1].note
    assert "tasks-waived" not in note
    assert note == f"archive-verified; gate sha {head[:12]}; coverage=full"
