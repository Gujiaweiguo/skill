"""controlled-verification 回执契约聚焦测试（change
add-controlled-isolated-verification-mode，tasks 3.1-3.3）。

范围（只覆盖本 change 的回执/兼容面，不触及 package authoring 契约与
executor 协议）：

- schema 形态：新增 top-level optional 字段 ``executor_protocol_version`` /
  ``controlled_verification``（全 optional）——controlled 回执通过、legacy
  回执不带字段也通过；
- 协议级跨字段条件（明确**不**由 JSON schema 实施，由
  ``controlled_verification_return_violations`` 承担）：必填字段集、
  executor 协议版本、consumption point 与 package_consumed 一致性、
  wildcard/受保护面效果拒绝、禁止伪造 implementation/archive/push 声明；
- normalization：controlled 字段仅投影（source 与 view 值相等、无 warning），
  legacy source/normalized 语义不变；
- 严格报告：新增 ``controlled_verification`` 段；legacy 回执该段 present=False
  且 violations 空；
- 端到端契约 fixtures：preflight-blocked/unconsumed、consumed success、
  consumed failure/partial effects、cleanup failure、missing/unknown
  executor protocol version、unsafe/wildcard effects、protected surfaces。
- fail-closed 补强（主会话审阅）：分支触发后台账不可省略（execution_mode 声明或
  executor_protocol_version 存在而缺台账 → 违约，不得降级为 legacy）；必填集含
  result / limits / protected_surfaces；resources 须 isolated 与 disposable 严格为
  true；preflight-blocked 须自洽（阻断阶段、result=blocked、零副作用）；changes
  只能为 []；报告 present 按分支触发条件；CLI 对协议违约返回 1、legacy 不变。
"""

from __future__ import annotations

import copy
import json
import os
from typing import Any, Final

import pytest

# 与 tests/test_paths.py 同款环境兜底：resolver 需要 COMPANY_BASE / LANLNK_BASE。
if not (os.environ.get("COMPANY_BASE") or os.environ.get("LANLNK_BASE")):
    os.environ["LANLNK_BASE"] = "/opt/code/docs/lanlnk"

import product_prd_generator.implementation_return_report as report_mod  # noqa: E402
from product_prd_generator.implementation_return_compat import (  # noqa: E402
    CONTROLLED_VERIFICATION_REQUIRED_FIELDS,
    CONTROLLED_VERIFICATION_RESULTS,
    SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS,
    controlled_verification_branch_engaged,
    controlled_verification_return_violations,
    normalize_implementation_return,
)
from product_prd_generator.implementation_return_report import (  # noqa: E402
    strict_validation_report,
)
from tests.test_product_governance_contracts import _validate  # noqa: E402  复用 Registry/$ref 解析

SCHEMA_NAME: Final = "implementation-return.schema.json"
PROTOCOL_VERSION: Final = next(iter(SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS))

# ---------------------------------------------------------------------------
# fixture 构造：一个「完备且自洽」的 controlled-verification 回执基线，
# 各场景在其上做最小变异（fail-closed 负例只改一个面）。
# ---------------------------------------------------------------------------


