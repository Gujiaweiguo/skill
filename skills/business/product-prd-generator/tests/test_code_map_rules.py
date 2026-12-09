"""Unit tests for product_prd_generator.code_map._load_code_map_rules.

Verifies fallback semantics: project-specific yaml takes precedence;
when yaml missing or skill_root is None, falls back to legacy hardcoded
商管 defaults. Tests run against REAL environment.
"""
from __future__ import annotations

from pathlib import Path

from product_prd_generator.code_map import _load_code_map_rules, _LEGACY_RULES


SKILL_ROOT = Path(__file__).resolve().parents[1]


def test_rules_商管_loads_matrix_enabled_true():
    """Phase B deliverable: code-map-rules-商管系统.yaml has matrix.enabled=true."""
    rules = _load_code_map_rules("商管系统", SKILL_ROOT)
    assert rules["project"] == "商管系统"
    assert rules["matrix"]["enabled"] is True
    assert rules["matrix"]["path"] == "artifacts/alignment/product-definition-matrix.md"
    assert rules["specs"]["path"] == "openspec/specs"


def test_rules_langchat_loads_matrix_enabled_false():
    """Phase B deliverable: code-map-rules-langchat.yaml has matrix.enabled=false."""
    rules = _load_code_map_rules("langchat", SKILL_ROOT)
    assert rules["project"] == "langchat"
    assert rules["matrix"]["enabled"] is False
    assert "fastapi_routes" in rules["future_scanners"]
    assert "skill_release" in rules["future_scanners"]


def test_rules_LnkChatBI_loads_matrix_enabled_false():
    """Phase B deliverable: code-map-rules-LnkChatBI.yaml has matrix.enabled=false + LnkChatBI-specific scanners."""
    rules = _load_code_map_rules("LnkChatBI", SKILL_ROOT)
    assert rules["project"] == "LnkChatBI"
    assert rules["matrix"]["enabled"] is False
    assert "datasource_sync" in rules["future_scanners"]
    assert "openclaw_integration" in rules["future_scanners"]


def test_rules_unknown_project_falls_back_to_legacy():
    """Unknown project does not raise; falls back to legacy hardcoded dict."""
    rules = _load_code_map_rules("不存在的项目_xyz_123", SKILL_ROOT)
    assert rules["project"] == "商管系统"
    assert rules["matrix"]["enabled"] is True
    assert rules["matrix"]["path"] == "artifacts/alignment/product-definition-matrix.md"


def test_rules_skill_root_none_falls_back_to_legacy():
    """When skill_root is None (legacy mode), returns legacy hardcoded dict."""
    rules = _load_code_map_rules("anything", None)
    assert rules == _LEGACY_RULES or rules["project"] == "商管系统"
    assert rules["matrix"]["enabled"] is True


def test_rules_returns_dict_with_required_keys():
    """All return paths must produce dict with the 5 required top-level keys."""
    for project in ["商管系统", "langchat", "LnkChatBI", "unknown"]:
        rules = _load_code_map_rules(project, SKILL_ROOT)
        for key in ["project", "description", "specs", "matrix", "future_scanners", "exclude_paths"]:
            assert key in rules, f"Project {project}: missing required key {key}"
        assert "path" in rules["specs"], f"Project {project}: specs.path missing"
        assert "enabled" in rules["matrix"], f"Project {project}: matrix.enabled missing"
        # roadmap 播种开关默认关闭（成熟产品走 spec 驱动）
        assert rules["ontology_roadmap_seeding"] is False, f"Project {project}: default flag must be False"


# ─── lnkmember（2026-12-09）：归档证据驱动口径规则 + 能力映射 fixture ─────


_LNKMEMBER_ENGINEERING_EXCLUDES = {
    "repository-foundation",
    "local-quality-gates",
    "change-archive-verification",
    "integration-test-environment",
    "e2e-test-layer",
}

# 期望映射到的能力集合（与 canonical ontology v1.2 的 capability ID 一一对应）
_LNKMEMBER_MAPPED_CAPABILITIES = {
    "member-profile-and-data",
    "member-registration-and-identity",
    "member-tags",
    "member-level-and-benefits",
    "points-ledger",
    "points-earning-channels",
    "admin-authn-and-account",
    "coupon-template",
    "targeted-coupon-push",
    "member-coupon-query",
}


