"""lnkreport-r2-fuse-verification/2 两道准入门回执契约测试（implementation-
package lnkreport-r2-v3-fuse-isolation-probe-20270101 草案 §3 A 裁定的离线
替身验证）。

本文件只覆盖 /2 专用回执面（schema/compat/report）。离线替身 = 纯合成回执
（fixture 构造器见文首三态基线），不创建真实命名空间、不挂载、不运行探针
或项目测试。执行器入口（admission 持久占位条目，真并发/跨启动防重用）与
协议文档归父切片——回执侧只做结构性判定（单占位、门-占位存在性、三态
互斥）。

覆盖向量（§3 A 第 3 项「重新验收」回执面 + 父切片评审补充）：

- 首门（gate1）拒绝 → 零副作用：零命令、零效果、零残留、cleanup 仅
  not-required、无 placeholder/gate2、package_consumed=false；
- 第二道门（gate2）拒绝 → 零助手调用、零放行记录、零挂载效果；
  prep_effects 封闭审计形态（封闭操作词表、归属已声明资源、非空 detail、
  不得编码挂载/助手调用）且与 cleanup/residuals 相关；不得借
  consumption_point 隐去准备效果；
- 门通过 → 绑定与重核证据（binding：namespace/父挂载/挂载路径三方一致 +
  recheck.verified）；正例只放行一次（releases 恰一条、恰一次 mount）；
- 已放行但未观测到挂载（助手调用失败）：与门被拒严格区分——仍为
  consumed-zero-mount + result=failed + 非零退出助手命令失败证据，
  正向声明一律拒绝；
- mounted 允许 result=failed（挂载后失败如实申报，不强迫 passed）；
  result=passed 沿用 /1 闭合校验（缺回收证据仍报 passed 即违约）；
- /1 历史回执不回归，且注入 /2 专属字段即 fail closed；分发无回退
  （未支持/交叉版本单一违约）。

本文件的纯合成 fixture 构造器可用于生成独立 CLI 输入。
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
    LNKREPORT_R2_FUSE_EVIDENCE_ROOT,
    LNKREPORT_R2_FUSE_HELPER_PATH,
    LNKREPORT_R2_FUSE_LEDGER_KEY,
    LNKREPORT_R2_FUSE_PACKAGE_ID,
    LNKREPORT_R2_FUSE_V2_CONSUMPTION_STATES,
    LNKREPORT_R2_FUSE_V2_PROTOCOL_SHAPE,
    LNKREPORT_R2_FUSE_V2_PROTOCOL_VERSION,
    LNKREPORT_R2_FUSE_VERIFICATION_MODE,
    LNKREPORT_R2_FUSE_VERIFICATION_PROTOCOL_VERSION,
    LNKREPORT_R2_FUSE_V2_REQUIRED_FIELDS,
    SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS,
    lnkreport_r2_fuse_v2_verification_return_violations,
    lnkreport_r2_fuse_verification_branch_engaged,
    lnkreport_r2_fuse_verification_return_violations,
)
from product_prd_generator.implementation_return_report import (  # noqa: E402
    strict_validation_report,
)
from tests.test_lnkreport_r2_fuse_verification_return_contracts import (  # noqa: E402
    _base_fuse_return,
)
from tests.test_product_governance_contracts import _validate  # noqa: E402  复用 Registry/$ref 解析

SCHEMA_NAME: Final = "implementation-return.schema.json"
V2: Final = LNKREPORT_R2_FUSE_V2_PROTOCOL_VERSION
V1: Final = LNKREPORT_R2_FUSE_VERIFICATION_PROTOCOL_VERSION
MODE: Final = LNKREPORT_R2_FUSE_VERIFICATION_MODE
ROOT: Final = LNKREPORT_R2_FUSE_EVIDENCE_ROOT
MOUNT: Final = ROOT + "/mnt/fuse-probe"
HELPER: Final = LNKREPORT_R2_FUSE_HELPER_PATH
DEVICE: Final = LNKREPORT_R2_FUSE_DEVICE_PATH
PLACEHOLDER_ID: Final = "ph-lnkreport-r2-v3-fuse-20270101-01"
NAMESPACE_ID: Final = "ns:fuse-probe-20270101"

_HASH_CLEANUP: Final = {
    "algorithm": "sha256",
    "value": "5b1e0a8f2d3c7e4f8a6b1d9e2c5f8a3d6e9b2c5f8a1d4e7b0c3f6a9d2e5b8c1",
    "path": ROOT + "/receipt/cleanup-readback.json",
}


# ---------------------------------------------------------------------------
# /2 fixtures：三态完备自洽基线（mounted 闭环 / 门被拒零挂载 / 首门被拒
# 未消费 / 已放行未观测挂载），各向量在其上做最小变异。
# ---------------------------------------------------------------------------


def _base_v2_return(**overrides: Any) -> dict[str, Any]:
    """/2 mounted 正例基线：首门通过 + 持久占位 + 第二门放行恰一次挂载
    + 绑定/重核证据 + /1 passed 闭合证据（恰一次 mount/unmount、回收证据、
    保护面全覆盖、probe 正向通过、定量限额）。"""
    overrides.setdefault("return_id", "RET-FUSE-V2-MOUNTED")
    ret = _base_fuse_return(executor_protocol_version=V2, **overrides)
    fv = ret[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv.pop("consumption_point", None)  # /2 禁止 /1 消费点字段
    fv["protocol_shape"] = LNKREPORT_R2_FUSE_V2_PROTOCOL_SHAPE
    fv["consumption_state"] = "mounted"
    fv["gate1"] = {"result": "passed", "checked": ["authorization", "package", "frozen-inputs"]}
    fv["placeholder"] = {
        "placeholder_id": PLACEHOLDER_ID,
        "exclusive": True,
        "persistent": True,
    }
    fv["gate2"] = {
        "result": "passed",
        "helper_invoked": True,
        "releases": [{"mount_path": MOUNT}],
        "binding": {
            "namespace_id": NAMESPACE_ID,
            "mount_path": MOUNT,
            "parent_mount_id": "mnt:root-1",
            "recheck": {"verified": True, "at": "before-release"},
        },
    }
    return ret


def _v2_gate2_rejected_return(**overrides: Any) -> dict[str, Any]:
    """/2 consumed-zero-mount（门被拒）基线：占位已记录、第二门被拒——
    零助手调用、零放行、零挂载效果，如实登记准备效果与回收。"""
    ret = _base_v2_return(return_id="RET-FUSE-V2-GATE2-REJECTED", **overrides)
    fv = ret[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["result"] = "blocked"
    fv["consumption_state"] = "consumed-zero-mount"
    fv["gate2"] = {
        "result": "blocked",
        "helper_invoked": False,
        "stop_stage": "namespace-bind-verification",
        "prep_effects": [
            {
                "resource_id": "namespace_id",
                "operation": "namespace-create",
                "detail": "user namespace created; bind verification failed before helper invocation",
            }
        ],
        "releases": [],
    }
    fv["commands"] = []
    fv["effects"] = []
    fv["residuals"] = []
    fv["observations"] = [
        {"resource_id": "namespace_id", "phase": "before", "evidence_hash": "sha256:aaa"},
    ]
    fv["cleanup"] = {
        "status": "succeeded",
        "evidence_path": ROOT + "/receipt/cleanup-readback.json",
        "actions": [{"action": "reap probe namespace", "exit_code": 0}],
        "readback": {"mount_present": False},
    }
    fv["findings"] = ["FUSE-2: gate2 rejected; placeholder retained, zero helper calls"]
    fv["evidence_hashes"] = [dict(_HASH_CLEANUP)]
    return ret


def _v2_gate1_blocked_return(**overrides: Any) -> dict[str, Any]:
    """/2 unconsumed 基线：首门只读预检被拒——零命令零效果零残留。"""
    ret = _base_v2_return(return_id="RET-FUSE-V2-GATE1-BLOCKED", **overrides)
    fv = ret[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["result"] = "blocked"
    fv["consumption_state"] = "unconsumed"
    ret["package_consumed"] = False
    fv.pop("placeholder")
    fv.pop("gate2")
    fv["gate1"] = {
        "result": "blocked",
        "blocking_stage": "admission:owner-authorization-missing",
    }
    fv["commands"] = []
    fv["effects"] = []
    fv["residuals"] = []
    fv["cleanup"] = {"status": "not-required", "actions": []}
    fv["observations"] = []
    fv["evidence_hashes"] = []
    fv["findings"] = ["FUSE-1: read-only gate1 blocked; package not consumed"]
    return ret


def _v2_released_zero_mount_return(**overrides: Any) -> dict[str, Any]:
    """/2 consumed-zero-mount（已放行未观测挂载）基线：门通过 + 放行一次，
    但助手调用失败（非零退出）、零观测挂载效果——result=failed。"""
    ret = _base_v2_return(return_id="RET-FUSE-V2-RELEASED-ZERO-MOUNT", **overrides)
    fv = ret[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["result"] = "failed"
    fv["consumption_state"] = "consumed-zero-mount"
    fv["commands"] = [
        {"argv": [HELPER, MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 1},
    ]
    fv["effects"] = []
    fv["residuals"] = []
    fv["observations"] = [
        {"resource_id": "mount_path", "phase": "before", "evidence_hash": "sha256:aaa"},
    ]
    fv["cleanup"] = {
        "status": "not-required",
        "actions": [],
        "readback": {"mount_present": False},
    }
    fv["findings"] = ["FUSE-3: gate2 released once; helper failed with exit 1; no mount observed"]
    fv["evidence_hashes"] = [dict(_HASH_CLEANUP)]
    return ret


def _v2_mounted_failed_return(**overrides: Any) -> dict[str, Any]:
    """/2 mounted + failed 基线：挂载已观测、探针失败、回收未证须申报残留。"""
    ret = _base_v2_return(return_id="RET-FUSE-V2-MOUNTED-FAILED", **overrides)
    fv = ret[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["result"] = "failed"
    fv["commands"] = [
        {"argv": [HELPER, MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0},
        {"argv": ["/usr/bin/ls", MOUNT], "role": "probe", "identity": "probe", "exit_code": 1},
        {"argv": [HELPER, "-u", MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 0},
    ]
    fv["cleanup"] = {"status": "unproved", "actions": []}
    fv["residuals"] = [
        {"resource_id": "mount_path", "state": "unknown", "detail": "mount readback not confirmed"}
    ]
    fv["findings"] = ["FUSE-4: probe failed after mount; recovery unproved, residual declared"]
    return ret


# ---------------------------------------------------------------------------
# schema 形态：词表封闭由 schema 承担
# ---------------------------------------------------------------------------


def test_v2_shape_passes_json_schema() -> None:
    for raw in (
        _base_v2_return(),
        _v2_gate2_rejected_return(),
        _v2_gate1_blocked_return(),
        _v2_released_zero_mount_return(),
        _v2_mounted_failed_return(),
    ):
        assert _validate(SCHEMA_NAME, raw) == []


def test_schema_rejects_v2_wild_vocab_values() -> None:
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["protocol_shape"] = "one-gate"
    assert any("one-gate" in e for e in _validate(SCHEMA_NAME, raw))
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["consumption_state"] = "half-consumed"
    assert any("half-consumed" in e for e in _validate(SCHEMA_NAME, raw))
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate1"]["result"] = "skipped"
    assert any("skipped" in e for e in _validate(SCHEMA_NAME, raw))
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["result"] = "partial"
    assert any("partial" in e for e in _validate(SCHEMA_NAME, raw))
    raw = _v2_gate2_rejected_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["prep_effects"][0]["operation"] = "mount"
    assert any("mount" in e for e in _validate(SCHEMA_NAME, raw))


def test_v2_vocab_constants_pinned() -> None:
    assert LNKREPORT_R2_FUSE_V2_CONSUMPTION_STATES == (
        "unconsumed",
        "consumed-zero-mount",
        "mounted",
    )
    assert LNKREPORT_R2_FUSE_V2_PROTOCOL_SHAPE == "two-gate"
    assert V2 in SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS


# ---------------------------------------------------------------------------
# 首门拒绝零副作用（§3 A 第 1 项 + 第 3 项向量 1）
# ---------------------------------------------------------------------------


def test_gate1_blocked_unconsumed_zero_side_effects_is_valid() -> None:
    raw = _v2_gate1_blocked_return()
    assert _validate(SCHEMA_NAME, raw) == []
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"] == {"present": True, "violations": []}


def test_gate1_blocked_any_command_or_effect_is_invalid() -> None:
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["commands"] = [
        {"argv": ["/usr/bin/stat", DEVICE], "role": "host-lead", "identity": "host-lead", "exit_code": 0}
    ]
    assert any("不得执行任何命令" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["effects"] = [
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "mount", "target": MOUNT}
    ]
    assert any("不得记录任何挂载副作用" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["residuals"] = [
        {"resource_id": "namespace_id", "state": "unknown", "detail": "x"}
    ]
    assert any("不得声明残留" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["cleanup"] = {"status": "succeeded"}
    assert any("只允许 'not-required'" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["placeholder"] = {
        "placeholder_id": PLACEHOLDER_ID, "exclusive": True, "persistent": True
    }
    assert any("不得携带占位" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"] = {"result": "blocked"}
    assert any("不得进入第二道门" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate1_blocked_return()
    raw["package_consumed"] = True
    assert any("package_consumed" in v and "false" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate1"]["commands"] = [
        {"argv": ["/usr/bin/stat", DEVICE], "role": "host-lead", "identity": "x", "exit_code": 0}
    ]
    assert any("gate1.commands" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["result"] = "failed"
    assert any("必须为 'blocked'" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate1"].pop("blocking_stage")
    assert any("gate1.blocking_stage" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


# ---------------------------------------------------------------------------
# 第二门拒绝零助手调用零放行（§3 A 第 2 项 + 第 3 项向量 2）
# ---------------------------------------------------------------------------


def test_gate2_rejected_consumed_zero_mount_is_valid() -> None:
    raw = _v2_gate2_rejected_return()
    assert _validate(SCHEMA_NAME, raw) == []
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"] == {"present": True, "violations": []}


def test_gate2_rejected_helper_invocation_or_release_is_invalid() -> None:
    raw = _v2_gate2_rejected_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["helper_invoked"] = True
    assert any("helper_invoked" in v and "false" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["releases"] = [{"mount_path": MOUNT}]
    assert any("不得携带放行记录" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"] = [
        {"argv": [HELPER, MOUNT], "role": "host-lead", "identity": "host-lead", "exit_code": 1}
    ]
    assert any("零助手调用" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["effects"] = [
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "mount", "target": MOUNT}
    ]
    assert any("不得声明 'consumed-zero-mount'" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_gate2_rejected_must_not_hide_prep_effects() -> None:
    """不得借 preflight-blocked（/1 消费点）隐去准备效果；prep_effects
    台账与 stop_stage 必填；回收未证须显式声明残留。"""
    raw = _v2_gate2_rejected_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["consumption_point"] = "preflight-blocked"
    assert any("consumption_point" in v and "不得携带" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate2_rejected_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"].pop("prep_effects")
    assert any("prep_effects" in v and "不得静默隐去" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate2_rejected_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"].pop("stop_stage")
    assert any("gate2.stop_stage" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 回收未证（unproved）却未声明残留 → 违约（准备面相关性）
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["cleanup"] = {"status": "unproved", "actions": []}
    fv["residuals"] = []
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("必须显式声明" in v and "残留" in v for v in violations)
    # 回收未证 + 显式残留 unknown → 合法（如实发射）
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["cleanup"] = {"status": "unproved", "actions": []}
    fv["residuals"] = [
        {"resource_id": "namespace_id", "state": "unknown", "detail": "namespace reap unconfirmed"}
    ]
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []


def test_prep_effects_closed_audited_shape() -> None:
    """prep_effects 封闭审计形态：封闭操作词表（挂载/助手调用不可编码）、
    归属已声明资源、非空 detail、evidence_path 限证据根、cleanup 相关性。"""
    base = _v2_gate2_rejected_return()
    # 操作词表外（mount 不可编码进准备面）
    raw = copy.deepcopy(base)
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["prep_effects"][0]["operation"] = "mount"
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("不在准备面词表" in v for v in violations)
    assert any("效果与命令台账" in v for v in violations)
    # 助手调用形态（operation=helper-invoke）同样拒绝
    raw = copy.deepcopy(base)
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["prep_effects"][0]["operation"] = "helper-invoke"
    assert any("不在准备面词表" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 非法形态 / 未声明资源 / 缺 detail
    raw = copy.deepcopy(base)
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["prep_effects"][0] = "not-an-object"
    assert any("非 object 形态" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = copy.deepcopy(base)
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["prep_effects"][0]["resource_id"] = "undeclared-resource"
    assert any("未在 resources 声明" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = copy.deepcopy(base)
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["prep_effects"][0].pop("detail")
    assert any("detail" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # evidence_path 出证据根
    raw = copy.deepcopy(base)
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["prep_effects"][0]["evidence_path"] = "/tmp/opencode/elsewhere.json"
    assert any("evidence_path" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 准备效果非空 + cleanup not-required → 自相矛盾
    raw = copy.deepcopy(base)
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["cleanup"] = {"status": "not-required", "actions": []}
    assert any("不得声明 not-required" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_gate2_rejected_placeholder_must_be_exclusive_and_persistent() -> None:
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["placeholder"]["exclusive"] = False
    assert any("placeholder.exclusive" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["placeholder"]["persistent"] = False
    assert any("placeholder.persistent" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["placeholder"].pop("placeholder_id")
    assert any("placeholder_id" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv.pop("placeholder")
    assert any("必须携带持久排他占位" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _v2_gate2_rejected_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv.pop("gate2")
    assert any("必须携带第二道门台账" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


# ---------------------------------------------------------------------------
# 门通过：绑定/重核证据 + 正例只放行一次（§3 A 第 3 项向量 3）
# ---------------------------------------------------------------------------


def test_gate2_passed_mounted_releases_exactly_once_is_valid() -> None:
    raw = _base_v2_return()
    assert _validate(SCHEMA_NAME, raw) == []
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"] == {"present": True, "violations": []}
    assert report["source"]["ok"] is True


def test_gate2_passed_binding_and_recheck_evidence_required() -> None:
    # 缺 binding → 违约
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"].pop("binding")
    assert any("gate2.binding" in v and "绑定与重核证据" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # namespace_id 不锚定资源台账 → 违约
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["binding"]["namespace_id"] = "ns:unbound"
    assert any("binding.namespace_id" in v and "不等于任何已声明资源身份" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # mount_path 不等于已声明挂载路径资源 identity → 违约
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["binding"]["mount_path"] = ROOT + "/mnt/other"
    assert any("binding.mount_path" in v and "不等于已声明挂载路径资源" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # mount_path 与放行记录不一致 → 违约
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["releases"] = [
        {"mount_path": ROOT + "/mnt/other"}
    ]
    assert any("binding.mount_path" in v and "放行记录" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 缺 parent_mount_id / recheck 非 verified → 违约
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["binding"].pop("parent_mount_id")
    assert any("parent_mount_id" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["binding"]["recheck"] = {"verified": False}
    assert any("recheck" in v and "重核" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 门通过携带 stop_stage（与被拒分支混淆）→ 违约
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["stop_stage"] = "late-failure"
    assert any("stop_stage" in v and "被拒" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_gate2_passed_more_than_one_release_is_invalid() -> None:
    raw = _base_v2_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["releases"] = [{"mount_path": MOUNT}, {"mount_path": MOUNT}]
    assert any("至多放行一次" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_v2_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["releases"] = []
    assert any("恰一条放行记录" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_v2_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["effects"] = [
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "mount", "target": MOUNT},
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "mount", "target": MOUNT},
        {"resource_id": "mount_path", "identity": MOUNT, "operation": "unmount", "target": MOUNT},
    ]
    assert any("挂载效果至多一次" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_mounted_missing_recovery_evidence_claiming_passed_is_invalid() -> None:
    """缺回收证据仍报 passed → 拒绝（沿用 /1 R08 闭合校验）。"""
    raw = _base_v2_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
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


def test_mounted_failed_cleanup_is_valid_not_forced_passed() -> None:
    """mounted + result=failed（挂载后探针失败、回收未证须申报残留）合法
    ——不强迫 passed；'blocked' 与野值仍拒绝。"""
    raw = _v2_mounted_failed_return()
    assert _validate(SCHEMA_NAME, raw) == []
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"] == {"present": True, "violations": []}
    # mounted + failed 却无残留且回收未证 → 违约（沿用 /1 已消费非通过口径）
    raw = _v2_mounted_failed_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["residuals"] = []
    assert any("必须显式声明" in v and "残留" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # mounted + blocked → 违约（已观测挂载不可 blocked）
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["result"] = "blocked"
    assert any("不得为 'blocked'" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


# ---------------------------------------------------------------------------
# 已放行未观测挂载：与门被拒严格区分，正向声明一律拒绝
# ---------------------------------------------------------------------------


def test_released_zero_mount_failed_is_valid_and_distinct_from_blocked_gate() -> None:
    raw = _v2_released_zero_mount_return()
    assert _validate(SCHEMA_NAME, raw) == []
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"] == {"present": True, "violations": []}
    # 区分判据：gate2.result=passed + releases=1 + result=failed + 非零退出
    # 助手命令 + 零挂载效果（见 fixture）——与门被拒（blocked/failed +
    # helper_invoked=false + stop_stage）互斥。


def test_released_zero_mount_positive_claims_are_rejected() -> None:
    # result=passed（放行冒充挂载成功）→ 违约
    raw = _v2_released_zero_mount_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["result"] = "passed"
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("零观测挂载" in v and "'failed'" in v for v in violations)
    # 声明 mounted 却零观测挂载 → 违约（不得冒充已观测挂载）
    raw = _v2_released_zero_mount_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["consumption_state"] = "mounted"
    assert any("恰一次已观测挂载效果" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 借 stop_stage 冒充门被拒 → 违约（门通过不携带 stop_stage）
    raw = _v2_released_zero_mount_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate2"]["stop_stage"] = "helper-failed"
    assert any("stop_stage" in v and "被拒" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 静默省略失败证据（无助手命令）→ 违约
    raw = _v2_released_zero_mount_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["commands"] = []
    assert any("失败证据" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    # 助手命令零退出却零观测挂载（挂载成功却无效果记录）→ 失败证据缺失
    raw = _v2_released_zero_mount_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["commands"][0]["exit_code"] = 0
    assert any("失败证据" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


# ---------------------------------------------------------------------------
# 三态严格区分 + 分发无回退 + /1 历史回归（含注入拒绝）
# ---------------------------------------------------------------------------


def test_consumption_state_cross_field_consistency() -> None:
    raw = _v2_gate1_blocked_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["gate1"]["result"] = "passed"
    assert any("unconsumed 仅适用于首门被拒" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["consumption_state"] = "mounted-again"
    assert any("consumption_state" in v and "野值" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))
    raw = _base_v2_return()
    raw.pop("package_consumed")
    assert any("package_consumed" in v and "缺失" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_v2_required_fields_enforced() -> None:
    for field in LNKREPORT_R2_FUSE_V2_REQUIRED_FIELDS:
        mutated = copy.deepcopy(_base_v2_return())
        mutated[LNKREPORT_R2_FUSE_LEDGER_KEY].pop(field)
        assert any(
            f"lnkreport_r2_fuse_verification.{field}" in v and "缺失" in v
            for v in lnkreport_r2_fuse_verification_return_violations(mutated)
        ), field
    raw = _base_v2_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["protocol_shape"] = "single-gate"
    assert any("protocol_shape" in v and "冻结值" in v for v in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_dispatch_no_fallback_for_unknown_or_cross_versions() -> None:
    raw = _base_v2_return()
    raw["executor_protocol_version"] = "lnkreport-r2-fuse-verification/3"
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert len(violations) == 1
    assert "无分发回退" in violations[0]
    assert "lnkreport-r2-fuse-verification/3" in violations[0]
    raw = _base_v2_return()
    raw["executor_protocol_version"] = "controlled-verification/1"
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert len(violations) == 1
    assert "controlled-verification/1" in violations[0]
    # /2 台账 + /1 版本：不静默按 /1 校验（/1 侧拒绝 /2 字段注入）
    raw = _base_v2_return()
    raw["executor_protocol_version"] = V1
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert any("/1 历史回执不得携带" in v and "gate2" in v for v in violations)
    raw = _base_v2_return()
    raw["executor_protocol_version"] = None
    violations = lnkreport_r2_fuse_verification_return_violations(raw)
    assert len(violations) == 1
    raw = _base_v2_return()
    raw.pop(LNKREPORT_R2_FUSE_LEDGER_KEY)
    assert lnkreport_r2_fuse_verification_branch_engaged(raw) is True
    assert lnkreport_r2_fuse_verification_return_violations(raw) == [
        "lnkreport_r2_fuse_verification: 缺失（回执已声明 "
        "lnkreport-r2-fuse-verification 模式或协议版本，不得省略专属台账"
        "降级为 legacy 或既有分支通过）"
    ]


def test_v1_historical_receipts_still_validated_by_v1_path() -> None:
    """/1 历史回执（维护切片 1 基线）不回归：分发进 /1 校验且零违约。"""
    raw = _base_fuse_return()
    assert raw["executor_protocol_version"] == V1
    assert lnkreport_r2_fuse_verification_return_violations(raw) == []
    from tests.test_lnkreport_r2_fuse_verification_return_contracts import (
        _preflight_blocked_return,
    )
    raw1 = _preflight_blocked_return()
    assert lnkreport_r2_fuse_verification_return_violations(raw1) == []
    # v2 公开函数对 /1 回执按 /2 语义判版本违约（独立入口不吞 /1）
    violations = lnkreport_r2_fuse_v2_verification_return_violations(raw1)
    assert any("必须逐字为" in v and V2 in v for v in violations)


def test_v1_rejects_injected_v2_only_fields() -> None:
    """/1 历史回执注入 /2 专属字段（gate1/placeholder/gate2/consumption_state/
    protocol_shape）→ fail closed，不得静默忽略。"""
    for key, value in (
        ("gate1", {"result": "passed"}),
        ("placeholder", {"placeholder_id": PLACEHOLDER_ID}),
        ("gate2", {"result": "blocked", "helper_invoked": False}),
        ("consumption_state", "consumed-zero-mount"),
        ("protocol_shape", "two-gate"),
    ):
        raw = _base_fuse_return()
        raw[LNKREPORT_R2_FUSE_LEDGER_KEY][key] = value
        violations = lnkreport_r2_fuse_verification_return_violations(raw)
        assert any(f".{key}" in v and "/1 历史回执不得携带" in v for v in violations), key
        # 严格报告计入失败（CLI 退出码 1）
        report = strict_validation_report(raw)
        assert bool(report["lnkreport_r2_fuse_verification"]["violations"]), key


def test_v2_receipts_do_not_engage_existing_branches() -> None:
    raw = _v2_gate2_rejected_return()
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"]["present"] is True
    assert report["controlled_verification"] == {"present": False, "violations": []}
    assert report["authorized_dev_db_verification"] == {"present": False, "violations": []}


# ---------------------------------------------------------------------------
# CLI 严格入口退出码（/2 四分支）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fixture",
    ["gate1-blocked", "gate2-rejected", "released-zero-mount", "mounted", "mounted-failed"],
)
def test_cli_exit_code_valid_v2_receipts(
    fixture: str, tmp_path: pytest.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    builders = {
        "gate1-blocked": _v2_gate1_blocked_return,
        "gate2-rejected": _v2_gate2_rejected_return,
        "released-zero-mount": _v2_released_zero_mount_return,
        "mounted": _base_v2_return,
        "mounted-failed": _v2_mounted_failed_return,
    }
    path = tmp_path / "return.json"
    path.write_text(json.dumps(builders[fixture](), ensure_ascii=False), encoding="utf-8")
    capsys.readouterr()
    assert report_mod.main([str(path)]) == 0


def test_cli_exit_code_v2_protocol_violation(
    tmp_path: pytest.Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """缺回收证据仍报 passed（/2 mounted）→ CLI 退出码 1。"""
    raw = _base_v2_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["cleanup"] = {"status": "unproved", "actions": []}
    fv["residuals"] = [{"resource_id": "mount_path", "state": "present", "detail": "x"}]
    path = tmp_path / "return.json"
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    capsys.readouterr()
    assert report_mod.main([str(path)]) == 1
    # /1 历史正例退出码不回归
    path.write_text(json.dumps(_base_fuse_return(), ensure_ascii=False), encoding="utf-8")
    capsys.readouterr()
    assert report_mod.main([str(path)]) == 0


def test_malformed_v2_receipt_does_not_crash_strict_report() -> None:
    raw = _base_v2_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["gate2"]["releases"] = "not-a-list"
    fv["effects"] = [["not", "an", "object"]]
    report = strict_validation_report(raw)
    assert report["lnkreport_r2_fuse_verification"]["present"] is True
    assert bool(report["lnkreport_r2_fuse_verification"]["violations"])


def test_v2_refuses_repeated_mount_helper_commands() -> None:
    raw = _base_v2_return()
    fv = raw[LNKREPORT_R2_FUSE_LEDGER_KEY]
    fv["commands"].append(fv["commands"][0].copy())
    assert any("助手命令各至多调用一次" in text for text in
               lnkreport_r2_fuse_verification_return_violations(raw))


def test_v2_zero_mount_refuses_unmount_effect() -> None:
    raw = _v2_gate2_rejected_return()
    raw[LNKREPORT_R2_FUSE_LEDGER_KEY]["effects"] = [
        item for item in _base_v2_return()[LNKREPORT_R2_FUSE_LEDGER_KEY]["effects"]
        if item["operation"] == "unmount"
    ]
    assert any("不得声明 'consumed-zero-mount'" in text for text in
               lnkreport_r2_fuse_verification_return_violations(raw))