def _base_controlled_return(**overrides: Any) -> dict[str, Any]:
    ret: dict[str, Any] = {
        "schema_version": "1.0",
        "return_id": "RET-CV-BASE",
        "product_id": "lnkcre",
        "origin_flow": "implementation-package-execution",
        "review_status": "reviewed",
        "trace_ids": ["REC-CV-001"],
        "executor_protocol_version": PROTOCOL_VERSION,
        "package_consumed": True,
        "controlled_verification": {
            "result": "passed",
            "consumption_point": "first-side-effect",
            "resources": [
                {
                    "resource_id": "test-db/cre_cv_clone_20261212",
                    "kind": "disposable-test-database",
                    "identity": "postgres-shared;role=cre_cv_executor",
                    "isolated": True,
                    "disposable": True,
                }
            ],
            "commands": [
                {
                    "command": "uv run pytest tests/test_cv.py -q",
                    "exit_code": 0,
                    "resource_id": "test-db/cre_cv_clone_20261212",
                    "identity": "postgres-shared;role=cre_cv_executor",
                }
            ],
            "effects": [
                {
                    "resource_id": "test-db/cre_cv_clone_20261212",
                    "identity": "postgres-shared;role=cre_cv_executor",
                    "operation": "insert",
                    "target": "test-db/cre_cv_clone_20261212.public.cv_fixtures",
                }
            ],
            "observations": [
                {"resource_id": "test-db/cre_cv_clone_20261212", "phase": "before", "evidence_hash": "sha256:aaa"},
                {"resource_id": "test-db/cre_cv_clone_20261212", "phase": "after", "evidence_hash": "sha256:bbb"},
            ],
            "cleanup": {"status": "succeeded", "actions": [{"action": "drop database cre_cv_clone_20261212"}]},
            "limits": {"max_rows": 1000, "max_duration_seconds": 600, "max_processes": 2},
            "findings": ["CV-1: verification passed on isolated clone"],
            "evidence_hashes": [{"algorithm": "sha256", "value": "bbb"}],
            "protected_surfaces": [{"surface": "product-code", "comparison": "untouched"}],
            "deviations": [],
        },
        "proposed_updates": [],
    }
    ret.update(overrides)
    return ret


_LEGACY_RETURN: Final[dict[str, Any]] = {
    "schema_version": "1.0",
    "return_id": "RET-CV-LEGACY",
    "product_id": "lnkcrm",
    "origin_flow": "implementation-package-execution",
    "review_status": "pending",
    "trace_ids": ["REC-LEGACY-1"],
    "changes": [
        {"change_id": "legacy-change", "feature_commits": ["abc123"], "status": "done"}
    ],
    "proposed_updates": [],
}


# ---------------------------------------------------------------------------
# 3.1 schema 形态：optional top-level 字段，legacy 不带也通过
# ---------------------------------------------------------------------------


def test_controlled_return_passes_json_schema_shape() -> None:
    errors = _validate(SCHEMA_NAME, _base_controlled_return())
    assert errors == [], errors


def test_legacy_return_without_extension_fields_passes_json_schema() -> None:
    errors = _validate(SCHEMA_NAME, dict(_LEGACY_RETURN))
    assert errors == [], errors


def test_schema_does_not_conditionally_require_extension_fields() -> None:
    """schema 层全 optional（不带 controlled_verification 也通过）——条件必填
    由协议校验承担，这里锚定「schema 没做 conditional enforcement」这一事实，
    防止后人误以为 schema 收紧了。"""
    stripped = _base_controlled_return()
    stripped.pop("controlled_verification")
    stripped.pop("executor_protocol_version")
    assert _validate(SCHEMA_NAME, stripped) == []
    # 而协议层要求携带完整字段集
    assert controlled_verification_return_violations(stripped) == []


def test_schema_rejects_malformed_extension_shapes() -> None:
    malformed = _base_controlled_return()
    malformed["controlled_verification"] = {"consumption_point": "somewhere-else"}
    errors = _validate(SCHEMA_NAME, malformed)
    assert any("somewhere-else" in e for e in errors)  # enum 词表拒绝
    # executor_protocol_version 形态由 schema 管（非空字符串）
    bad_version = _base_controlled_return()
    bad_version["executor_protocol_version"] = ""
    assert any("non-empty" in e or "at least 1" in e for e in _validate(SCHEMA_NAME, bad_version))
    # result / cleanup.status 词表同理
    bad_result = _base_controlled_return()
    bad_result["controlled_verification"]["result"] = "applied"
    assert any("applied" in e for e in _validate(SCHEMA_NAME, bad_result))


# ---------------------------------------------------------------------------
# 3.2 normalization/projection + 严格报告新段
# ---------------------------------------------------------------------------