def test_rules_lnkmember_archive_evidence_driven_opt_in():
    """lnkmember 启用归档证据驱动口径：specs 排除五个工程 scope（workflow 为跨域
    业务支撑保留为 spec 证据），direct 扫描与 matrix 全部禁用，能力映射文件指向
    references 内的 lnkmember 专用文件（相对 skill references 目录解析）。"""
    import re

    rules = _load_code_map_rules("lnkmember", SKILL_ROOT)
    assert rules["project"] == "lnkmember"
    assert rules["matrix"]["enabled"] is False
    assert rules["future_scanners"]["direct_runtime_sources"]["enabled"] is False
    assert rules["future_scanners"]["tests"]["enabled"] is False
    assert rules["direct_code"]["enabled"] is False
    assert rules["direct_tests"]["enabled"] is False
    assert rules["ontology_roadmap_seeding"] is False
    assert set(rules["specs"]["exclude"]) == _LNKMEMBER_ENGINEERING_EXCLUDES
    assert "workflow" not in rules["specs"]["exclude"]  # 跨域业务支撑，保留为 spec 证据
    config = rules["archive_evidence_driven"]
    assert config["enabled"] is True
    map_name = config["capability_map"]
    assert isinstance(map_name, str) and map_name == "archive-capability-map-lnkmember.yaml"
    # 相对 skill references 目录的文件真实存在；不得携带 $COMPANY_BASE 等基座变量
    assert not re.search(r"\$|COMPANY_BASE|LANLNK_BASE", map_name)
    assert (SKILL_ROOT / "references" / map_name).is_file()


def test_lnkmember_capability_map_fixture_shape():
    """references/archive-capability-map-lnkmember.yaml 的形状守卫：product_id、
    40 位 verification_sha、<日期>-<change_id> 目录名、coverage 只有
    member-coupon-query 记 full（MD-038，能力本体与切片一一对应）其余全 partial、
    映射能力集合与期望一致。"""
    import re

    import yaml

    map_path = SKILL_ROOT / "references" / "archive-capability-map-lnkmember.yaml"
    data = yaml.safe_load(map_path.read_text(encoding="utf-8"))
    assert data["product_id"] == "lnkmember"
    changes = data["changes"]
    assert isinstance(changes, list) and len(changes) >= 19
    mapped: set[str] = set()
    full_ids: set[str] = set()
    for entry in changes:
        change_id = entry["change_id"]
        archive_name = Path(entry["archive_dir"]).name
        match = re.fullmatch(r"\d{4}-\d{2}-\d{2}-(?P<cid>[A-Za-z0-9][A-Za-z0-9-]*)", archive_name)
        assert match is not None, f"{change_id}: archive_dir 目录名须为 <日期>-<change_id>"
        assert match.group("cid") == change_id
        sha = entry["gate_evidence"]["verification_sha"]
        assert re.fullmatch(r"[0-9a-f]{40}", sha), f"{change_id}: verification_sha 须为 40 位"
        assert entry["gate_evidence"].get("verified_by")
        for item in entry["capabilities"]:
            assert item["id"] in _LNKMEMBER_MAPPED_CAPABILITIES, f"{change_id}: 未知能力 {item['id']}"
            assert item["coverage"] in ("full", "partial")
            assert item.get("scope")
            mapped.add(item["id"])
            if item["coverage"] == "full":
                full_ids.add(item["id"])
    assert mapped == _LNKMEMBER_MAPPED_CAPABILITIES
    # 仅 member-coupon-query（MD-038）记 full；其余已验证切片一律 partial（保守口径）
    assert full_ids == {"member-coupon-query"}


def test_lnkmember_capability_map_gates_pass_on_real_repo():
    """真实 /opt/code/lnkmember 端到端门禁核验：映射的每个归档 change 都须通过
    evaluate_gate（归档目录齐全、tasks 全勾、verification_sha 出现在归档
    verification-report 且是 HEAD 祖先）。fail closed：任一不通过即测试失败。"""
    import unittest

    from product_prd_generator.archive_status import evaluate_gate, is_enabled

    code_root = Path("/opt/code/lnkmember")
    if not code_root.is_dir():
        raise unittest.SkipTest("真实 /opt/code/lnkmember 不在本机（CI 跳过）")
    assert is_enabled("lnkmember") is True
    import yaml

    map_path = SKILL_ROOT / "references" / "archive-capability-map-lnkmember.yaml"
    data = yaml.safe_load(map_path.read_text(encoding="utf-8"))
    failures = []
    for entry in data["changes"]:
        gate = evaluate_gate(entry, code_root)
        if not gate.ok:
            failures.append(f"{entry['change_id']}: {gate.reason}")
    assert not failures, "lnkmember 能力映射门禁核验未全部通过：\n" + "\n".join(failures)


# ─── lnkcard（2026-10-26 onboarding）：空基线扫描规则 ───────────────────


def test_rules_lnkcard_matrix_and_direct_scanners_disabled():
    """lnkcard 首轮基线：只扫 openspec/specs；matrix/直接代码/测试一律禁用。

    代码仓为空骨架（无业务代码），启用关键词扫描会把空集误读为
    「已验证的能力缺失」——故 direct_runtime_sources/tests 均 disabled。
    """
    rules = _load_code_map_rules("lnkcard", SKILL_ROOT)
    assert rules["project"] == "lnkcard"
    assert rules["specs"]["path"] == "openspec/specs"
    assert rules["matrix"]["enabled"] is False
    assert rules["future_scanners"]["direct_runtime_sources"]["enabled"] is False
    assert rules["future_scanners"]["tests"]["enabled"] is False


