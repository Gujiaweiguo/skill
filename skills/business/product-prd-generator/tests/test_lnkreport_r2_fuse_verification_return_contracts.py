"""lnkreport-r2-fuse-verification 回执契约聚焦测试（implementation-package
lnkreport-r2-fuse-executor-support-20270101，维护切片 1：独立协议与严格回执
校验）。

对应评审向量（execution-review-vectors-lnkreport-r2-fuse-executor-support-
20270101.json）的回执面：R01-R08（严格回执）+ L01（既有协议兼容性不变）。
执行器入口面（A01-A07 / L02）归执行器侧切片，不在本文件。

范围（只覆盖本批共享 schema/compat/report 面）：

- 独立分支识别：fuse 专属信号（台账键 / 模式 / **版本前缀** / package_ref）
  触发本分支，不触发 controlled/authorized 分支（反向亦然）；legacy 零新增
  要求；版本信号出现而台账缺失（含 /2）不降级为 legacy（/2 两道门形态的
  专用向量见 test_lnkreport_r2_fuse_v2_two_gate_return_contracts.py）；
- 冻结面逐字匹配：mode/version 同时显式、package_id / company_id / helper /
  device / evidence_root、product_id 绑定 lnkreport；
- 声明/观测分离且匹配（未冻结宿主身份治理口径）；
- 封闭 argv 命令结构 + 封闭角色（host-lead / probe）；旗标白名单 {-u}，
  非自由文本黑名单；preflight 零命令；
- 规范路径包含：排除 ``.`` / ``..`` / NUL / ``//`` / 尾斜杠；
- 消费点 = claim-recorded（原子独占 claim，不等价于已观测副作用：已消费
  允许零效果）；
- R01 未消费 blocked 零命令零效果合法；R02/R03 已消费非通过（回收有证/
  缺证显式残留）合法；R04 同事实宣称 passed 非法；R05 台账缺失/交叉版本/
  错批次非法；R06 preflight-blocked 声称挂载效果非法；R07 无关资源/实施
  声明非法；R08 passed 须 probe 角色正向通过、独立保护面/回收证据引用、
  定量正数限额、恰一次 mount+unmount 闭环；
- L01：既有 controlled-verification 与 authorized-dev-db-verification 发布
  样例不受本批影响（段值与退出码不变）；controlled 分支钉自身版本。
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
    LNKREPORT_R2_FUSE_DEVICE_PATH,
    LNKREPORT_R2_FUSE_EFFECT_OPERATIONS,
    LNKREPORT_R2_FUSE_EVIDENCE_ROOT,
    LNKREPORT_R2_FUSE_HELPER_PATH,
    LNKREPORT_R2_FUSE_LEDGER_KEY,
    LNKREPORT_R2_FUSE_PACKAGE_ID,
    LNKREPORT_R2_FUSE_PRODUCT_ID,
    LNKREPORT_R2_FUSE_VERIFICATION_MODE,
    LNKREPORT_R2_FUSE_VERIFICATION_PROTOCOL_VERSION,
    LNKREPORT_R2_FUSE_VERIFICATION_REQUIRED_FIELDS,
    SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS,
    lnkreport_r2_fuse_verification_branch_engaged,
    lnkreport_r2_fuse_verification_return_violations,
    normalize_implementation_return,
)
from product_prd_generator.implementation_return_report import (  # noqa: E402
    strict_validation_report,
)
from tests.test_authorized_dev_db_verification_return_contracts import (  # noqa: E402
    _base_dev_db_return,
)
from tests.test_controlled_verification_return_contracts import (  # noqa: E402
    _base_controlled_return,
    _LEGACY_RETURN as _CONTROLLED_LEGACY_RETURN,
)
from tests.test_product_governance_contracts import _validate  # noqa: E402  复用 Registry/$ref 解析

SCHEMA_NAME: Final = "implementation-return.schema.json"
MODE: Final = LNKREPORT_R2_FUSE_VERIFICATION_MODE
VERSION: Final = LNKREPORT_R2_FUSE_VERIFICATION_PROTOCOL_VERSION
ROOT: Final = LNKREPORT_R2_FUSE_EVIDENCE_ROOT
MOUNT: Final = ROOT + "/mnt/fuse-probe"
HELPER: Final = LNKREPORT_R2_FUSE_HELPER_PATH
DEVICE: Final = LNKREPORT_R2_FUSE_DEVICE_PATH
PACKAGE_ID: Final = LNKREPORT_R2_FUSE_PACKAGE_ID


# ---------------------------------------------------------------------------
# fixture 构造：一个「完备且自洽」的 R08 valid-pass 基线（probe 角色正向探针
# + 独立保护面/回收证据引用 + 定量限额 + 恰一次 mount/unmount 闭环），各向量
# 在其上做最小变异。可直接复用为 CLI 证据 fixture（见文末 CLI 用例）。
# ---------------------------------------------------------------------------


def _base_fuse_return(**overrides: Any) -> dict[str, Any]:
    ret: dict[str, Any] = {
        "schema_version": "1.0",
        "return_id": "RET-FUSE-BASE",
        "product_id": LNKREPORT_R2_FUSE_PRODUCT_ID,
        "origin_flow": "implementation-package-execution",
        "review_status": "reviewed",
        "trace_ids": ["REC-FUSE-001"],
        "execution_mode": MODE,
        "executor_protocol_version": VERSION,
        "package_consumed": True,
        "pushed": False,
        "changes": [],
        "lnkreport_r2_fuse_verification": {
            "result": "passed",
            "consumption_point": "claim-recorded",
            "package_id": PACKAGE_ID,
            "company_id": "lanlnk",
            "helper": HELPER,
            "device": DEVICE,
            "evidence_root": ROOT,
            "resources": [
                {
                    "resource_id": "helper",
                    "kind": "fuse-helper",
                    "identity": HELPER,
                    "observed_identity": HELPER,
                },
                {
                    "resource_id": "device",
                    "kind": "fuse-device",
                    "identity": DEVICE,
                    "observed_identity": DEVICE,
                },
                {
                    "resource_id": "evidence_root",
                    "kind": "evidence-root",
                    "identity": ROOT,
                    "observed_identity": ROOT,
                },
                {
                    "resource_id": "mount_path",
                    "kind": "mount-path",
                    "identity": MOUNT,
                    "observed_identity": MOUNT,
                },
                {
                    "resource_id": "namespace_id",
                    "kind": "namespace",
                    "identity": "ns:fuse-probe-20270101",
                    "observed_identity": "ns:fuse-probe-20270101",
                },
            ],
            "commands": [
                {"argv": [HELPER, MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0},
                {"argv": ["/usr/bin/ls", MOUNT], "role": "probe", "identity": "probe", "exit_code": 0},
                {"argv": [HELPER, "-u", MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0},
            ],
            "effects": [
                {
                    "resource_id": "mount_path",
                    "identity": MOUNT,
                    "operation": "mount",
                    "target": MOUNT,
                },
                {
                    "resource_id": "mount_path",
                    "identity": MOUNT,
                    "operation": "unmount",
                    "target": MOUNT,
                },
            ],
            "observations": [
                {"resource_id": "mount_path", "phase": "before", "evidence_hash": "sha256:aaa"},
                {"resource_id": "mount_path", "phase": "after", "evidence_hash": "sha256:bbb"},
            ],
            "cleanup": {
                "status": "succeeded",
                "evidence_path": ROOT + "/receipt/cleanup-readback.json",
                "actions": [{"action": "fusermount3 -u " + MOUNT, "exit_code": 0}],
                "readback": {"mount_present": False},
            },
            "residuals": [],
            "limits": {"max_mounts": 1, "max_duration_seconds": 600},
            "findings": ["FUSE-1: single mount/unmount probe passed"],
            "evidence_hashes": [
                {
                    "algorithm": "sha256",
                    "value": "6c2f0a9e1d4b8e3f7a5c2d9e4b1f8a3c6d9e2b5f8c1a4d7e0b3f6c9a2d5e8b1",
                    "path": ROOT + "/receipt/probe-output.json",
                },
                {
                    "algorithm": "sha256",
                    "value": "5b1e0a8f2d3c7e4f8a6b1d9e2c5f8a3d6e9b2c5f8a1d4e7b0c3f6a9d2e5b8c1",
                    "path": ROOT + "/receipt/cleanup-readback.json",
                },
                {
                    "algorithm": "sha256",
                    "value": "4a0d9b7e1c2f6d3e9a5b8d2c7f4a1e6b9d3c8f2a7e5b1d9c4f6a3e8b2d5c7",
                    "path": ROOT + "/receipt/surface-project.json",
                },
                {
                    "algorithm": "sha256",
                    "value": "3f9c8a6d0b1e5c2f8d4a7e1b6c3f9a2e5d8c1f4b7a3e6d9c2f5a8e1b4d7",
                    "path": ROOT + "/receipt/surface-product-code.json",
                },
                {
                    "algorithm": "sha256",
                    "value": "2e8b7f5c9a0d4e1b7c3f6a9d2e5b8c1f4a7d3e9b6c2f5a8e1d4b7c0f3a",
                    "path": ROOT + "/receipt/surface-product-tests.json",
                },
                {
                    "algorithm": "sha256",
                    "value": "1d7a6e4b8f9c3d0e6b2a5c8f1d4b7a3e9c6d2f5a8e1b4d7c0f3a6e9b2",
                    "path": ROOT + "/receipt/surface-openspec.json",
                },
                {
                    "algorithm": "sha256",
                    "value": "0c695d3a7e8b2f1d5c9a4e7b0d3a6c9f5e8b2d1a7c4f0e3b6a9d2c5f8e1",
                    "path": ROOT + "/receipt/surface-docs-repo.json",
                },
            ],
            "protected_surfaces": [
                {"surface": "/opt/code/lnkreport", "comparison": "untouched", "evidence_path": ROOT + "/receipt/surface-project.json"},
                {"surface": "product-code", "comparison": "untouched", "evidence_path": ROOT + "/receipt/surface-product-code.json"},
                {"surface": "product-tests", "comparison": "untouched", "evidence_path": ROOT + "/receipt/surface-product-tests.json"},
                {"surface": "openspec", "comparison": "untouched", "evidence_path": ROOT + "/receipt/surface-openspec.json"},
                {"surface": "docs-repo", "comparison": "untouched", "evidence_path": ROOT + "/receipt/surface-docs-repo.json"},
            ],
            "deviations": [],
        },
        "proposed_updates": [],
    }
    ret.update(overrides)
    return ret


def _preflight_blocked_return(**overrides: Any) -> dict[str, Any]:
    """R01 基线：纯只读预检失败——未消费、零命令、零效果、零残留、not-required。"""
    raw = _base_fuse_return(
        return_id="RET-FUSE-R01", package_consumed=False, **overrides
    )
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["result"] = "blocked"
    fv["consumption_point"] = "preflight-blocked"
    fv["blocking_stage"] = "admission:owner-authorization-missing"
    fv["commands"] = []
    fv["effects"] = []
    fv["residuals"] = []
    fv["cleanup"] = {"status": "not-required", "actions": []}
    return raw


def _consumed_failure_return(**overrides: Any) -> dict[str, Any]:
    """R02/R03 基线：已消费、probe 角色探针失败（非零退出）。"""
    raw = _base_fuse_return(return_id="RET-FUSE-FAIL", **overrides)
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["result"] = "failed"
    fv["commands"] = [
        {"argv": [HELPER, MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0},
        {"argv": ["/usr/bin/ls", MOUNT], "role": "probe", "identity": "probe", "exit_code": 1},
        {"argv": [HELPER, "-u", MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0},
    ]
    fv["findings"] = ["FUSE-1: probe command failed after mount"]
    return raw


# ---------------------------------------------------------------------------
# schema 形态：全 optional，词表/封闭结构由 schema 承担；compat 不重复
# ---------------------------------------------------------------------------


def test_fuse_return_passes_json_schema_shape() -> None:
    assert _validate(SCHEMA_NAME, _base_fuse_return()) == []


def test_schema_does_not_conditionally_require_fuse_ledger() -> None:
    """schema 层全 optional（不带 fuse 台账也通过）——条件必填由协议校验承担。"""
    stripped = _base_fuse_return()
    stripped.pop(LNKREPORT_R2_FUSE_LEDGER_KEY)
    stripped.pop("executor_protocol_version")
    stripped.pop("execution_mode")
    assert _validate(SCHEMA_NAME, stripped) == []
    assert lnkreport_r2_fuse_verification_return_violations(stripped) == []


def test_schema_rejects_malformed_fuse_shapes() -> None:
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["result"] = "applied"
    assert any("applied" in e for e in _validate(SCHEMA_NAME, raw))
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["consumption_point"] = "first-side-effect"
    assert any("first-side-effect" in e for e in _validate(SCHEMA_NAME, raw))
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["commands"] = [{"argv": [""]}]
    assert any("non-empty" in e for e in _validate(SCHEMA_NAME, raw))
    # 缺 argv 键（改带 command 自由文本）/空 argv 数组由 compat 协议层承担
    # （见 test_command_closed_argv_whitelist），schema 层不重复必填。
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["commands"][0]["role"] = "attacker"
    assert any("attacker" in e for e in _validate(SCHEMA_NAME, raw))
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["effects"][0]["operation"] = "remount"
    assert any("remount" in e for e in _validate(SCHEMA_NAME, raw))
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["cleanup"]["status"] = "succeeded-with-guess"
    assert any("succeeded-with-guess" in e for e in _validate(SCHEMA_NAME, raw))
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["residuals"] = [
        {"resource_id": "mount_path", "state": "maybe"}
    ]
    assert any("maybe" in e for e in _validate(SCHEMA_NAME, raw))


def test_effect_operation_vocabulary_is_closed() -> None:
    assert LNKREPORT_R2_FUSE_EFFECT_OPERATIONS == ("mount", "unmount")


# ---------------------------------------------------------------------------
# 分支识别与隔离：fuse 信号不触发既有分支，反向亦然，legacy 零新增要求
# ---------------------------------------------------------------------------


def test_fuse_signals_do_not_engage_existing_branches() -> None:
    raw = _base_fuse_return()
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"] == {"present": True, "violations": []}
    assert report["controlled_verification"] == {"present": False, "violations": []}
    assert report["authorized_dev_db_verification"] == {"present": False, "violations": []}


def test_existing_branch_signals_do_not_engage_fuse_branch() -> None:
    for raw in (_base_controlled_return(), _base_dev_db_return()):
        report = strict_validation_report(copy.deepcopy(raw))
        assert report["lnkreport_r2_fuse_verification"] == {"present": False, "violations": []}
        assert report["controlled_verification"]["present"] == (
            "controlled_verification" in raw
        )


def test_controlled_receipt_with_fuse_version_is_cross_version_rejected() -> None:
    """既有分支台账 + fuse 版本 = 交叉混用：两分支各自 fail closed。"""
    raw = _base_controlled_return()
    raw["executor_protocol_version"] = VERSION
    report = strict_validation_report(raw)
    assert any("不支持的协议版本" in v for v in report["controlled_verification"]["violations"])
    assert any("缺失" in v for v in report["lnkreport_r2_fuse_verification"]["violations"])


def test_version_prefix_and_package_ref_do_not_fall_to_legacy() -> None:
    """未支持版本（前缀匹配）与包 ID 信号出现即触发本分支，不得降级 legacy。"""
    for signal in (
        {"executor_protocol_version": "lnkreport-r2-fuse-verification/2"},
        {"package_ref": PACKAGE_ID},
    ):
        raw = _base_controlled_return(**signal)
        raw.pop("controlled_verification")
        raw.pop("executor_protocol_version", None)
        raw.update(signal)
        assert lnkreport_r2_fuse_verification_branch_engaged(raw) is True, signal
        violations = lnkreport_r2_fuse_verification_return_violations(raw)
        assert any("lnkreport_r2_fuse_verification: 缺失" in v for v in violations), signal


def test_supported_executor_protocol_versions_registry_synced() -> None:
    """执行器协议文首支持集合与本常量对齐（三分支各版本在册，含 /2 两道门）。"""
    assert set(SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS) == {
        "controlled-verification/1",
        "authorized-dev-db-verification/1",
        VERSION,
        "lnkreport-r2-fuse-verification/2",
    }


def test_legacy_returns_are_unchanged_by_fuse_branch() -> None:
    raw = dict(_CONTROLLED_LEGACY_RETURN)
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    assert _validate(SCHEMA_NAME, raw) == []
    view, warnings = normalize_implementation_return(copy.deepcopy(raw))
    assert LNKREPORT_R2_FUSE_LEDGER_KEY not in view


def test_normalization_projects_fuse_fields_verbatim() -> None:
    raw = _base_fuse_return()
    snapshot = json.dumps(raw, sort_keys=True, ensure_ascii=False)
    view, warnings = normalize_implementation_return(raw)
    assert json.dumps(raw, sort_keys=True, ensure_ascii=False) == snapshot  # 只读
    assert view[LNKREPORT_R2_FUSE_LEDGER_KEY] == raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    assert not [w for w in warnings if "fuse" in w]


# ---------------------------------------------------------------------------
# R01-R08：严格回执向量
# ---------------------------------------------------------------------------


def test_r01_preflight_blocked_no_commands_no_effects_unconsumed_is_valid() -> None:
    raw = _preflight_blocked_return()
    assert _validate(SCHEMA_NAME, raw) == []
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"] == {"present": True, "violations": []}


def test_r02_consumed_failure_with_documented_exclusive_cleanup_is_valid() -> None:
    """探针失败 + 独立记录的排他回收（succeeded + 证据引用 + readback）→ 合法。"""
    raw = _consumed_failure_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["observations"] = [
        {"resource_id": "mount_path", "phase": "before", "evidence_hash": "sha256:aaa"},
        {"resource_id": "mount_path", "phase": "after", "evidence_hash": "sha256:ccc"},
    ]
    assert _validate(SCHEMA_NAME, raw) == []
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []


def test_r03_consumed_failure_unproved_cleanup_with_declared_residual_is_valid() -> None:
    """回收缺证 + 残留显式声明（unknown）→ 合法（如实发射未通过回执）。"""
    raw = _consumed_failure_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["cleanup"] = {"status": "unproved", "actions": []}
    fv["residuals"] = [
        {
            "resource_id": "mount_path",
            "state": "unknown",
            "detail": "unmount exit unknown; mount readback not confirmed",
        }
    ]
    fv["commands"] = [
        {"argv": [HELPER, MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0},
    ]
    fv["effects"] = [
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "mount", "target": MOUNT},
    ]
    assert _validate(SCHEMA_NAME, raw) == []
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []


def test_r04_same_facts_claiming_passed_is_invalid() -> None:
    """R03 同一事实 + result=passed → 违约（回收缺证不得宣称通过）。"""
    raw = _consumed_failure_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["result"] = "passed"
    fv["cleanup"] = {"status": "unproved", "actions": []}
    fv["residuals"] = [
        {"resource_id": "mount_path", "state": "present", "detail": "mount still present"}
    ]
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("cleanup.status" in v and "passed" in v for v in violations)
    assert any("residuals" in v and "不得声明残留" in v for v in violations)
    report = strict_validation_report(raw)
    assert report["source"]["ok"] is True  # schema 形态仍过——协议层是防线
    assert bool(report["lnkreport_r2_fuse_verification"]["violations"])


def test_r05_ledger_missing_or_protocol_mismatch_is_invalid() -> None:
    # (a) 声明 fuse 模式与版本却省略专属台账
    raw = _base_fuse_return()
    raw.pop(LNKREPORT_R2_FUSE_LEDGER_KEY)
    assert lnkreport_r2_fuse_verification_branch_engaged(raw) is True
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert len(violations) == 1 and "lnkreport_r2_fuse_verification: 缺失" in violations[0]
    assert _validate(SCHEMA_NAME, raw) == []  # schema 层不拦截——协议层是防线
    # 显式 null 同样 fail closed
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY] = None
    assert lnkreport_r2_fuse_verification_return_violations(raw) == [
        "lnkreport_r2_fuse_verification: null 形态（台账缺失，不得降级为 legacy 通过）"
    ]
    # (b) 独立分支配既有协议版本（交叉版本）
    raw = _base_fuse_return()
    raw["executor_protocol_version"] = "controlled-verification/1"
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("executor_protocol_version" in v and "controlled-verification/1" in v for v in violations)
    # (b') 版本对但模式缺失/错值（模式与版本必须同时显式）
    raw = _base_fuse_return()
    raw.pop("execution_mode")
    assert any("execution_mode" in v and "必须显式声明" in v
               for v in lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_fuse_return()
    raw["executor_protocol_version"] = None
    assert any("executor_protocol_version" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # (c) 台账内冻结面与协议不匹配（错批次）
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["package_id"] = "other-package-20260101"
    assert any("package_id" in v and "冻结值" in v
               for v in lnkreport_r2_fuse_verification_return_violations(raw))


def test_r06_preflight_blocked_claiming_mount_effect_is_invalid() -> None:
    raw = _preflight_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["effects"] = [
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "mount", "target": MOUNT},
    ]
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("不得记录任何挂载副作用" in v for v in violations)
    # preflight 执行任何命令（含只读 stat）同样违约——纯只读预检失败零命令
    raw = _preflight_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["commands"] = [
        {"argv": ["/usr/bin/stat", DEVICE], "role": "host-lead", "identity": "host-lead", "exit_code": 0}
    ]
    assert any("不得执行任何命令" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 结果非 blocked / 缺阻断阶段 / 残留声明 / cleanup 非 not-required 同样违约
    raw = _preflight_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["result"] = "failed"
    assert any("必须为 'blocked'" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _preflight_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY].pop("blocking_stage")
    assert any("blocking_stage" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_r07_unrelated_resource_and_implementation_claims_are_invalid() -> None:
    # (a) 无关资源：非冻结资源声明/观测不一致；挂载路径出证据根；错助手路径
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["resources"][3]["observed_identity"] = "/mnt/elsewhere/fuse"
    assert any("声明身份" in v and "观测身份" in v
               for v in lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["resources"][0]["identity"] = "/usr/local/bin/fusermount3"
    fv["resources"][0]["observed_identity"] = "/usr/local/bin/fusermount3"
    assert any("冻结资源" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["effects"][0]["target"] = "/mnt/elsewhere/fuse"
    assert any("未规范落在专属证据根" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 效果归属未声明资源（无关资源不可归因）
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["effects"][0]["resource_id"] = "prod-db/lnkreport_shared"
    assert any("未在 resources 声明" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # (b) 伪造 commit/archive/push 声明
    raw = _base_fuse_return()
    raw["changes"] = [{"change_id": "fuse-change", "feature_commits": ["deadbeef"]}]
    raw["pushed"] = True
    raw["archive_commit"] = "83d03887917d3a928b972dfe674e516833649936"
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("不得携带 change 执行条目" in v for v in violations)
    assert any("不得声明 push" in v for v in violations)
    assert any("归档提交声明" in v for v in violations)


def test_r08_valid_pass_requires_full_consistency() -> None:
    """正向基线合法；并钉死 passed 的完备性——单条保护面/空证据等骗不过。"""
    raw = _base_fuse_return()
    assert _validate(SCHEMA_NAME, raw) == []
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"] == {"present": True, "violations": []}
    assert report["source"]["ok"] is True

    # 只报一条保护面 → 缺封闭集合
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["protected_surfaces"] = [
        {"surface": "product-code", "comparison": "untouched", "evidence_path": ROOT + "/receipt/s1.json"}
    ]
    assert any("须全覆盖 untouched" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 有 deviation 的保护面 → passed 不允许
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["protected_surfaces"][4] = {"surface": "docs-repo", "comparison": "deviation"}
    assert any("须全覆盖 untouched" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 保护面缺独立证据引用（仅靠 phase:after 不构成保护面证据）
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["protected_surfaces"][0].pop("evidence_path")
    assert any("独立证据引用" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 独立证据引用未在 evidence_hashes 登记（path 合规但无对应 hash 条目）
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["protected_surfaces"][0]["evidence_path"] = ROOT + "/receipt/not-registered.json"
    assert any("须在 evidence_hashes 登记对应条目" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 回收缺独立证据引用 / 未登记
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["cleanup"].pop("evidence_path")
    assert any("cleanup.evidence_path" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["cleanup"]["evidence_path"] = ROOT + "/receipt/not-registered.json"
    assert any("须在 evidence_hashes 登记对应条目" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 证据引用不可稽核（无 path / path 出证据根）
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["evidence_hashes"] = [{"algorithm": "sha256", "value": "abc"}]
    assert any("证据引用必须可稽核" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["evidence_hashes"][0]["path"] = "/tmp/opencode/elsewhere.json"
    assert any("证据引用必须可稽核" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 无 probe 角色正向命令（host-lead 0 退出不算正向探针）
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"] = [
        {"argv": [HELPER, MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0},
        {"argv": [HELPER, "-u", MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0},
    ]
    assert any("probe 角色命令的正向通过" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # probe 命令非零退出
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"][1]["exit_code"] = 1
    assert any("probe 角色命令的正向通过" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 退出码 null
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"][1]["exit_code"] = None
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("退出码不得为 null" in v for v in violations)
    # 空限额 / 非定量 / 非正数限额
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["limits"] = {}
    assert any("limits" in v and "非空" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    for bad in ("600", 0, -1, True):
        raw = _base_fuse_return()
        raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["limits"] = {"max_duration_seconds": bad}
        assert any("定量正数" in v for v in
                   lnkreport_r2_fuse_verification_return_violations(raw)), bad
    # 缺 after 回读观测
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["observations"] = [fv["observations"][0]]
    assert any("'after' 取证" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 只有 mount 没有 unmount（闭环不齐）
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["effects"] = [fv["effects"][0]]
    assert any("恰一次 mount 且恰一次 unmount" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


# ---------------------------------------------------------------------------
# 封闭 argv 命令结构 + 固定数量上限 + 消费点语义 + 规范路径
# ---------------------------------------------------------------------------


def test_command_closed_argv_whitelist() -> None:
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    # 错助手路径（其他 fusermount）
    fv["commands"][0] = {"argv": ["/usr/bin/fusermount", MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0}
    assert any("助手必须使用固定路径" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # argv 恰为批准形状 [helper, mount] / [helper, "-u", mount]；
    # 旗标白名单外（-z/allow_other）与额外操作数均不在批准形状内
    for bad in (["-u", "-z"], ["-o", "allow_other", MOUNT], [MOUNT, MOUNT], ["-u"]):
        raw = _base_fuse_return()
        fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
        fv["commands"][0] = {"argv": [HELPER, *bad], "role": "host-lead", "identity": "host-lead", "exit_code": 0}
        assert any("恰为批准形状" in v for v in
                   lnkreport_r2_fuse_verification_return_violations(raw)), bad
    # 操作数不等于已声明挂载路径 identity（证据根内其他路径不算）
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"][0] = {"argv": [HELPER, ROOT + "/mnt/other"], "role": "host-lead", "identity": "host-lead", "exit_code": 0}
    assert any("恰为批准形状" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # probe 角色不得调用助手
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"][0] = {"argv": [HELPER, MOUNT], "role": "probe", "identity": "probe", "exit_code": 0}
    assert any("probe 角色不得调用挂载助手" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 非绝对路径 argv[0] / 缺 argv / 缺 identity / exit_code 形态 / 角色野值
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"][0] = {"argv": ["fusermount3", MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0}
    assert any("argv[0]" in v and "绝对路径" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"][0] = {"command": "fusermount3 " + MOUNT, "role": "host-lead", "identity": "host-lead", "exit_code": 0}
    assert any("argv" in v and "封闭 argv 结构必填" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"][0].pop("role")
    assert any("role" in v and "封闭角色词表" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"][0] = {"argv": [HELPER, MOUNT], "role": "host-lead", "exit_code": 0}
    assert any("identity" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"][0] = {"argv": [HELPER, MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": "0"}
    assert any("exit_code" in v and "非 integer/null" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_effect_target_must_equal_declared_mount_identity() -> None:
    """mount/unmount 目标须与已声明挂载路径资源 identity 相等（非证据根内任意路径）。"""
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["effects"][0]["target"] = ROOT + "/mnt/other"
    assert any("不等于任何已声明挂载路径资源" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 未声明挂载路径资源时，任何 mount/unmount 效果不可归因
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["resources"] = [r for r in fv["resources"] if r["resource_id"] != "mount_path"]
    assert any("不等于任何已声明挂载路径资源" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_malformed_receipt_does_not_crash_strict_report() -> None:
    """畸形回执（非 object 条目/不可哈希键值）在 schema+compat 并行校验下
    不抛 TypeError，报告如实给违约并计失败。"""
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["effects"] = [["not", "an", "object"], {"resource_id": {"a": 1}, "operation": ["mount"], "target": MOUNT}]
    fv["protected_surfaces"] = [{"surface": {"un": "hashable"}, "comparison": "untouched"}]
    fv["resources"] = [{"resource_id": "mount_path", "identity": 1, "observed_identity": 2}]
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"]["present"] is True
    assert bool(report["lnkreport_r2_fuse_verification"]["violations"])
    assert report["source"]["ok"] is False


def test_effect_counts_are_fixed_upper_bounds() -> None:
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["effects"] = [
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "mount", "target": MOUNT},
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "mount", "target": MOUNT},
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "unmount", "target": MOUNT},
    ]
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("挂载效果至多一次" in v for v in violations)


def test_frozen_surface_fields_and_product_binding() -> None:
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    for field, frozen in (
        ("helper", "/usr/bin/fusermount"),
        ("device", "/dev/fuse2"),
        ("evidence_root", "/opt/code/logs/other-root"),
        ("company_id", "lianyou"),
    ):
        mutated = copy.deepcopy(raw)
        mutated[LNKREPORT_R2_FUSE_LEDGER_KEY][field] = frozen
        assert any(f".{field}" in v and "冻结值" in v for v in
                   lnkreport_r2_fuse_verification_return_violations(mutated)), field
    mutated = copy.deepcopy(raw)
    mutated["product_id"] = "lnkcre"
    assert any("product_id" in v and "lnkreport" in v for v in
               lnkreport_r2_fuse_verification_return_violations(mutated))
    # 冻结面缺失
    for field in ("package_id", "company_id", "helper", "device", "evidence_root"):
        mutated = copy.deepcopy(raw)
        mutated[LNKREPORT_R2_FUSE_LEDGER_KEY].pop(field)
        assert any(f".{field}" in v and "缺失" in v for v in
                   lnkreport_r2_fuse_verification_return_violations(mutated)), field
    # 必填字段集逐项缺失
    for field in LNKREPORT_R2_FUSE_VERIFICATION_REQUIRED_FIELDS:
        mutated = copy.deepcopy(raw)
        mutated[LNKREPORT_R2_FUSE_LEDGER_KEY].pop(field)
        assert any(f"lnkreport_r2_fuse_verification.{field}" in v and "缺失" in v
                   for v in lnkreport_r2_fuse_verification_return_violations(mutated)), field


def test_mount_path_resource_must_be_canonical_within_evidence_root() -> None:
    """规范路径包含：拒绝 ``//``、尾斜杠、``.``/``..`` 段（越界逃逸）。"""
    for bad in (
        ROOT + "/mnt//fuse-probe",
        ROOT + "/",
        ROOT + "/mnt/../other",
        ROOT + "/./fuse-probe",
        ROOT + "/mnt/fuse-probe\x00",
    ):
        raw = _base_fuse_return()
        fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
        fv["resources"][3]["identity"] = bad
        fv["resources"][3]["observed_identity"] = bad
        assert any("未规范落在专属证据根" in v for v in
                   lnkreport_r2_fuse_verification_return_violations(raw)), bad