def test_normalization_projects_controlled_fields_verbatim() -> None:
    raw = _base_controlled_return()
    snapshot = json.dumps(raw, sort_keys=True, ensure_ascii=False)
    view, warnings = normalize_implementation_return(raw)
    assert json.dumps(raw, sort_keys=True, ensure_ascii=False) == snapshot  # 只读
    assert view["executor_protocol_version"] == PROTOCOL_VERSION
    assert view["controlled_verification"] == raw["controlled_verification"]
    # 仅投影：不为 controlled 分支产生任何 compat warning
    assert not [w for w in warnings if "controlled" in w or "executor_protocol" in w]


def test_normalization_legacy_semantics_unchanged() -> None:
    view, warnings = normalize_implementation_return(copy.deepcopy(_LEGACY_RETURN))
    assert "controlled_verification" not in view
    assert "executor_protocol_version" not in view
    assert view["changes"][0]["feature_commits"] == ["abc123"]
    assert "controlled_verification" not in " ".join(warnings)


def test_report_emits_controlled_verification_section() -> None:
    report = strict_validation_report(_base_controlled_return())
    section = report["controlled_verification"]
    assert section["present"] is True
    assert section["violations"] == []
    # 既有三段语义不被新段改变
    assert report["source"]["ok"] is True
    assert report["normalized"]["ok"] is True


def test_report_controlled_section_reports_violations_from_source() -> None:
    raw = _base_controlled_return()
    raw["executor_protocol_version"] = "unknown/9"
    report = strict_validation_report(raw)
    assert report["source"]["ok"] is True  # schema 层仍过（形态合法）
    assert any("不支持的协议版本" in v for v in report["controlled_verification"]["violations"])


def test_report_legacy_section_absent_and_clean() -> None:
    report = strict_validation_report(copy.deepcopy(_LEGACY_RETURN))
    assert report["controlled_verification"] == {"present": False, "violations": []}


# ---------------------------------------------------------------------------
# 3.3 端到端契约 fixtures（正/负例）
# ---------------------------------------------------------------------------


def test_fixture_preflight_blocked_unconsumed() -> None:
    """preflight 阻断：无 commands/effects 副作用、package_consumed=false。"""
    raw = _base_controlled_return(
        return_id="RET-CV-PREFLIGHT-BLOCKED", package_consumed=False,
    )
    cv = raw["controlled_verification"]
    cv["result"] = "blocked"
    cv["consumption_point"] = "preflight-blocked"
    cv["blocking_stage"] = "manifest-preflight:resource-not-disposable"
    cv["commands"] = []
    cv["effects"] = []
    cv["cleanup"] = {"status": "not-required", "actions": []}
    assert _validate(SCHEMA_NAME, raw) == []
    assert controlled_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["controlled_verification"]["violations"] == []
    assert report["source"]["ok"] is True


def test_fixture_consumed_success() -> None:
    raw = _base_controlled_return()
    assert controlled_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["source"]["ok"] is True
    assert report["controlled_verification"] == {"present": True, "violations": []}


def test_fixture_consumed_failure_partial_effects() -> None:
    """运行后失败：窗口已消耗（package_consumed 必须仍为 true）＋部分效果如实登记。"""
    raw = _base_controlled_return(return_id="RET-CV-FAIL-PARTIAL")
    cv = raw["controlled_verification"]
    cv["result"] = "partial"
    cv["commands"][0]["exit_code"] = 1
    cv["cleanup"] = {"status": "partial", "actions": [{"action": "drop database cre_cv_clone_20261212", "exit_code": 0}]}
    cv["findings"] = ["CV-1: runtime failed after partial effects; evidence preserved"]
    assert controlled_verification_return_violations(raw) == []
    # 负例：失败后把 package_consumed 篡改回 false → 违约（窗口不可回退）
    rolled = copy.deepcopy(raw)
    rolled["package_consumed"] = False
    assert any("package_consumed" in v and "first-side-effect" in v
               for v in controlled_verification_return_violations(rolled))


def test_fixture_cleanup_failure() -> None:
    raw = _base_controlled_return(return_id="RET-CV-CLEANUP-FAIL")
    cv = raw["controlled_verification"]
    cv["result"] = "failed"
    cv["cleanup"] = {
        "status": "failed",
        "actions": [{"action": "drop database cre_cv_clone_20261212", "exit_code": 1}],
        "readback": {"resource_id": "test-db/cre_cv_clone_20261212", "still_present": True},
    }
    cv["deviations"] = [{"kind": "cleanup-failure", "resource_id": "test-db/cre_cv_clone_20261212"}]
    assert _validate(SCHEMA_NAME, raw) == []
    assert controlled_verification_return_violations(raw) == []


