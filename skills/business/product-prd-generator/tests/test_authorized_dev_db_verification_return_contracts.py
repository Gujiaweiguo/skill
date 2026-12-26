"""authorized-dev-db-verification 回执契约聚焦测试（change
add-authorized-dev-db-verification-mode）。

范围（只覆盖本 change 的回执/兼容面，不触及 package 契约与目标仓 executor 协议）：

- schema 形态：新增 top-level optional 字段 ``authorized_dev_db_verification``
  （全 optional）——authorized-dev-db 回执通过、legacy/controlled 回执不带字段
  也通过；
- 协议级跨字段条件（明确**不**由 JSON schema 实施，由
  ``authorized_dev_db_verification_return_violations`` 承担）：模式/版本/台账
  一致性、签发授权必填（无通用可复用模式）、target_db 精确等于
  postgres-shared/lnkcre_dev/dev、migration 逐字等于 000352/up、效果精确枚举且
  落在授权库内、消费点与 package_consumed 一致性、破坏性/越权 token 拒绝、
  禁止伪造 implementation/archive/push 声明；
- 分支隔离：authorized-dev-db 信号不触发 controlled 分支；controlled/legacy
  回执不触发本分支、零新增要求；
- normalization：新字段仅投影（source 与 view 值相等、无 warning）；
- 严格报告：新增 ``authorized_dev_db_verification`` 段；CLI 对协议违约返回 1、
  legacy/controlled 退出码行为不变。
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any, Final

import pytest

# 与 tests/test_paths.py 同款环境兜底：resolver 需要 COMPANY_BASE / LANLNK_BASE。
if not (os.environ.get("COMPANY_BASE") or os.environ.get("LANLNK_BASE")):
    os.environ["LANLNK_BASE"] = "/opt/code/docs/lanlnk"

import product_prd_generator.implementation_return_report as report_mod  # noqa: E402
from product_prd_generator.implementation_return_compat import (  # noqa: E402
    AUTHORIZED_DEV_DB_VERIFICATION_MODE,
    AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION,
    AUTHORIZED_DEV_DB_VERIFICATION_REQUIRED_FIELDS,
    authorized_dev_db_verification_branch_engaged,
    authorized_dev_db_verification_return_violations,
    controlled_verification_branch_engaged,
    normalize_implementation_return,
)
from product_prd_generator.implementation_return_report import (  # noqa: E402
    strict_validation_report,
)
from tests.test_product_governance_contracts import _validate  # noqa: E402  复用 Registry/$ref 解析

SCHEMA_NAME: Final = "implementation-return.schema.json"

TARGET_DB_ID: Final = "postgres-shared:5432/lnkcre_dev;role=lnkcre_dev_executor"
AUTHORIZED_RESOURCE: Final = "postgres-shared/lnkcre_dev"
PACKAGE_AUTH: Final = (
    "pkg:owner-decision-2026-12-25-lnkcre-dev-db-000352;"
    "sha256:2f9a1c4d7e8b3a6f0d5c2b1e4a7f8c3d6b9e2a5f8c1d4b7a0e3f6c9d2b5a8f1e"
)

# ---------------------------------------------------------------------------
# fixture 构造：一个「完备且自洽」的 authorized-dev-db-verification 回执基线，
# 各场景在其上做最小变异（fail-closed 负例只改一个面）。
# ---------------------------------------------------------------------------


def _base_dev_db_return(**overrides: Any) -> dict[str, Any]:
    ret: dict[str, Any] = {
        "schema_version": "1.0",
        "return_id": "RET-ADB-BASE",
        "product_id": "lnkcre",
        "origin_flow": "implementation-package-execution",
        "review_status": "reviewed",
        "trace_ids": ["REC-ADB-001"],
        "execution_mode": AUTHORIZED_DEV_DB_VERIFICATION_MODE,
        "executor_protocol_version": AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION,
        "package_consumed": True,
        "pushed": False,
        "changes": [],
        "authorized_dev_db_verification": {
            "result": "passed",
            "consumption_point": "first-side-effect",
            "package_authorization": PACKAGE_AUTH,
            "target_db": {
                "cluster": "postgres-shared",
                "database": "lnkcre_dev",
                "environment": "dev",
                "identity": TARGET_DB_ID,
            },
            "applied_migrations": [
                {
                    "version": "000352",
                    "direction": "up",
                    "command": "uv run alembic upgrade 000352",
                    "identity": "role=lnkcre_dev_executor",
                    "exit_code": 0,
                }
            ],
            "resources": [
                {
                    "resource_id": AUTHORIZED_RESOURCE,
                    "kind": "dev-shared-app-database",
                    "identity": TARGET_DB_ID,
                }
            ],
            "commands": [
                {
                    "command": "uv run alembic upgrade 000352",
                    "exit_code": 0,
                    "resource_id": AUTHORIZED_RESOURCE,
                    "identity": "role=lnkcre_dev_executor",
                }
            ],
            "effects": [
                {
                    "resource_id": AUTHORIZED_RESOURCE,
                    "identity": "role=lnkcre_dev_executor",
                    "operation": "migration-up",
                    "target": AUTHORIZED_RESOURCE,
                }
            ],
            "observations": [
                {
                    "resource_id": AUTHORIZED_RESOURCE,
                    "phase": "before",
                    "evidence_hash": "sha256:aaa",
                },
                {
                    "resource_id": AUTHORIZED_RESOURCE,
                    "phase": "after",
                    "evidence_hash": "sha256:bbb",
                },
            ],
            "cleanup": {"status": "not-required", "actions": []},
            "limits": {"max_migrations": 1, "max_duration_seconds": 600},
            "findings": ["ADB-1: migration 000352 applied and verified on lnkcre_dev"],
            "evidence_hashes": [{"algorithm": "sha256", "value": "bbb"}],
            "protected_surfaces": [
                {"surface": "product-code", "comparison": "untouched"},
                {"surface": "product-tests", "comparison": "untouched"},
                {"surface": "openspec", "comparison": "untouched"},
                {"surface": "business-database", "comparison": "untouched"},
                {"surface": "docs-repo", "comparison": "untouched"},
            ],
            "deviations": [],
        },
        "proposed_updates": [],
    }
    ret.update(overrides)
    return ret


_LEGACY_RETURN: Final[dict[str, Any]] = {
    "schema_version": "1.0",
    "return_id": "RET-ADB-LEGACY",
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
# schema 形态：optional top-level 字段，legacy 不带也通过
# ---------------------------------------------------------------------------


def test_dev_db_return_passes_json_schema_shape() -> None:
    errors = _validate(SCHEMA_NAME, _base_dev_db_return())
    assert errors == [], errors


def test_legacy_return_without_dev_db_field_passes_json_schema() -> None:
    assert _validate(SCHEMA_NAME, dict(_LEGACY_RETURN)) == []


def test_schema_does_not_conditionally_require_dev_db_fields() -> None:
    """schema 层全 optional——条件必填由协议校验承担（不伪称 conditional enforcement）。"""
    stripped = _base_dev_db_return()
    stripped.pop("authorized_dev_db_verification")
    stripped.pop("executor_protocol_version")
    assert _validate(SCHEMA_NAME, stripped) == []
    # 而协议层要求：execution_mode 声明即触发分支 → 台账缺失违约
    assert any("缺失" in v for v in authorized_dev_db_verification_return_violations(stripped))


def test_schema_rejects_malformed_dev_db_shapes() -> None:
    malformed = _base_dev_db_return()
    ledger = malformed["authorized_dev_db_verification"]
    ledger["result"] = "applied"
    assert any("applied" in e for e in _validate(SCHEMA_NAME, malformed))
    malformed2 = _base_dev_db_return()
    malformed2["authorized_dev_db_verification"]["consumption_point"] = "after-everything"
    assert any("after-everything" in e for e in _validate(SCHEMA_NAME, malformed2))
    malformed3 = _base_dev_db_return()
    malformed3["authorized_dev_db_verification"]["applied_migrations"][0]["direction"] = "sideways"
    assert any("sideways" in e for e in _validate(SCHEMA_NAME, malformed3))
    malformed4 = _base_dev_db_return()
    malformed4["authorized_dev_db_verification"]["observations"][0]["phase"] = "during"
    assert any("during" in e for e in _validate(SCHEMA_NAME, malformed4))
    # direction=down 形态合法（词表）——拒绝由协议层承担
    down = _base_dev_db_return()
    down["authorized_dev_db_verification"]["applied_migrations"][0]["direction"] = "down"
    assert _validate(SCHEMA_NAME, down) == []


# ---------------------------------------------------------------------------
# 分支隔离：与 controlled-verification 完全互不触发
# ---------------------------------------------------------------------------


def test_dev_db_signals_do_not_engage_controlled_branch() -> None:
    raw = _base_dev_db_return()
    assert authorized_dev_db_verification_branch_engaged(raw) is True
    assert controlled_verification_branch_engaged(raw) is False
    # 只带协议版本、不带 execution_mode/台账键：controlled 同样不触发
    partial = {
        "return_id": "RET-ADB-ONLYVERSION",
        "product_id": "lnkcre",
        "executor_protocol_version": AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION,
    }
    assert authorized_dev_db_verification_branch_engaged(partial) is True
    assert controlled_verification_branch_engaged(partial) is False


def test_controlled_and_legacy_do_not_engage_dev_db_branch() -> None:
    # 信号缺失的 legacy 回执
    assert authorized_dev_db_verification_branch_engaged(dict(_LEGACY_RETURN)) is False
    assert authorized_dev_db_verification_return_violations(dict(_LEGACY_RETURN)) == []
    # controlled 分支的信号（受控版本/模式）不触发本分支
    cv_signal = {
        "return_id": "RET-ADB-CVSIGNAL",
        "product_id": "lnkcre",
        "executor_protocol_version": "controlled-verification/1",
        "execution_mode": "controlled-verification",
    }
    assert authorized_dev_db_verification_branch_engaged(cv_signal) is False
    assert authorized_dev_db_verification_return_violations(cv_signal) == []
    assert controlled_verification_branch_engaged(cv_signal) is True


def test_report_sections_are_independent() -> None:
    report = strict_validation_report(_base_dev_db_return())
    assert report["authorized_dev_db_verification"] == {"present": True, "violations": []}
    assert report["controlled_verification"] == {"present": False, "violations": []}
    legacy = strict_validation_report(copy.deepcopy(_LEGACY_RETURN))
    assert legacy["authorized_dev_db_verification"] == {"present": False, "violations": []}
    assert legacy["controlled_verification"] == {"present": False, "violations": []}
    # source/normalized 段不被新段改变
    assert report["source"]["ok"] is True
    assert report["normalized"]["ok"] is True


# ---------------------------------------------------------------------------
# normalization：仅投影，无 warning，legacy 语义不变
# ---------------------------------------------------------------------------


def test_normalization_projects_dev_db_fields_verbatim() -> None:
    raw = _base_dev_db_return()
    snapshot = json.dumps(raw, sort_keys=True, ensure_ascii=False)
    view, warnings = normalize_implementation_return(raw)
    assert json.dumps(raw, sort_keys=True, ensure_ascii=False) == snapshot  # 只读
    assert view["authorized_dev_db_verification"] == raw["authorized_dev_db_verification"]
    assert view["executor_protocol_version"] == AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION
    assert not [w for w in warnings if "authorized" in w or "dev_db" in w]


def test_normalization_legacy_semantics_unchanged() -> None:
    view, warnings = normalize_implementation_return(copy.deepcopy(_LEGACY_RETURN))
    assert "authorized_dev_db_verification" not in view
    assert view["changes"][0]["feature_commits"] == ["abc123"]
    assert "authorized_dev_db" not in " ".join(warnings)


# ---------------------------------------------------------------------------
# 协议级 fail-closed：模式/版本/台账/授权
# ---------------------------------------------------------------------------


def test_signalled_mode_without_ledger_fails_closed() -> None:
    """声明本模式（任一信号）却省略台账 → 违约；不得降级为 legacy 通过。"""
    for signal in (
        {"execution_mode": AUTHORIZED_DEV_DB_VERIFICATION_MODE},
        {"executor_protocol_version": AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION},
    ):
        raw = _base_dev_db_return(**signal)
        raw.pop("authorized_dev_db_verification")
        raw.pop("executor_protocol_version", None)
        raw.pop("execution_mode", None)
        raw.update(signal)
        assert authorized_dev_db_verification_branch_engaged(raw) is True
        violations = authorized_dev_db_verification_return_violations(raw)
        assert len(violations) == 1 and "authorized_dev_db_verification: 缺失" in violations[0], signal
        assert _validate(SCHEMA_NAME, raw) == []  # schema 层不拦截——协议层是唯一防线
        section = strict_validation_report(raw)["authorized_dev_db_verification"]
        assert section["present"] is True and section["violations"] == violations
    # 显式 null
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"] = None
    assert authorized_dev_db_verification_return_violations(raw) == [
        "authorized_dev_db_verification: null 形态（台账缺失，不得降级为 legacy 通过）"
    ]
    # 非 object
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"] = ["not", "an", "object"]
    assert authorized_dev_db_verification_return_violations(raw) == [
        "authorized_dev_db_verification: 非 object 形态"
    ]


def test_execution_mode_must_match_ledger() -> None:
    raw = _base_dev_db_return(execution_mode="controlled-verification")
    assert any("execution_mode" in v and "不一致" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _base_dev_db_return(execution_mode="autonomous-batch")
    assert any("execution_mode" in v and "不一致" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    assert authorized_dev_db_verification_return_violations(
        _base_dev_db_return(execution_mode=AUTHORIZED_DEV_DB_VERIFICATION_MODE)
    ) == []


def test_protocol_version_must_be_exact_fixed_value() -> None:
    for version in ("controlled-verification/1", "authorized-dev-db-verification/2", "unknown/9"):
        raw = _base_dev_db_return(executor_protocol_version=version)
        assert any("不是本分支固定协议版本" in v and version in v
                   for v in authorized_dev_db_verification_return_violations(raw)), version
    raw = _base_dev_db_return()
    raw.pop("executor_protocol_version")
    assert any("executor_protocol_version" in v and "缺失" in v
               for v in authorized_dev_db_verification_return_violations(raw))


def test_package_authorization_required_no_generic_reuse() -> None:
    """无签发授权标识即无本模式——不得作为可复用的共享库写入模板。"""
    raw = _base_dev_db_return()
    ledger = raw["authorized_dev_db_verification"]
    ledger.pop("package_authorization")
    assert any("package_authorization" in v and "缺失" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["package_authorization"] = "   "
    assert any("package_authorization" in v and "缺失或为空" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    # schema 层不条件必填
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"].pop("package_authorization")
    assert _validate(SCHEMA_NAME, raw) == []


def test_required_fields_fail_closed() -> None:
    raw = _base_dev_db_return()
    for field in AUTHORIZED_DEV_DB_VERIFICATION_REQUIRED_FIELDS:
        stripped = copy.deepcopy(raw)
        stripped["authorized_dev_db_verification"].pop(field)
        violations = authorized_dev_db_verification_return_violations(stripped)
        assert any(f"authorized_dev_db_verification.{field}" in v and "缺失" in v
                   for v in violations), field
    # 形态：target_db/limits 非 object；effects/resources 非 list
    raw2 = _base_dev_db_return()
    raw2["authorized_dev_db_verification"].update(
        target_db="postgres-shared/lnkcre_dev", limits=None, effects={"a": 1}
    )
    violations = authorized_dev_db_verification_return_violations(raw2)
    assert any("target_db: 非 object" in v for v in violations)
    assert any("limits: 非 object" in v for v in violations)
    assert any("effects: 非 list" in v for v in violations)


# ---------------------------------------------------------------------------
# target_db 精确性：postgres-shared / lnkcre_dev / dev，缺一即违约
# ---------------------------------------------------------------------------


def test_target_db_must_be_exact_shared_dev_database() -> None:
    for patch in (
        {"cluster": "postgres-standalone"},
        {"database": "lnkcre_prod"},
        {"database": "lnkcre_test_clone"},
        {"environment": "prod"},
        {"environment": "test"},
        {"cluster": None},
    ):
        raw = _base_dev_db_return()
        raw["authorized_dev_db_verification"]["target_db"].update(patch)
        key = next(iter(patch))
        assert any(f"target_db.{key}" in v and "唯一授权值" in v
                   for v in authorized_dev_db_verification_return_violations(raw)), patch
    # 缺键
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["target_db"].pop("environment")
    assert any("target_db.environment" in v and "唯一授权值" in v
               for v in authorized_dev_db_verification_return_violations(raw))


# ---------------------------------------------------------------------------
# migration 精确性：000352 / up
# ---------------------------------------------------------------------------


def test_migration_must_be_exactly_000352_up() -> None:
    for version in ("000351", "000353", "352", 352, None):
        raw = _base_dev_db_return()
        raw["authorized_dev_db_verification"]["applied_migrations"][0]["version"] = version
        assert any("applied_migrations[0].version" in v and "000352" in v
                   for v in authorized_dev_db_verification_return_violations(raw)), version
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["applied_migrations"][0]["direction"] = "down"
    assert any("applied_migrations[0].direction" in v and "只允许 'up'" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    # 已消费回执空 migration 清单 → 违约
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["applied_migrations"] = []
    assert any("已消费回执必须登记" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    # migration 条目缺 identity / exit_code
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["applied_migrations"][0].pop("identity")
    raw["authorized_dev_db_verification"]["applied_migrations"][0].pop("exit_code")
    violations = authorized_dev_db_verification_return_violations(raw)
    assert any("applied_migrations[0].identity" in v for v in violations)
    assert any("applied_migrations[0].exit_code" in v for v in violations)
    # 多条 migration 同样逐条核对
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["applied_migrations"].append(
        {"version": "000353", "direction": "up", "identity": "r", "exit_code": 0}
    )
    assert any("000353" in v
               for v in authorized_dev_db_verification_return_violations(raw))


# ---------------------------------------------------------------------------
# 效果：精确枚举 + 落在授权库内
# ---------------------------------------------------------------------------


def test_effects_operation_exact_enum() -> None:
    for operation in ("insert", "delete", "drop", "reset", "truncate", "migration-down", "ddl", "push"):
        raw = _base_dev_db_return()
        raw["authorized_dev_db_verification"]["effects"][0]["operation"] = operation
        assert any("effects[0].operation" in v and "许可效果枚举" in v
                   for v in authorized_dev_db_verification_return_violations(raw)), operation


def test_effects_target_must_be_within_authorized_database() -> None:
    for target in (
        "postgres-shared/lnkcre_prod",
        "postgres-shared/other_db",
        "prod-db/lnkcre_shared",
        "openspec/changes/foo",
        "docs-repo/lanlnk/INDEX.md",
        "product-code/src/main.py",
        "postgres-shared/*",
        "*",
    ):
        raw = _base_dev_db_return()
        raw["authorized_dev_db_verification"]["effects"][0]["target"] = target
        assert any("effects[0].target" in v and ("不在授权开发库" in v or "wildcard" in v)
                   for v in authorized_dev_db_verification_return_violations(raw)), target
    # 授权库内的子目标（schema/表）合规
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["effects"][0]["target"] = (
        AUTHORIZED_RESOURCE + ".public.migrations"
    )
    assert authorized_dev_db_verification_return_violations(raw) == []


def test_effects_resource_id_must_be_exact_authorized_resource() -> None:
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["effects"][0]["resource_id"] = "test-db/clone_1"
    assert any("effects[0].resource_id" in v and "必须精确为" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    # resources 缺身份 / 空 resources 时效果不可归因到唯一授权写面
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["resources"][0]["identity"] = None
    assert any("resources[0].identity" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["resources"] = []
    violations = authorized_dev_db_verification_return_violations(raw)
    assert any("resources: 须登记唯一授权写面" in v for v in violations)


def test_resources_must_not_claim_disposable_or_isolated() -> None:
    """dev 共享应用库不是可弃置/隔离资源——伪称即违约（与 controlled 判据相反）。"""
    for flag in ("disposable", "isolated"):
        raw = _base_dev_db_return()
        raw["authorized_dev_db_verification"]["resources"][0][flag] = True
        assert any(f"resources[0].{flag}" in v and "不得声明为 true" in v
                   for v in authorized_dev_db_verification_return_violations(raw)), flag


# ---------------------------------------------------------------------------
# 命令：identity/exit code 必填；破坏性与越权 token fail closed
# ---------------------------------------------------------------------------


def test_commands_require_identity_and_exit_code() -> None:
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["commands"][0].pop("identity")
    assert any("commands[0].identity" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["commands"][0].pop("exit_code")
    assert any("commands[0].exit_code" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["commands"][0]["exit_code"] = "0"
    assert any("commands[0].exit_code" in v and "非 integer/null" in v
               for v in authorized_dev_db_verification_return_violations(raw))


def test_commands_with_destructive_tokens_fail_closed() -> None:
    for command in (
        "uv run alembic downgrade 000352",
        "psql -c 'DROP DATABASE lnkcre_dev'",
        "psql -c 'TRUNCATE table x'",
        "psql -c 'DELETE FROM users'",
        "bash reset-dev-db.sh",
        "psql -c 'ALTER TABLE x ADD COLUMN y'",
        "git commit -m x",
        "git push origin main",
        "openspec archive change foo",
    ):
        raw = _base_dev_db_return()
        raw["authorized_dev_db_verification"]["commands"][0]["command"] = command
        raw["authorized_dev_db_verification"]["applied_migrations"][0]["command"] = command
        violations = authorized_dev_db_verification_return_violations(raw)
        assert any("含不可授权 token" in v for v in violations), command


# ---------------------------------------------------------------------------
# 观测与 cleanup
# ---------------------------------------------------------------------------


def test_observations_require_before_and_after_when_consumed() -> None:
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["observations"] = [
        {"resource_id": AUTHORIZED_RESOURCE, "phase": "before", "evidence_hash": "sha256:aaa"}
    ]
    assert any("observations: 缺少 'after'" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["observations"][0]["resource_id"] = "other-db/x"
    assert any("observations[0].resource_id" in v
               for v in authorized_dev_db_verification_return_violations(raw))


def test_cleanup_only_not_required_and_no_destructive_actions() -> None:
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["cleanup"] = {
        "status": "succeeded",
        "actions": [{"action": "drop database lnkcre_dev"}],
    }
    violations = authorized_dev_db_verification_return_violations(raw)
    assert any("cleanup.status" in v and "not-required" in v for v in violations)
    assert any("cleanup.actions[0]" in v and "不可授权 token" in v for v in violations)


# ---------------------------------------------------------------------------
# 消费窗口与 preflight-blocked 自洽
# ---------------------------------------------------------------------------


def _preflight_blocked_return() -> dict[str, Any]:
    raw = _base_dev_db_return(package_consumed=False)
    cv = raw["authorized_dev_db_verification"]
    cv.update(
        result="blocked",
        consumption_point="preflight-blocked",
        blocking_stage="package-preflight:executor-protocol-unsupported",
        effects=[],
        applied_migrations=[],
    )
    return raw


def test_preflight_blocked_fixture_is_self_consistent() -> None:
    raw = _preflight_blocked_return()
    assert _validate(SCHEMA_NAME, raw) == []
    assert authorized_dev_db_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["authorized_dev_db_verification"]["violations"] == []
    # 只读 preflight 命令允许列出
    raw["authorized_dev_db_verification"]["commands"] = [
        {"command": "openspec list --json", "exit_code": 0,
         "resource_id": AUTHORIZED_RESOURCE, "identity": "role=lnkcre_dev_executor"}
    ]
    assert authorized_dev_db_verification_return_violations(raw) == []


def test_preflight_blocked_must_have_no_effects_or_migrations() -> None:
    base = _base_dev_db_return()
    raw = _preflight_blocked_return()
    raw["authorized_dev_db_verification"]["effects"] = copy.deepcopy(
        base["authorized_dev_db_verification"]["effects"]
    )
    assert any("不得记录任何副作用" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _preflight_blocked_return()
    raw["authorized_dev_db_verification"]["applied_migrations"] = copy.deepcopy(
        base["authorized_dev_db_verification"]["applied_migrations"]
    )
    assert any("不得登记已应用 migration" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _preflight_blocked_return()
    raw["authorized_dev_db_verification"].pop("blocking_stage")
    assert any("blocking_stage" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _preflight_blocked_return()
    raw["authorized_dev_db_verification"]["result"] = "passed"
    assert any("必须为 'blocked'" in v
               for v in authorized_dev_db_verification_return_violations(raw))


@pytest.mark.parametrize("point,consumed", [
    ("preflight-blocked", True),
    ("first-db-command", False),
    ("first-side-effect", False),
    ("runtime-start", False),
])
def test_consumption_point_package_consumed_mismatch_rejected(point: str, consumed: bool) -> None:
    raw = _base_dev_db_return(package_consumed=consumed)
    raw["authorized_dev_db_verification"]["consumption_point"] = point
    assert any("package_consumed" in v
               for v in authorized_dev_db_verification_return_violations(raw))


def test_consumed_window_cannot_roll_back() -> None:
    raw = _base_dev_db_return(return_id="RET-ADB-FAIL")
    raw["authorized_dev_db_verification"]["result"] = "failed"
    raw["authorized_dev_db_verification"]["commands"][0]["exit_code"] = 1
    raw["package_consumed"] = False
    assert any("package_consumed" in v and "first-side-effect" in v
               for v in authorized_dev_db_verification_return_violations(raw))


def test_result_and_consumption_point_vocabularies() -> None:
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["result"] = "applied"
    assert any("result: 野值" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["consumption_point"] = "after-everything"
    assert any("consumption_point: 野值" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    raw = _base_dev_db_return()
    raw.pop("package_consumed")
    assert any("package_consumed" in v and "缺失" in v
               for v in authorized_dev_db_verification_return_violations(raw))


# ---------------------------------------------------------------------------
# 禁止伪造 implementation/archive/push 声明
# ---------------------------------------------------------------------------


def test_no_fabricated_implementation_claims() -> None:
    raw = _base_dev_db_return()
    raw["changes"] = [
        {"change_id": "adb-change", "feature_commits": ["deadbeef"],
         "phase_record": {"created": {"skipped": True, "reason": "dev-db mode"}}}
    ]
    raw["pushed"] = True
    violations = authorized_dev_db_verification_return_violations(raw)
    assert any("feature_commits" in v for v in violations)
    assert any("phase_record" in v for v in violations)
    assert any("pushed" in v for v in violations)
    raw = _base_dev_db_return(archive_commit="83d03887917d3a928b972dfe674e516833649936")
    assert any("archive_commit" in v
               for v in authorized_dev_db_verification_return_violations(raw))
    # 干净基线：changes=[] + pushed=false
    assert authorized_dev_db_verification_return_violations(_base_dev_db_return()) == []


# ---------------------------------------------------------------------------
# CLI 退出码：协议违约 → 1；legacy / controlled 行为不变
# ---------------------------------------------------------------------------


def test_cli_exit_code_reflects_dev_db_violations(
    tmp_path: pytest.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(raw: dict[str, Any]) -> int:
        path = tmp_path / "return.json"
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        capsys.readouterr()
        return report_mod.main([str(path)])

    assert run(_base_dev_db_return()) == 0
    # migration 偏差 → 1（schema 形态通过也不例外）
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["applied_migrations"][0]["version"] = "000999"
    assert run(raw) == 1
    # 破坏性命令 token → 1
    raw = _base_dev_db_return()
    raw["authorized_dev_db_verification"]["commands"][0]["command"] = "alembic downgrade 000352"
    assert run(raw) == 1
    # 台账缺失 → 1
    raw = _base_dev_db_return()
    raw.pop("authorized_dev_db_verification")
    assert run(raw) == 1
    # legacy 行为不变
    assert run(copy.deepcopy(_LEGACY_RETURN)) == 0
    bad_legacy = copy.deepcopy(_LEGACY_RETURN)
    bad_legacy["schema_version"] = "9.9"
    assert run(bad_legacy) == 1


# ---------------------------------------------------------------------------
# 「已消费、迁移未启动」回执分支（change support-authorized-dev-db-pre-migration-
# stop-return，契约 v2.6）：消费点统一为 first-db-command；stop_stage 与消费点
# 分别登记；该分支不得携带迁移启动后的事实。
# ---------------------------------------------------------------------------

_STOP_BRANCH_HASH: Final = "d6051828bcfb0d71b36b47bae7a08a68b33db611fe7209eda303167ed78d21fe"


def _pre_migration_stop_return(**overrides: Any) -> dict[str, Any]:
    """消费点=first-db-command、迁移未启动的完备停止分支回执基线。"""
    raw = _base_dev_db_return(return_id="RET-ADB-PRE-MIGRATION-STOP")
    cv = raw["authorized_dev_db_verification"]
    cv.update(
        result="failed",
        consumption_point="first-db-command",
        stop_stage="db-identity-check",
        applied_migrations=[],
        effects=[],
        commands=[
            {
                "command": "psql -X -v ON_ERROR_STOP=1 -At -f sql/u01-identity.sql",
                "exit_code": 3,
                "resource_id": AUTHORIZED_RESOURCE,
                "identity": "role=lnkcre_dev_executor",
                "unit": "u01-identity",
            }
        ],
        observations=[
            {
                "resource_id": AUTHORIZED_RESOURCE,
                "phase": "before",
                "unit": "u01-identity",
                "exit_code": 3,
            }
        ],
        evidence_hashes=[
            {
                "algorithm": "sha256",
                "value": _STOP_BRANCH_HASH,
                "unit": "u01-identity",
                "kind": "stderr",
            }
        ],
    )
    ledger_overrides = overrides.pop("ledger", {})
    cv.update(ledger_overrides)
    raw.update(overrides)
    return raw


def _original_gap_shape_return() -> dict[str, Any]:
    """原始缺口样例形态（case A）：first-side-effect、已消费、迁移未启动、无 stop_stage。"""
    raw = _pre_migration_stop_return(return_id="RET-ADB-GAP-SHAPE")
    cv = raw["authorized_dev_db_verification"]
    cv.pop("stop_stage")
    cv["consumption_point"] = "first-side-effect"
    return raw


def test_original_gap_shape_keeps_two_original_violations_then_passes() -> None:
    raw = _original_gap_shape_return()
    violations = authorized_dev_db_verification_return_violations(raw)
    assert any("已消费回执必须登记" in v for v in violations)
    assert any("缺少 'after'" in v for v in violations)
    # 补上显式状态与证据后（first-db-command + stop_stage）通过
    fixed = _pre_migration_stop_return()
    assert authorized_dev_db_verification_return_violations(fixed) == []


def test_pre_migration_stop_fixture_passes_schema_protocol_and_cli(
    tmp_path: pytest.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = _pre_migration_stop_return()
    assert _validate(SCHEMA_NAME, raw) == []
    assert authorized_dev_db_verification_return_violations(raw) == []
    path = tmp_path / "return.json"
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    capsys.readouterr()
    assert report_mod.main([str(path)]) == 0
    report = strict_validation_report(raw)
    assert report["authorized_dev_db_verification"] == {"present": True, "violations": []}


def test_each_pre_migration_stop_stage_passes() -> None:
    for stage in ("db-identity-check", "migration-version-precondition", "before-snapshot"):
        raw = _pre_migration_stop_return(ledger={"stop_stage": stage})
        assert _validate(SCHEMA_NAME, raw) == [], stage
        assert authorized_dev_db_verification_return_violations(raw) == [], stage


def test_schema_enums_match_validator_vocabularies() -> None:
    from product_prd_generator.implementation_return_compat import (  # noqa: E402
        AUTHORIZED_DEV_DB_CONSUMPTION_POINTS,
        AUTHORIZED_DEV_DB_PRE_MIGRATION_STOP_STAGES,
    )

    schema = json.loads(
        (Path(__file__).resolve().parents[1] / "references" / "product-governance" / SCHEMA_NAME)
        .read_text(encoding="utf-8")
    )
    adb = schema["properties"]["authorized_dev_db_verification"]["properties"]
    assert adb["consumption_point"]["enum"] == list(AUTHORIZED_DEV_DB_CONSUMPTION_POINTS)
    assert adb["stop_stage"]["enum"] == list(AUTHORIZED_DEV_DB_PRE_MIGRATION_STOP_STAGES)


def test_schema_rejects_wild_stop_stage() -> None:
    raw = _pre_migration_stop_return(ledger={"stop_stage": "migration-executed"})
    assert any("migration-executed" in e for e in _validate(SCHEMA_NAME, raw))


def test_stop_branch_positive_shapes() -> None:
    # observations=[] 通过（无 after 观测即可，before 允许为空）
    raw = _pre_migration_stop_return(ledger={"observations": []})
    assert authorized_dev_db_verification_return_violations(raw) == []
    # 部分 before 取证（失败发生在完整 before 快照之前）：保留实际取得的证据
    raw = _pre_migration_stop_return(
        ledger={
            "observations": [{"resource_id": AUTHORIZED_RESOURCE, "phase": "before"}]
        }
    )
    assert authorized_dev_db_verification_return_violations(raw) == []
    # 常规形态 + first-db-command + 000352/up + before/after：已消费迁移分支照旧通过
    regular = _base_dev_db_return()
    regular["authorized_dev_db_verification"]["consumption_point"] = "first-db-command"
    assert authorized_dev_db_verification_return_violations(regular) == []
    # 常规形态 first-db-command 无 after 观测或空 migrations：维持原判定（失败）
    no_after = copy.deepcopy(regular)
    no_after["authorized_dev_db_verification"]["observations"] = [
        {"resource_id": AUTHORIZED_RESOURCE, "phase": "before"}
    ]
    assert any("缺少 'after'" in v for v in authorized_dev_db_verification_return_violations(no_after))
    empty_migrations = copy.deepcopy(regular)
    empty_migrations["authorized_dev_db_verification"]["applied_migrations"] = []
    assert any(
        "已消费回执必须登记" in v
        for v in authorized_dev_db_verification_return_violations(empty_migrations)
    )


def _mutate_gap(raw: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(raw)


@pytest.mark.parametrize("case,fragment", [
    ("package_consumed_false", "package_consumed"),
    ("result_passed", "只能为 'blocked' 或 'failed'"),
    ("result_partial", "只能为 'blocked' 或 'failed'"),
    ("stop_stage_removed", "已消费回执必须登记"),
    ("stop_stage_none", "stop_stage: 野值"),
    ("stop_stage_empty", "stop_stage: 野值"),
    ("stop_stage_migration", "stop_stage: 野值"),
    ("stop_stage_after_observation", "stop_stage: 野值"),
    ("stop_stage_completed", "stop_stage: 野值"),
    ("point_preflight_blocked", "仅适用于"),
    ("point_first_side_effect", "仅适用于"),
    ("point_runtime_start", "仅适用于"),
    ("applied_migrations_non_empty", "不得登记任何 migration"),
    ("effects_non_empty", "不得记录任何迁移效果"),
    ("after_observation", "不得携带 'after' 取证"),
    ("failed_exit_code_zero", "缺少失败证据"),
    ("failed_exit_code_null", "缺少失败证据"),
    ("failed_command_without_unit", ".unit"),
    ("evidence_hashes_empty", "证据哈希"),
    ("evidence_unit_mismatch", "证据哈希"),
])
def test_stop_branch_negatives_rejected(case: str, fragment: str) -> None:
    raw = _mutate_gap(_pre_migration_stop_return())
    cv = raw["authorized_dev_db_verification"]
    if case == "package_consumed_false":
        raw["package_consumed"] = False
    elif case == "result_passed":
        cv["result"] = "passed"
    elif case == "result_partial":
        cv["result"] = "partial"
    elif case == "stop_stage_removed":
        cv.pop("stop_stage")
    elif case == "stop_stage_none":
        cv["stop_stage"] = None
    elif case == "stop_stage_empty":
        cv["stop_stage"] = ""
    elif case == "stop_stage_migration":
        cv["stop_stage"] = "migration"
    elif case == "stop_stage_after_observation":
        cv["stop_stage"] = "after-observation"
    elif case == "stop_stage_completed":
        cv["stop_stage"] = "completed"
    elif case == "point_preflight_blocked":
        cv["consumption_point"] = "preflight-blocked"
    elif case == "point_first_side_effect":
        cv["consumption_point"] = "first-side-effect"
    elif case == "point_runtime_start":
        cv["consumption_point"] = "runtime-start"
    elif case == "applied_migrations_non_empty":
        cv["applied_migrations"] = [
            {"version": "000352", "direction": "up", "identity": "r", "exit_code": 0}
        ]
    elif case == "effects_non_empty":
        cv["effects"] = [
            {
                "resource_id": AUTHORIZED_RESOURCE,
                "identity": "role=lnkcre_dev_executor",
                "operation": "migration-up",
                "target": AUTHORIZED_RESOURCE,
            }
        ]
    elif case == "after_observation":
        cv["observations"] = [
            {"resource_id": AUTHORIZED_RESOURCE, "phase": "before", "unit": "u01-identity"},
            {"resource_id": AUTHORIZED_RESOURCE, "phase": "after", "evidence_hash": "sha256:bbb"},
        ]
    elif case == "failed_exit_code_zero":
        cv["commands"][0]["exit_code"] = 0
    elif case == "failed_exit_code_null":
        cv["commands"][0]["exit_code"] = None
    elif case == "failed_command_without_unit":
        cv["commands"][0].pop("unit")
    elif case == "evidence_hashes_empty":
        cv["evidence_hashes"] = []
    elif case == "evidence_unit_mismatch":
        cv["evidence_hashes"] = [
            {
                "algorithm": "sha256",
                "value": _STOP_BRANCH_HASH,
                "unit": "u02-version",
                "kind": "stderr",
            }
        ]
    violations = authorized_dev_db_verification_return_violations(raw)
    assert any(fragment in v for v in violations), (case, violations)


def test_stop_branch_package_consumed_missing_rejected() -> None:
    raw = _pre_migration_stop_return()
    raw.pop("package_consumed")
    assert any("package_consumed" in v and "缺失" in v
               for v in authorized_dev_db_verification_return_violations(raw))


def test_cli_exit_codes_for_stop_branch(
    tmp_path: pytest.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(raw: dict[str, Any]) -> int:
        path = tmp_path / "return.json"
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        capsys.readouterr()
        return report_mod.main([str(path)])

    # 三个合法回执形态均通过
    assert run(_pre_migration_stop_return()) == 0
    assert run(_preflight_blocked_return()) == 0
    assert run(_base_dev_db_return()) == 0
    # 每个负例 → 1
    for case, _fragment in [
        ("package_consumed_false", None),
        ("result_passed", None),
        ("stop_stage_removed", None),
        ("stop_stage_migration", None),
        ("applied_migrations_non_empty", None),
        ("effects_non_empty", None),
        ("after_observation", None),
        ("failed_exit_code_zero", None),
        ("failed_command_without_unit", None),
        ("evidence_hashes_empty", None),
        ("evidence_unit_mismatch", None),
    ]:
        raw = _mutate_gap(_pre_migration_stop_return())
        cv = raw["authorized_dev_db_verification"]
        if case == "package_consumed_false":
            raw["package_consumed"] = False
        elif case == "result_passed":
            cv["result"] = "passed"
        elif case == "stop_stage_removed":
            cv.pop("stop_stage")
        elif case == "stop_stage_migration":
            cv["stop_stage"] = "migration"
        elif case == "applied_migrations_non_empty":
            cv["applied_migrations"] = [
                {"version": "000352", "direction": "up", "identity": "r", "exit_code": 0}
            ]
        elif case == "effects_non_empty":
            cv["effects"] = [
                {
                    "resource_id": AUTHORIZED_RESOURCE,
                    "identity": "role=lnkcre_dev_executor",
                    "operation": "migration-up",
                    "target": AUTHORIZED_RESOURCE,
                }
            ]
        elif case == "after_observation":
            cv["observations"] = [
                {"resource_id": AUTHORIZED_RESOURCE, "phase": "after", "evidence_hash": "s"},
            ]
        elif case == "failed_exit_code_zero":
            cv["commands"][0]["exit_code"] = 0
        elif case == "failed_command_without_unit":
            cv["commands"][0].pop("unit")
        elif case == "evidence_hashes_empty":
            cv["evidence_hashes"] = []
        elif case == "evidence_unit_mismatch":
            cv["evidence_hashes"] = [
                {"algorithm": "sha256", "value": _STOP_BRANCH_HASH, "unit": "u02-version"}
            ]
        assert run(raw) == 1, case


@pytest.mark.parametrize("case, diagnostic", [
    ("null-result", "只能为 'blocked' 或 'failed'"),
    ("missing-hash-value", "证据哈希"),
    ("dbops-migrate", "迁移命令已登记"),
    ("alembic-upgrade", "迁移命令已登记"),
])
def test_stop_branch_rejects_contradictory_or_incomplete_evidence(
    case, diagnostic, tmp_path, capsys,
) -> None:
    raw = _pre_migration_stop_return()
    ledger = raw["authorized_dev_db_verification"]
    if case == "null-result":
        ledger["result"] = None
    elif case == "missing-hash-value":
        ledger["evidence_hashes"][0].pop("value")
    else:
        command = {
            "dbops-migrate": "go run ./cmd/dbops migrate",
            "alembic-upgrade": "uv run alembic upgrade 000352",
        }[case]
        ledger["commands"].append({"command": command, "identity": "stand-in", "exit_code": 1,
                                   "unit": "migration-attempt"})
        ledger["evidence_hashes"].append({"unit": "migration-attempt", "algorithm": "sha256",
                                          "value": _STOP_BRANCH_HASH})
    path = tmp_path / "return.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert report_mod.main([str(path)]) == 1
    violations = json.loads(capsys.readouterr().out)["authorized_dev_db_verification"]["violations"]
    assert any(diagnostic in violation for violation in violations), violations


@pytest.mark.parametrize("variant, expected", [
    ("valid", 0),
    ("missing-result", 1),
    ("missing-reason", 1),
    ("blank-reason", 1),
    ("missing-evidence", 1),
    ("wrong-unit", 1),
    ("migration-started", 1),
])
def test_stop_after_zero_exit_version_mismatch(
    variant: str, expected: int, tmp_path, capsys,
) -> None:
    raw = _pre_migration_stop_return()
    ledger = raw["authorized_dev_db_verification"]
    ledger["stop_stage"] = "migration-version-precondition"
    command = ledger["commands"][0]
    command.update(command="stand-in version query", unit="version-check", exit_code=0,
                   verification_result="failed", failure_reason="expected 000351, observed 000350")
    ledger["observations"] = [{"phase": "before", "unit": "version-check",
                               "expected_version": "000351", "observed_version": "000350"}]
    ledger["evidence_hashes"][0]["unit"] = "version-check"
    if variant == "missing-result":
        del command["verification_result"]
    elif variant == "missing-reason":
        del command["failure_reason"]
    elif variant == "blank-reason":
        command["failure_reason"] = "  "
    elif variant == "missing-evidence":
        ledger["evidence_hashes"] = []
    elif variant == "wrong-unit":
        ledger["evidence_hashes"][0]["unit"] = "different-check"
    elif variant == "migration-started":
        ledger["commands"].append({"command": "dbops migrate", "identity": "stand-in", "exit_code": 0})
    path = tmp_path / "return.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert report_mod.main([str(path)]) == expected
    violations = json.loads(capsys.readouterr().out)["authorized_dev_db_verification"]["violations"]
    diagnostic = {
        "missing-result": "verification_result=failed",
        "missing-reason": "failure_reason",
        "blank-reason": "failure_reason",
        "missing-evidence": "证据哈希",
        "wrong-unit": "证据哈希",
        "migration-started": "迁移命令已登记",
    }.get(variant)
    if diagnostic:
        assert any(diagnostic in violation for violation in violations), violations
    else:
        assert violations == []