def test_scan_coverage_empty_specs_dir_reports_explicit_empty_baseline(tmp_path):
    """specs 目录存在但零 scope：扫描已执行（complete）但必须携带 empty-baseline
    limitation + artifact_count=0——空集不得被读成已验证的完整基线。"""
    from product_prd_generator.scan_coverage import build_scan_coverage

    code_root = tmp_path
    specs_root = code_root / "openspec" / "specs"
    specs_root.mkdir(parents=True)
    coverage = build_scan_coverage(code_root, specs_root, None, 0, 0)
    assert coverage.specs.artifact_count == 0
    assert coverage.specs.status.value == "complete"
    assert coverage.specs.limitations
    assert "empty baseline" in coverage.specs.limitations[0]
    # matrix disabled + direct scanners disabled → 全部 not-scanned，整体不报 complete
    assert coverage.matrix.status.value == "not-scanned"
    assert coverage.direct_code.status.value == "not-scanned"
    assert coverage.direct_tests.status.value == "not-scanned"
    assert coverage.status.value != "complete"


def test_extract_lnkcard_repo_renders_populated_spec_baseline():
    """真实 /opt/code/lnkcard 端到端：spec 期望集合从真实 openspec/specs/ 目录
    动态派生（2026-11-01 起改为派生式——spec 基线随归档持续推进，手动钉死
    已连续两次在提交时才发现漂移，见 e15af95 / 534d680），基线下限 >= 6
    （Change A/B/C/D 时代规模，防 specs 目录意外清空后空集平凡通过）。
    本测试钉死的守卫：commit_sha=真实 HEAD；matrix 不扫且零行——不得产出任何
    LnkCRE matrix/ontology 引用（此处的 LnkCRE 是刻意提及的跨域污染守卫：rules
    加载失败会静默回落商管 LnkCRE legacy 默认规则，matrix.enabled 默认 True 且
    指向 LnkCRE 专属 product-definition-matrix.md；下述 matrix_rows==() 与
    matrix not-scanned 断言即守住该回落不得发生）。
    2026-11-01（62fcd97）起 lnkcard 进入 spec 驱动阶段，期望随之更新：roadmap
    播种开关关闭（rules 文件 ontology_roadmap_seeding 注释：规划能力由
    canonical ontology/PRD 管理，不再自动注入为 missing）；direct_code /
    direct_tests 已显式启用并须真实扫完；两个 direct 扫描器 complete 且 specs
    根存在时整体覆盖度为 complete（build_scan_coverage 聚合规则，matrix 不参与）。
    旧断言“direct 未启用 → 整体不得报 complete”自 62fcd97 起失配，
    2026-11-27 对齐；规则与实现未改动。"""
    import unittest
    code_root = Path("/opt/code/lnkcard")
    if not code_root.is_dir():
        raise unittest.SkipTest("真实 /opt/code/lnkcard 不在本机（CI 跳过）")
    from product_prd_generator.code_map import extract, to_json

    code_map = extract(code_root, "lnkcard", skill_root=SKILL_ROOT)
    payload = to_json(code_map)
    # 期望集合从真实 specs 目录派生；下限守卫防意外清空后空集平凡通过
    expected_specs = {
        p.name for p in (code_root / "openspec" / "specs").iterdir() if p.is_dir()
    }
    assert len(expected_specs) >= 6
    spec_ids = {cap.id for cap in code_map.spec_capabilities}
    assert spec_ids == expected_specs
    assert code_map.matrix_rows == ()
    assert payload["commit_sha"] not in ("", "unknown", None)
    # spec 驱动阶段（62fcd97）：roadmap 播种开关关闭，本体目标能力不得再注入 missing
    assert payload["ontology_roadmap_seeding"] is False
    scanners = payload["scan_coverage"]["scanners"]
    assert scanners["matrix"]["status"] == "not-scanned"
    assert scanners["specs"]["artifact_count"] == len(expected_specs)
    assert scanners["specs"]["status"] == "complete"
    assert not scanners["specs"]["limitations"]
    # direct_code / direct_tests 已显式启用，须真实扫完；回落 not-scanned 即 rules 未生效
    assert scanners["direct_code"]["status"] == "complete"
    assert not scanners["direct_code"]["limitations"]
    assert scanners["direct_tests"]["status"] == "complete"
    assert not scanners["direct_tests"]["limitations"]
    # 两个 direct 扫描器 complete 且 specs 根存在 → 整体覆盖度据实为 complete
    assert payload["scan_coverage"]["status"] == "complete"