def test_fixture_missing_executor_protocol_version() -> None:
    raw = _base_controlled_return()
    raw.pop("executor_protocol_version")
    violations = controlled_verification_return_violations(raw)
    assert any("executor_protocol_version" in v and "缺失" in v for v in violations)
    assert _validate(SCHEMA_NAME, raw) == []  # schema 不条件必填——由协议层承担


def test_fixture_unknown_executor_protocol_version() -> None:
    raw = _base_controlled_return()
    raw["executor_protocol_version"] = "controlled-verification/0"
    violations = controlled_verification_return_violations(raw)
    assert any("不支持的协议版本" in v and "controlled-verification/0" in v for v in violations)


def test_fixture_unsafe_wildcard_effects() -> None:
    raw = _base_controlled_return()
    cv = raw["controlled_verification"]
    for target in ("*", "all", ""):
        cv["effects"] = [dict(cv["effects"][0], target=target)]
        violations = controlled_verification_return_violations(raw)
        assert any("wildcard" in v or "target 缺失" in v for v in violations), target
    # 未在 resources 声明的资源同样拒绝
    cv["effects"] = [dict(cv["effects"][0], resource_id="prod-db/lnkcre_shared")]
    assert any("未在 resources 声明" in v for v in controlled_verification_return_violations(raw))


def test_fixture_protected_surfaces() -> None:
    raw = _base_controlled_return()
    cv = raw["controlled_verification"]
    # 命中内置受保护面（业务库 / openspec / docs）
    for target in ("prod-db/lnkcre_shared", "openspec/changes/foo", "docs-repo/lanlnk/INDEX.md"):
        cv["effects"] = [dict(cv["effects"][0], target=target)]
        assert any("受保护面" in v for v in controlled_verification_return_violations(raw)), target
    # 命中回执自声明的 protected_surfaces 清单
    cv["effects"] = [dict(cv["effects"][0], target="product-code/src/main.py")]
    assert any("受保护面" in v for v in controlled_verification_return_violations(raw))
    # 不可授权操作（commit/push/archive/spec-sync/apply）
    cv["effects"] = [dict(cv["effects"][0], operation="push")]
    assert any("不可授权操作" in v for v in controlled_verification_return_violations(raw))


def test_fixture_missing_required_fields_fail_closed() -> None:
    raw = _base_controlled_return()
    for field in CONTROLLED_VERIFICATION_REQUIRED_FIELDS:
        stripped = copy.deepcopy(raw)
        stripped["controlled_verification"].pop(field)
        violations = controlled_verification_return_violations(stripped)
        assert any(f"controlled_verification.{field}" in v and "缺失" in v for v in violations), field
    # 畸形形态：非 object
    raw["controlled_verification"] = ["not", "an", "object"]
    assert controlled_verification_return_violations(raw) == [
        "controlled_verification: 非 object 形态"
    ]
    # 畸形 manifest：cleanup 非 object / effects 非 list
    raw2 = _base_controlled_return()
    raw2["controlled_verification"]["cleanup"] = "dropped"
    raw2["controlled_verification"]["effects"] = {"a": 1}
    violations = controlled_verification_return_violations(raw2)
    assert any("cleanup: 非 object" in v for v in violations)
    assert any("effects: 非 list" in v for v in violations)


def test_fixture_no_fabricated_implementation_claims() -> None:
    """consumed 回执不得携带 feature commit / phase_record / archive / push 声明。"""
    raw = _base_controlled_return()
    raw["changes"] = [
        {"change_id": "cv-change", "feature_commits": ["deadbeef"], "phase_record": {"created": {"skipped": True, "reason": "controlled mode"}}}
    ]
    raw["pushed"] = True
    violations = controlled_verification_return_violations(raw)
    assert any("feature_commits" in v for v in violations)
    assert any("phase_record" in v for v in violations)
    assert any("pushed" in v for v in violations)
    # schema 层不拦截（声明 optional + additionalProperties）——协议层是唯一防线
    # （不伪称 schema 做了 enforcement）。
    # 完全干净的 controlled 回执：changes 空数组 + 无 pushed 声明
    clean = _base_controlled_return()
    clean["changes"] = []
    assert controlled_verification_return_violations(clean) == []