def test_consumption_point_is_atomic_claim_not_observed_effect() -> None:
    """已消费（claim-recorded）是原子独占 claim：允许零效果如实发射。"""
    raw = _base_fuse_return(return_id="RET-FUSE-CLAIM-ONLY")
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["result"] = "blocked"
    fv["commands"] = []
    fv["effects"] = []
    fv["residuals"] = []
    fv["cleanup"] = {"status": "not-required", "actions": []}
    fv["findings"] = ["FUSE-1: exclusive claim recorded; stopped before first side effect"]
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    # 消费点与 package_consumed 不一致 → 违约
    for point, consumed in (("preflight-blocked", True), ("claim-recorded", False)):
        raw = _base_fuse_return(package_consumed=consumed)
        raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["consumption_point"] = point
        assert any("package_consumed" in v for v in
                   lnkreport_r2_fuse_verification_return_violations(raw)), (point, consumed)
    raw = _base_fuse_return()
    raw.pop("package_consumed")
    assert any("package_consumed" in v and "缺失" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 野值消费点由 schema 词表拒绝（compat 不重复）
    raw = _base_fuse_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["consumption_point"] = "second-side-effect"
    assert any("second-side-effect" in e for e in _validate(SCHEMA_NAME, raw))


def test_declared_observed_identity_separation_required() -> None:
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    # 未冻结身份（namespace）缺观测 → 违约
    fv["resources"][4].pop("observed_identity")
    assert any("observed_identity" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 未冻结身份声明/观测不一致 → 违约
    raw = _base_fuse_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["resources"][4]["observed_identity"] = "ns:other-namespace"
    assert any("声明身份" in v and "观测身份" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


# ---------------------------------------------------------------------------
# L01：既有协议兼容性（发布样例不变）+ CLI 严格入口退出码
# ---------------------------------------------------------------------------


def test_l01_published_controlled_and_dev_db_examples_unchanged() -> None:
    for raw in (_base_controlled_return(), _base_dev_db_return()):
        report = strict_validation_report(copy.deepcopy(raw))
        assert report["source"]["ok"] is True
        assert report["controlled_verification"]["present"] == (
            "controlled_verification" in raw
        )
        assert report["controlled_verification"]["violations"] == []
        assert report["authorized_dev_db_verification"]["violations"] == []
        assert report["lnkreport_r2_fuse_verification"] == {"present": False, "violations": []}


def test_l01_controlled_branch_pins_own_protocol_version() -> None:
    """controlled 分支固定用自身版本校验（支持集合扩容不放松分支判定）。"""
    from product_prd_generator.implementation_return_compat import (
        controlled_verification_return_violations,
    )

    raw = _base_controlled_return()
    raw["executor_protocol_version"] = "authorized-dev-db-verification/1"
    assert any("不支持的协议版本" in v for v in
               controlled_verification_return_violations(raw))
    raw = _base_controlled_return()
    raw["executor_protocol_version"] = VERSION
    assert any("不支持的协议版本" in v for v in
               controlled_verification_return_violations(raw))


@pytest.mark.parametrize("fixture", ["r01", "r02", "r03", "r08"])
def test_cli_exit_code_valid_receipts(fixture: str, tmp_path: pytest.Path, capsys: pytest.CaptureFixture[str]) -> None:
    raw: dict[str, Any]
    if fixture == "r01":
        raw = _preflight_blocked_return()
    elif fixture == "r02":
        raw = _consumed_failure_return()
    elif fixture == "r03":
        raw = _consumed_failure_return()
        fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
        fv["cleanup"] = {"status": "unproved", "actions": []}
        fv["residuals"] = [{"resource_id": "mount_path", "state": "unknown", "detail": "x"}]
        fv["commands"] = [{"argv": [HELPER, MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0}]
        fv["effects"] = [{"resource_id": "mount_path", "identity": MOUNT, "operation": "mount", "target": MOUNT}]
    else:
        raw = _base_fuse_return()
    path = tmp_path / "return.json"
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    capsys.readouterr()
    assert report_mod.main([str(path)]) == 0


def test_cli_exit_code_protocol_violation(tmp_path: pytest.Path, capsys: pytest.CaptureFixture[str]) -> None:
    """R04（同事实宣称 passed）→ 真实严格 CLI 退出码 1。"""
    raw = _consumed_failure_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["result"] = "passed"
    fv["cleanup"] = {"status": "unproved", "actions": []}
    fv["residuals"] = [{"resource_id": "mount_path", "state": "present", "detail": "x"}]
    path = tmp_path / "return.json"
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    capsys.readouterr()
    assert report_mod.main([str(path)]) == 1
    # legacy 回执退出码行为不变
    path.write_text(json.dumps(_CONTROLLED_LEGACY_RETURN, ensure_ascii=False), encoding="utf-8")
    capsys.readouterr()
    assert report_mod.main([str(path)]) == 0


@pytest.mark.parametrize("mutation", ["malformed-target", "foreign-resource", "archive-path", "cleanup-contradiction"])
def test_strict_rejects_contradictions_and_unhashable_target(mutation: str) -> None:
    raw = _base_fuse_return()
    ledger = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    if mutation == "malformed-target":
        ledger["effects"][0]["target"] = []
    elif mutation == "foreign-resource":
        ledger["effects"][0]["resource_id"] = "device"
    elif mutation == "archive-path":
        raw["archive_path"] = "openspec/changes/archive/synthetic"
    else:
        ledger["cleanup"]["readback"]["mount_present"] = True
    report = strict_validation_report(raw)
    assert not report["source"]["ok"] or report[LNKREPORT_R2_FUSE_LEDGER_KEY]["violations"]