def test_legacy_returns_are_unchanged_by_extension() -> None:
    """legacy 三型回执：协议校验零新增要求 + schema 通过 + 归一化视图无新键。"""
    legacy_variants = [
        dict(_LEGACY_RETURN),
        {**_LEGACY_RETURN, "review_status": "absorbed",
         "open_spec_change_id": "legacy-change", "source_revision": "abc",
         "verification_refs": ["r.md"], "review_owner": "OPC"},
        {"return_id": "RET-CV-LEGACY-EMPTY", "product_id": "lnkreport",
         "schema_version": "1.0", "review_status": "pending"},
    ]
    for raw in legacy_variants:
        assert controlled_verification_return_violations(raw) == []
        assert _validate(SCHEMA_NAME, raw) == []
        view, _warnings = normalize_implementation_return(copy.deepcopy(raw))
        assert "controlled_verification" not in view
        assert "executor_protocol_version" not in view


def test_consumption_point_vocabulary_and_consistency() -> None:
    raw = _base_controlled_return()
    raw["controlled_verification"]["consumption_point"] = "after-everything"
    violations = controlled_verification_return_violations(raw)
    assert any("consumption_point" in v and "野值" in v for v in violations)
    # runtime-start 消费点
    raw2 = _base_controlled_return()
    raw2["controlled_verification"]["consumption_point"] = "runtime-start"
    assert controlled_verification_return_violations(raw2) == []
    # preflight-blocked + package_consumed 缺失
    raw3 = _base_controlled_return()
    raw3["controlled_verification"]["consumption_point"] = "preflight-blocked"
    raw3.pop("package_consumed")
    violations = controlled_verification_return_violations(raw3)
    assert any("package_consumed" in v and "缺失" in v for v in violations)


@pytest.mark.parametrize("point,consumed", [
    ("preflight-blocked", True),
    ("first-side-effect", False),
    ("runtime-start", False),
])
def test_consumption_point_package_consumed_mismatch_rejected(point: str, consumed: bool) -> None:
    raw = _base_controlled_return(package_consumed=consumed)
    raw["controlled_verification"]["consumption_point"] = point
    violations = controlled_verification_return_violations(raw)
    assert any("package_consumed" in v for v in violations)


# ---------------------------------------------------------------------------
# fail-closed 补强：以下每个构造在补强前都被放行（0 violations），现逐条钉死。
# ---------------------------------------------------------------------------

_CONTROLLED_MODE: Final = "controlled-verification"


def _signalled_without_ledger(**signal: Any) -> dict[str, Any]:
    """构造「回执声明受控核验（或携带协议版本）却省略台账」的形态。"""
    raw = _base_controlled_return(**signal)
    raw.pop("controlled_verification")
    return raw


def test_signalled_controlled_mode_without_ledger_fails_closed() -> None:
    """声明受控核验却省略台账 → 违约；不得被当作 legacy 回执通过。"""
    for signal in ({"execution_mode": _CONTROLLED_MODE}, {}):
        raw = _signalled_without_ledger(**signal)
        assert controlled_verification_branch_engaged(raw) is True
        violations = controlled_verification_return_violations(raw)
        assert len(violations) == 1 and "controlled_verification: 缺失" in violations[0], signal
        assert _validate(SCHEMA_NAME, raw) == []  # schema 层不拦截——协议层是唯一防线
        section = strict_validation_report(raw)["controlled_verification"]
        assert section["present"] is True and section["violations"] == violations
    # 显式 null：协议层给出确定性单条违约（schema 层同样拒绝 null 形态）
    raw = _base_controlled_return()
    raw["controlled_verification"] = None
    assert controlled_verification_return_violations(raw) == [
        "controlled_verification: null 形态（台账缺失，不得降级为 legacy 通过）"
    ]
    # 未触发分支的回执（无台账、无版本、无受控模式声明）仍是 legacy：零新增要求
    legacy_shape = _base_controlled_return()
    legacy_shape.pop("controlled_verification")
    legacy_shape.pop("executor_protocol_version")
    assert controlled_verification_branch_engaged(legacy_shape) is False
    assert controlled_verification_return_violations(legacy_shape) == []


def test_execution_mode_must_match_ledger() -> None:
    """带台账却声明其它执行模式 → 违约；声明受控核验则合规。"""
    raw = _base_controlled_return(execution_mode="autonomous-batch")
    assert any("execution_mode" in v and "不一致" in v
               for v in controlled_verification_return_violations(raw))
    assert controlled_verification_return_violations(
        _base_controlled_return(execution_mode=_CONTROLLED_MODE)
    ) == []


def test_result_limits_protected_surfaces_are_required() -> None:
    """spec 要求回执记录核验结果、保护资源对照与范围限度——缺任一即违约。"""
    assert set(CONTROLLED_VERIFICATION_REQUIRED_FIELDS) >= {
        "result", "limits", "protected_surfaces",
    }
    for field in ("result", "limits", "protected_surfaces"):
        raw = _base_controlled_return()
        raw["controlled_verification"].pop(field)
        assert any(f"controlled_verification.{field}" in v and "缺失" in v
                   for v in controlled_verification_return_violations(raw)), field
    # 形态：limits 须 object、protected_surfaces / deviations 须 list；result 须在词表内
    raw = _base_controlled_return()
    raw["controlled_verification"].update(
        limits=None, protected_surfaces="none", deviations={},
    )
    violations = controlled_verification_return_violations(raw)
    assert any("limits: 非 object" in v for v in violations)
    assert any("protected_surfaces: 非 list" in v for v in violations)
    assert any("deviations: 非 list" in v for v in violations)
    raw = _base_controlled_return()
    raw["controlled_verification"]["result"] = "applied"
    assert any("result: 野值" in v for v in controlled_verification_return_violations(raw))
    for value in CONTROLLED_VERIFICATION_RESULTS:
        raw = _base_controlled_return()
        raw["controlled_verification"]["result"] = value
        assert not any("result" in v for v in controlled_verification_return_violations(raw)), value


def _preflight_blocked_return() -> dict[str, Any]:
    raw = _base_controlled_return(package_consumed=False)
    raw["controlled_verification"].update(
        result="blocked",
        consumption_point="preflight-blocked",
        blocking_stage="manifest-preflight:resource-not-disposable",
        effects=[],
    )
    return raw


def test_preflight_blocked_must_be_self_consistent() -> None:
    """未消费回执不得自相矛盾：须有阻断阶段、结果 blocked、零副作用。"""
    valid = _base_controlled_return()["controlled_verification"]
    assert controlled_verification_return_violations(_preflight_blocked_return()) == []
    # 已产生副作用却声称未消费（给一次性窗口的重跑留后门）→ 违约
    raw = _preflight_blocked_return()
    raw["controlled_verification"]["effects"] = [copy.deepcopy(valid["effects"][0])]
    assert any("不得记录任何副作用" in v for v in controlled_verification_return_violations(raw))
    # 缺阻断阶段
    raw = _preflight_blocked_return()
    raw["controlled_verification"].pop("blocking_stage")
    assert any("blocking_stage" in v for v in controlled_verification_return_violations(raw))
    # 结果不是 blocked
    raw = _preflight_blocked_return()
    raw["controlled_verification"]["result"] = "passed"
    assert any("必须为 'blocked'" in v for v in controlled_verification_return_violations(raw))
    # commands 允许列出只读 preflight 命令（不要求为空）
    raw = _preflight_blocked_return()
    raw["controlled_verification"]["commands"] = [copy.deepcopy(valid["commands"][0])]
    assert controlled_verification_return_violations(raw) == []


def _violations_with_resource(**patch: Any) -> list[str]:
    raw = _base_controlled_return()
    raw["controlled_verification"]["resources"] = [
        dict(raw["controlled_verification"]["resources"][0], **patch)
    ]
    return controlled_verification_return_violations(raw)


def test_resources_must_prove_isolated_and_disposable() -> None:
    """isolated / disposable 缺失或非 true = 无法证明可弃置且隔离 → 违约。"""
    assert _violations_with_resource(isolated=True, disposable=True) == []
    for patch in ({"isolated": False}, {"disposable": False}, {"disposable": "true"}):
        assert any("不为 true" in v for v in _violations_with_resource(**patch)), patch
    raw = _base_controlled_return()
    raw["controlled_verification"]["resources"][0].pop("disposable")
    assert any("disposable" in v and "不为 true" in v
               for v in controlled_verification_return_violations(raw))
    # 资源标识命中受保护面 / 为空；条目非 object
    assert any("命中受保护面" in v for v in _violations_with_resource(resource_id="prod-db/cre_shared"))
    assert any("resource_id 缺失或为空" in v for v in _violations_with_resource(resource_id="  "))
    raw = _base_controlled_return()
    raw["controlled_verification"]["resources"] = ["test-db/x"]
    assert any("resources[0]: 非 object" in v for v in controlled_verification_return_violations(raw))


def test_effect_must_reference_a_declared_resource() -> None:
    """resources 为空时，任何 effect 都不可归因 → 违约（此前被放行）。"""
    raw = _base_controlled_return()
    raw["controlled_verification"]["resources"] = []
    assert any("未在 resources 声明" in v for v in controlled_verification_return_violations(raw))


def test_changes_must_be_empty_and_archive_commit_must_not_be_a_sha() -> None:
    """非空 changes 即使不含提交号也属实施声明；顶层归档提交号同属伪造。"""
    raw = _base_controlled_return()
    raw["changes"] = [
        {"change_id": "cv-change", "status": "done", "archive_path": "openspec/changes/archive/x"}
    ]
    assert any("changes: controlled-verification" in v
               for v in controlled_verification_return_violations(raw))
    raw = _base_controlled_return(
        archive_commit="83d03887917d3a928b972dfe674e516833649936",
    )
    assert any("archive_commit" in v for v in controlled_verification_return_violations(raw))
    # 哨兵不命中；changes 缺省或 [] 均合规
    assert controlled_verification_return_violations(
        _base_controlled_return(archive_commit="not-archived")
    ) == []
    assert controlled_verification_return_violations(_base_controlled_return(changes=[])) == []


def test_report_present_follows_branch_engagement() -> None:
    raw = _signalled_without_ledger(execution_mode=_CONTROLLED_MODE)
    section = strict_validation_report(raw)["controlled_verification"]
    assert section["present"] is True and any("缺失" in v for v in section["violations"])
    assert strict_validation_report(_base_controlled_return())["controlled_verification"] == {
        "present": True, "violations": [],
    }
    assert strict_validation_report(copy.deepcopy(_LEGACY_RETURN))["controlled_verification"] == {
        "present": False, "violations": [],
    }


def test_cli_exit_code_reflects_controlled_violations(
    tmp_path: pytest.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """协议违约 → 退出码 1（schema 形态通过也不例外）；legacy 行为不变。"""

    def run(raw: dict[str, Any]) -> int:
        path = tmp_path / "return.json"
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        capsys.readouterr()
        return report_mod.main([str(path)])

    assert run(_base_controlled_return(execution_mode=_CONTROLLED_MODE)) == 0
    raw = _signalled_without_ledger(execution_mode=_CONTROLLED_MODE)
    assert run(raw) == 1
    raw = _base_controlled_return()
    raw["controlled_verification"]["resources"][0]["isolated"] = False
    assert run(raw) == 1
    assert run(copy.deepcopy(_LEGACY_RETURN)) == 0
    bad_legacy = copy.deepcopy(_LEGACY_RETURN)
    bad_legacy["schema_version"] = "9.9"
    assert run(bad_legacy) == 1
