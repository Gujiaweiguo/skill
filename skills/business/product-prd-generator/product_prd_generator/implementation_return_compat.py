"""implementation-return 存量 JSON 的兼容读取（过渡态，stdlib only）。

背景：`references/product-governance/implementation-return.schema.json` 是目标契约，
但 27 件真实回执（lnkcre/lnkcrm/lnkreport）存在形态漂移——changes[] 标识键
（change_id/change/id）混用、feature_commit(s) 标量/列表混用、trace_ids
数组/字符串/对象/缺失、proposed_updates 字符串/结构体/缺失、review_status
缺失或野值。本 helper 只做「兼容读取 + 归一化视图 + drift 警告」，不迁移、
不写回任何文件。

trace_ids 对象形态的确定性表示：对每个顶层键展开为 ``'.'.join(path)`` 风格的
稳定字符串（如 ``{"waves": ["W1-a"]}`` → ``["waves.W1-a"]``）。选择 dotted path
是因为它与 OpenSpec/治理文档里既有的 trace 写法（``changes.<id>``）一致，且对
标量与列表叶子统一、无歧义（JSON 对象保序，输出顺序即键序，确定性有保障）。

proposed_updates 两种结构体键集的归一映射：{target, update[, status]}（lnkcre/
lnkcrm 风格）原键对应填入；{destination_layer, summary, status}（lnkreport/
lnkchat 风格）按 destination_layer→target、summary→update、status→disposition
对应填入；status 缺省补 "proposed"。changes[].status 中 archived 与 done 同义，
统一折叠为 done。findings 变体（无 changes、以 findings/reconciliation_ids 承载）
不套 changes 模型、不伪造 changes，只记 warning。

用法：
    view, warnings = normalize_implementation_return(raw_dict)
"""

from __future__ import annotations

import re
from typing import Any

# 契约词表（与 schema enum 保持一致；rejected 表达否决，incomplete 已移除，
# 缺失信息由 warning 表达）。
REVIEW_STATUS_VOCAB: frozenset[str] = frozenset(
    {"pending", "reviewed", "absorbed", "rejected"}
)

# change 标识键的识别优先级（契约名在前，历史别名在后）。
_CHANGE_ID_KEYS: tuple[str, ...] = ("change_id", "change", "id")

_SCALAR = (str, int, float, bool)

# ---------------------------------------------------------------------------
# controlled-verification 回执分支（change add-controlled-isolated-verification-mode，
# tasks 3.1-3.3）。跨字段条件（分支触发与台账不可省略 / 新模式必填字段集 /
# consumption point 与 package_consumed 一致性 / 资源可弃置且隔离 / wildcard 与
# protected surface 拒绝 / 禁止伪造 implementation/archive/push 声明 / executor
# 协议版本校验）在这里以协议级校验函数实施——JSON schema 只声明字段形态（全
# optional），本模块不伪称 schema 做了 conditional enforcement，权限语义也不
# 复制进 schema。
# ---------------------------------------------------------------------------

# executor 支持的受控核验协议版本（首个副作用前校验；缺失/不支持 fail-closed）。
# 2026-12-25 起（change add-authorized-dev-db-verification-mode）同时包含
# authorized-dev-db-verification/1；2027-01-01 起（implementation-package
# lnkreport-r2-fuse-executor-support-20270101）同时包含
# lnkreport-r2-fuse-verification/1；同批次 §3 A 修订追加
# lnkreport-r2-fuse-verification/2（两道准入门，仅本批专用）——executor 协议
# 文首声明的支持集合与本集合对齐（见 openspec-practice
# test_execution_protocol_contract.py 跨文件对账）。
# **各分支仅接受自己的版本，不得交叉**：controlled 分支固定用
# CONTROLLED_VERIFICATION_PROTOCOL_VERSION 校验（不再查整集合，防混用）；
# authorized-dev-db / fuse 分支用各自固定常量。有序 tuple（controlled 在前）：
# 兼容既有测试按插入序取首个。
SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "controlled-verification/1",
    "authorized-dev-db-verification/1",
    "lnkreport-r2-fuse-verification/1",
    "lnkreport-r2-fuse-verification/2",
)

# controlled 分支自己的唯一协议版本（分支校验固定值，不查共享集合）。
CONTROLLED_VERIFICATION_PROTOCOL_VERSION: str = "controlled-verification/1"

# 受控核验回执声明的 execution_mode（与包契约 mode 枚举一致）。
CONTROLLED_VERIFICATION_MODE: str = "controlled-verification"

# 一次性消费窗口的翻转点（spec：首个授权副作用或 runtime 启动，取先到者）。
CONTROLLED_VERIFICATION_CONSUMPTION_POINTS: tuple[str, ...] = (
    "preflight-blocked",
    "first-side-effect",
    "runtime-start",
)

# 核验结果词表（与 schema enum 一致；协议层同样判定，不依赖 schema）。
CONTROLLED_VERIFICATION_RESULTS: tuple[str, ...] = (
    "blocked",
    "passed",
    "failed",
    "partial",
)

# controlled 模式回执的协议级必填字段集（schema 层全 optional，条件由本模块承担）。
# spec 要求回执记录核验结果、实际资源标识、命令与退出码、观测到的效果、保护资源
# 前后对照、清理/回读结果、findings、证据哈希与范围限度——逐项对应下列字段。
CONTROLLED_VERIFICATION_REQUIRED_FIELDS: tuple[str, ...] = (
    "result",
    "consumption_point",
    "resources",
    "commands",
    "effects",
    "observations",
    "cleanup",
    "findings",
    "evidence_hashes",
    "limits",
    "protected_surfaces",
)

# 形态约束：list 字段（含可选的 deviations）与 object 字段。
_CONTROLLED_LIST_FIELDS: tuple[str, ...] = (
    "resources",
    "commands",
    "effects",
    "observations",
    "findings",
    "evidence_hashes",
    "protected_surfaces",
    "deviations",
)
_CONTROLLED_OBJECT_FIELDS: tuple[str, ...] = ("cleanup", "limits")

# 效果条目不可使用的 wildcard/无界 target（fail-closed，不静默放行）。
_EFFECT_WILDCARD_TARGETS: frozenset[str] = frozenset({"*", "**", "all", "any"})

# 不可授权的不可约操作（commit/archive/spec-sync/push 等），效果台账中出现即违约。
_DENIED_EFFECT_OPERATIONS: frozenset[str] = frozenset(
    {"commit", "push", "archive", "spec-sync", "apply"}
)

# 不可触碰的受保护面关键词（效果 target 或资源标识命中即违约；完整权限矩阵在
# package 契约与 executor 协议，本清单只做回执侧 fail-closed 兜底，不散复制语义）。
_PROTECTED_SURFACE_MARKERS: tuple[str, ...] = (
    "product-code",
    "product-tests",
    "openspec",
    "business-database",
    "business-db",
    "prod-db",
    "permission-rows",
    "docs-repo",
)

# 顶层 archive_commit 形如提交号即视为伪造归档声明（"not-archived" 类哨兵不命中）。
_ARCHIVE_COMMIT_SHA_RE = re.compile(r"\A[0-9a-fA-F]{7,64}\Z")


def controlled_verification_branch_engaged(ret: dict[str, Any]) -> bool:
    """回执是否触发 controlled-verification 协议分支。

    触发条件（任一成立即触发，缺一不可降级）：

    - 携带 ``controlled_verification`` 键（含显式 ``null``）；
    - ``execution_mode`` 声明为 ``controlled-verification``；
    - 携带 ``executor_protocol_version`` 键。

    未触发的回执按 legacy 处理，零新增要求——legacy 回执从不携带这两个新键。
    触发后台账缺失/null/非 object 均 fail-closed：声明了受控核验却省略台账，不得
    被当作 legacy 回执通过。

    authorized-dev-db-verification 专属信号（该模式的台账键 / execution_mode /
    ``executor_protocol_version: authorized-dev-db-verification/1``）**不触发**
    本分支——两分支完全隔离，互不覆盖（change add-authorized-dev-db-verification-mode）；
    携带本分支专属信号（``controlled_verification`` 键 / controlled 模式声明）时
    仍照常触发。lnkreport-r2-fuse-verification 专属信号同理不触发（见
    :func:`lnkreport_r2_fuse_verification_branch_engaged`）。
    """
    if "controlled_verification" in ret:
        return True
    if ret.get("execution_mode") == CONTROLLED_VERIFICATION_MODE:
        return True
    if authorized_dev_db_verification_branch_engaged(ret):
        return False
    # lnkreport-r2-fuse-verification 分支（implementation-package
    # lnkreport-r2-fuse-executor-support-20270101）：同样不触发本分支——
    # 该分支专属信号（专属台账键 / execution_mode / 协议版本）出现时按
    # fuse 分支校验，不落回 controlled 兜底（executor_protocol_version
    # 存在即触发 controlled 的旧行为对本分支是误伤）。
    if lnkreport_r2_fuse_verification_branch_engaged(ret):
        return False
    return "executor_protocol_version" in ret


def _controlled_resource_ids(cv: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    resources = cv.get("resources")
    if isinstance(resources, list):
        for item in resources:
            if isinstance(item, dict) and isinstance(item.get("resource_id"), str):
                ids.add(item["resource_id"])
    return ids


def _controlled_verification_resource_violations(
    cv: dict[str, Any], violations: list[str]
) -> None:
    """资源须可证明「可弃置且隔离」：标识精确、非受保护面、两旗标严格为 true。

    spec：「WHEN a declared resource is a business database, an existing
    user/permission row set, an unisolated shared resource, or cannot be proven
    disposable and isolated THEN preflight SHALL deny the resource」。回执台账是
    事后证据，同样不得把未证明的资源记成合规——缺失或 false 一律 fail-closed。
    """
    resources = cv.get("resources")
    if not isinstance(resources, list):
        return
    for i, item in enumerate(resources):
        if not isinstance(item, dict):
            violations.append(f"controlled_verification.resources[{i}]: 非 object 形态")
            continue
        rid = item.get("resource_id")
        if not isinstance(rid, str) or not rid.strip():
            violations.append(
                f"controlled_verification.resources[{i}]: resource_id 缺失或为空"
            )
        elif any(marker in rid.lower() for marker in _PROTECTED_SURFACE_MARKERS):
            violations.append(
                f"controlled_verification.resources[{i}]: 资源标识 {rid!r} 命中受保护面，"
                "不可声明为隔离测试资源"
            )
        for flag in ("isolated", "disposable"):
            if item.get(flag) is not True:
                violations.append(
                    f"controlled_verification.resources[{i}].{flag}: 不为 true"
                    "（无法证明可弃置且隔离）"
                )


def _controlled_verification_effect_violations(
    cv: dict[str, Any], violations: list[str]
) -> None:
    declared = _controlled_resource_ids(cv)
    protected = {
        item.get("surface")
        for item in (
            cv.get("protected_surfaces")
            if isinstance(cv.get("protected_surfaces"), list)
            else []
        )
        if isinstance(item, dict) and isinstance(item.get("surface"), str)
    }
    effects = cv.get("effects")
    if not isinstance(effects, list):
        return
    for i, item in enumerate(effects):
        if not isinstance(item, dict):
            violations.append(f"controlled_verification.effects[{i}]: 非 object 形态")
            continue
        target = item.get("target")
        if not isinstance(target, str) or not target.strip():
            violations.append(
                f"controlled_verification.effects[{i}]: target 缺失或非字符串（无界效果不可授权）"
            )
        elif target.strip().lower() in _EFFECT_WILDCARD_TARGETS:
            violations.append(
                f"controlled_verification.effects[{i}]: wildcard/无界 target {target!r} 被拒绝"
            )
        elif any(marker in target.lower() for marker in _PROTECTED_SURFACE_MARKERS) or target in protected:
            violations.append(
                f"controlled_verification.effects[{i}]: target {target!r} 命中受保护面，不可授权"
            )
        operation = item.get("operation")
        if isinstance(operation, str) and operation.lower() in _DENIED_EFFECT_OPERATIONS:
            violations.append(
                f"controlled_verification.effects[{i}]: operation {operation!r} 属不可授权操作"
            )
        resource_id = item.get("resource_id")
        if not isinstance(resource_id, str) or not resource_id:
            violations.append(
                f"controlled_verification.effects[{i}]: resource_id 缺失（效果必须归属已声明资源）"
            )
        elif resource_id not in declared:
            # 未声明即违约——resources 为空时同样适用（「每个效果可归因到清单内资源
            # 与身份」，无声明资源则任何效果都不可归因）。
            violations.append(
                f"controlled_verification.effects[{i}]: 资源 {resource_id!r} 未在 resources 声明"
            )


def _controlled_verification_claim_violations(
    ret: dict[str, Any], violations: list[str]
) -> None:
    """controlled 回执禁止伪造 implementation/archive/push 声明（spec 场景三）。

    本模式不进入任何 apply/实现生命周期：``changes`` 只能是空列表（非空即属
    实施声明，不论条目内有无提交号）；``pushed`` 不得为 true；顶层
    ``archive_commit`` 不得是提交号（"not-archived" 类哨兵不命中）。
    """
    if ret.get("pushed") is True:
        violations.append("pushed: controlled-verification 回执不得声明 push")
    archive_commit = ret.get("archive_commit")
    if isinstance(archive_commit, str) and _ARCHIVE_COMMIT_SHA_RE.match(
        archive_commit.strip()
    ):
        violations.append(
            "archive_commit: controlled-verification 回执不得携带归档提交声明"
        )
    changes = ret.get("changes")
    if changes is None:
        return
    if not isinstance(changes, list):
        violations.append("changes: controlled-verification 回执的 changes 须为空列表 []")
        return
    if changes:
        violations.append(
            "changes: controlled-verification 回执不得携带 change 执行条目（须为 []）"
        )
    for i, item in enumerate(changes):
        if not isinstance(item, dict):
            continue
        for key in ("feature_commit", "feature_commits", "archive_commit", "phase_record"):
            if item.get(key) is not None:
                violations.append(
                    f"changes[{i}].{key}: controlled-verification 回执不得携带实施/归档阶段声明"
                )


def controlled_verification_return_violations(ret: dict[str, Any]) -> list[str]:
    """对一件回执做 controlled-verification 分支的协议级跨字段校验。

    这是 JSON schema 之外的条件校验（schema 只声明形态、全 optional）：

    - 回执未触发受控分支（legacy modes）→ 无任何检查，返回空列表——legacy
      source/normalized 语义不变；
    - 触发条件见 :func:`controlled_verification_branch_engaged`；触发后台账缺失、
      null 或非 object → fail-closed；
    - 台账合规性 → executor 协议版本、模式一致、必填字段集与形态、核验结果词表、
      consumption point 与 ``package_consumed`` 一致性（preflight-blocked 还须
      有阻断阶段、结果为 blocked、零副作用）、资源可弃置且隔离、效果归属/
      wildcard/受保护面拒绝、禁止伪造实施/归档/推送声明，逐条记 violations。

    本函数只读输入，不写回文件；返回确定性顺序的 violation 字符串列表。
    """
    violations: list[str] = []
    cv = ret.get("controlled_verification")
    if cv is None:
        if not controlled_verification_branch_engaged(ret):
            return violations  # legacy 回执：零新增要求
        if "controlled_verification" in ret:
            return ["controlled_verification: null 形态（台账缺失，不得降级为 legacy 通过）"]
        return [
            "controlled_verification: 缺失（回执已声明受控核验模式或 "
            "executor_protocol_version，不得省略台账降级为 legacy 通过）"
        ]

    if not isinstance(cv, dict):
        return ["controlled_verification: 非 object 形态"]

    mode = ret.get("execution_mode")
    if mode is not None and mode != CONTROLLED_VERIFICATION_MODE:
        violations.append(
            f"execution_mode: 受控核验回执声明为 {mode!r}，"
            "与 controlled_verification 台账不一致"
        )

    # executor 协议版本：缺失/非字符串/不支持版本均 fail-closed。
    version = ret.get("executor_protocol_version")
    if version is None:
        violations.append(
            "executor_protocol_version: 缺失（controlled-verification 分支必填，"
            "executor 须在首个副作用前校验支持版本）"
        )
    elif not isinstance(version, str) or not version.strip():
        violations.append(f"executor_protocol_version: 非字符串形态 {version!r}")
    elif version != CONTROLLED_VERIFICATION_PROTOCOL_VERSION:
        violations.append(
            f"executor_protocol_version: 不支持的协议版本 {version!r}（"
            f"controlled 分支只接受自己的版本 {CONTROLLED_VERIFICATION_PROTOCOL_VERSION!r}，"
            "不是本分支协议版本，不与其余支持集合混用）"
        )

    # 必填字段集与形态（schema 层 optional，协议层条件必填；值为 null 同样不合规）。
    for field in CONTROLLED_VERIFICATION_REQUIRED_FIELDS:
        if field not in cv:
            violations.append(f"controlled_verification.{field}: 缺失（controlled 模式必填）")
    for field in _CONTROLLED_LIST_FIELDS:
        if field in cv and not isinstance(cv[field], list):
            violations.append(
                f"controlled_verification.{field}: 非 list 形态 {type(cv[field]).__name__}"
            )
    for field in _CONTROLLED_OBJECT_FIELDS:
        if field in cv and not isinstance(cv[field], dict):
            violations.append(
                f"controlled_verification.{field}: 非 object 形态 {type(cv[field]).__name__}"
            )

    result = cv.get("result")
    if result is not None and result not in CONTROLLED_VERIFICATION_RESULTS:
        violations.append(
            f"controlled_verification.result: 野值 {result!r}（不在词表 "
            f"{list(CONTROLLED_VERIFICATION_RESULTS)}）"
        )

    # consumption point 与一次性消费窗口一致性。
    point = cv.get("consumption_point")
    if point not in CONTROLLED_VERIFICATION_CONSUMPTION_POINTS:
        violations.append(
            f"controlled_verification.consumption_point: 野值 {point!r}（不在词表 "
            f"{list(CONTROLLED_VERIFICATION_CONSUMPTION_POINTS)}）"
        )
    consumed = ret.get("package_consumed")
    if consumed is None:
        violations.append("package_consumed: 缺失（controlled-verification 回执必填消费窗口状态）")
    elif point == "preflight-blocked" and consumed is not False:
        violations.append(
            "package_consumed: preflight-blocked 必须为 false（阻断发生在首个副作用/runtime 启动前）"
        )
    elif point in ("first-side-effect", "runtime-start") and consumed is not True:
        violations.append(
            f"package_consumed: {point} 后必须为 true（一次性窗口已在首个副作用/启动时翻转）"
        )
    if point == "preflight-blocked":
        # 未消费的回执不得自相矛盾：须指明阻断阶段、结果为 blocked、零副作用——
        # 否则「已产生副作用却声称未消费」会给一次性窗口的重跑留后门。
        stage = cv.get("blocking_stage")
        if not isinstance(stage, str) or not stage.strip():
            violations.append(
                "controlled_verification.blocking_stage: preflight-blocked 时缺失或为空"
            )
        if result is not None and result != "blocked":
            violations.append(
                f"controlled_verification.result: preflight-blocked 时必须为 'blocked'，实际 {result!r}"
            )
        effects = cv.get("effects")
        if isinstance(effects, list) and effects:
            violations.append(
                "controlled_verification.effects: preflight-blocked（未消费）不得记录任何副作用"
            )

    _controlled_verification_resource_violations(cv, violations)
    _controlled_verification_effect_violations(cv, violations)
    _controlled_verification_claim_violations(ret, violations)
    return violations


# ---------------------------------------------------------------------------
# authorized-dev-db-verification 回执分支（change add-authorized-dev-db-verification-mode）。
# 与 controlled-verification 分支**完全隔离、互不覆盖、互不放宽**：本模式不要求
# 目标库 disposable/隔离证明（dev 共享应用库本就不是可弃置资源），代价是把授权面
# 收窄到唯一写面——postgres-shared 共享实例上的 lnkcre_dev，唯一许可效果 = 应用
# 既有 migration 000352 的 UP 方向。任何偏差（模式/版本/台账不一致、库不是
# postgres-shared/lnkcre_dev/dev、migration 不是 000352 或方向非 up、wildcard/
# 保护目标、DOWN/reset/drop/truncate/delete/commit/push/archive/spec-sync/apply、
# 效果不落在授权库内）一律 fail closed。跨字段条件同样由本模块的协议级校验函数
# 实施，JSON schema 只声明字段形态（全 optional），权限语义不散复制进 schema。
# ---------------------------------------------------------------------------

# 本分支唯一的协议版本（契约 v2.4：固定值，无版本协商）。
AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION: str = "authorized-dev-db-verification/1"

# 本分支声明的 execution_mode（与包契约 mode 枚举一致）。
AUTHORIZED_DEV_DB_VERIFICATION_MODE: str = "authorized-dev-db-verification"

# 唯一授权写面：postgres-shared 共享实例上的 lnkcre_dev（dev 环境）。
AUTHORIZED_DEV_DB_CLUSTER: str = "postgres-shared"
AUTHORIZED_DEV_DB_NAME: str = "lnkcre_dev"
AUTHORIZED_DEV_DB_ENVIRONMENT: str = "dev"
AUTHORIZED_DEV_DB_RESOURCE_ID: str = f"{AUTHORIZED_DEV_DB_CLUSTER}/{AUTHORIZED_DEV_DB_NAME}"

# 唯一许可的 migration 与方向（Owner 2026-12-25 裁决：000352，UP，不清库不重置）。
AUTHORIZED_DEV_DB_MIGRATION_VERSION: str = "000352"
AUTHORIZED_DEV_DB_MIGRATION_DIRECTION: str = "up"

# 许可效果集（精确枚举）：仅「应用指定既有 migration 的 UP 方向」这一效果。
AUTHORIZED_DEV_DB_EFFECT_OPERATIONS: tuple[str, ...] = ("migration-up",)

# 核验结果与消费点词表。消费点词表自契约 v2.6 起偏离 controlled 分支：增
# first-db-command（首个申报的 DB 命令开始，含只读 preflight 连接）；
# first-side-effect / runtime-start 仅为既有回执保留。
AUTHORIZED_DEV_DB_VERIFICATION_RESULTS: tuple[str, ...] = (
    "blocked",
    "passed",
    "failed",
    "partial",
)
AUTHORIZED_DEV_DB_CONSUMPTION_POINTS: tuple[str, ...] = (
    "preflight-blocked",
    "first-db-command",
    "first-side-effect",
    "runtime-start",
)

# 契约 v2.6 统一消费点：首个申报的 DB 命令开始（含只读 preflight 连接）。
AUTHORIZED_DEV_DB_FIRST_DB_COMMAND_POINT: str = "first-db-command"

# 已消费词表（package_consumed 必须为 true）：first-db-command 为 v2.6 统一消费点，
# first-side-effect / runtime-start 仅为既有回执保留（判定不变）。
AUTHORIZED_DEV_DB_CONSUMED_POINTS: tuple[str, ...] = (
    "first-db-command",
    "first-side-effect",
    "runtime-start",
)

# 「已消费、迁移未启动」分支的停止阶段（契约 v2.6）：封闭于迁移启动前。
AUTHORIZED_DEV_DB_PRE_MIGRATION_STOP_STAGES: tuple[str, ...] = (
    "db-identity-check",
    "migration-version-precondition",
    "before-snapshot",
)

# 协议级必填字段集（schema 层全 optional）。在受控核验必填集之上：签发授权标识
# （无通用可复用模式）、精确目标库（cluster/database/environment）、实际应用的
# migration 清单（版本/方向/命令/退出码）。
AUTHORIZED_DEV_DB_VERIFICATION_REQUIRED_FIELDS: tuple[str, ...] = (
    "result",
    "consumption_point",
    "package_authorization",
    "target_db",
    "applied_migrations",
    "resources",
    "commands",
    "effects",
    "observations",
    "findings",
    "evidence_hashes",
    "limits",
    "protected_surfaces",
)

# 形态约束：list 字段（含可选的 deviations）与 object 字段（cleanup 可选——
# dev 共享应用库非可弃置资源，本无清理面）。
_AUTHORIZED_DEV_DB_LIST_FIELDS: tuple[str, ...] = (
    "applied_migrations",
    "resources",
    "commands",
    "effects",
    "observations",
    "findings",
    "evidence_hashes",
    "protected_surfaces",
    "deviations",
)
_AUTHORIZED_DEV_DB_OBJECT_FIELDS: tuple[str, ...] = ("target_db", "limits", "cleanup")

# 命令/效果文本中的破坏性与越权 token（命中即 fail closed；DOWN/回滚/清库/重置/
# 删数据/DDL/commit/push/archive/spec-sync/apply 均不在可授予集合内）。
_AUTHORIZED_DEV_DB_DENIED_TEXT_TOKENS: tuple[str, ...] = (
    "down",
    "drop",
    "truncate",
    "reset",
    "delete",
    "rollback",
    "ddl",
    "alter",
    "commit",
    "push",
    "archive",
    "spec-sync",
    "apply",
)


def authorized_dev_db_verification_branch_engaged(ret: dict[str, Any]) -> bool:
    """回执是否触发 authorized-dev-db-verification 协议分支。

    触发条件（任一成立即触发）：

    - 携带 ``authorized_dev_db_verification`` 键（含显式 ``null``）；
    - ``execution_mode`` 声明为 ``authorized-dev-db-verification``；
    - ``executor_protocol_version`` 为 ``authorized-dev-db-verification/1``。

    未触发的回执（legacy / controlled-verification）零新增要求；触发后台账缺失、
    null 或非 object 均 fail-closed，不得降级为 legacy 通过。
    """
    return (
        "authorized_dev_db_verification" in ret
        or ret.get("execution_mode") == AUTHORIZED_DEV_DB_VERIFICATION_MODE
        or ret.get("executor_protocol_version")
        == AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION
    )


def _authorized_dev_db_target_db_violations(
    cv: dict[str, Any], violations: list[str]
) -> None:
    """目标库必须精确等于 postgres-shared / lnkcre_dev / dev——缺一即违约。"""
    td = cv.get("target_db")
    if not isinstance(td, dict):
        return  # 形态由 _AUTHORIZED_DEV_DB_OBJECT_FIELDS 段负责
    for key, expected in (
        ("cluster", AUTHORIZED_DEV_DB_CLUSTER),
        ("database", AUTHORIZED_DEV_DB_NAME),
        ("environment", AUTHORIZED_DEV_DB_ENVIRONMENT),
    ):
        actual = td.get(key)
        if actual != expected:
            violations.append(
                f"authorized_dev_db_verification.target_db.{key}: 实际 {actual!r}，"
                f"唯一授权值 {expected!r}（dev 共享应用库窄授权，偏差即 fail closed）"
            )


def _authorized_dev_db_migration_violations(
    cv: dict[str, Any], violations: list[str], consumed: bool
) -> None:
    """实际应用的 migration 必须逐字等于 000352 + up；DOWN/其他版本即违约。"""
    migrations = cv.get("applied_migrations")
    if not isinstance(migrations, list):
        return
    for i, item in enumerate(migrations):
        if not isinstance(item, dict):
            violations.append(
                f"authorized_dev_db_verification.applied_migrations[{i}]: 非 object 形态"
            )
            continue
        version = item.get("version")
        if version != AUTHORIZED_DEV_DB_MIGRATION_VERSION:
            violations.append(
                f"authorized_dev_db_verification.applied_migrations[{i}].version: "
                f"实际 {version!r}，唯一授权 migration 为 "
                f"{AUTHORIZED_DEV_DB_MIGRATION_VERSION!r}"
            )
        direction = item.get("direction")
        if direction != AUTHORIZED_DEV_DB_MIGRATION_DIRECTION:
            violations.append(
                f"authorized_dev_db_verification.applied_migrations[{i}].direction: "
                f"实际 {direction!r}，只允许 {AUTHORIZED_DEV_DB_MIGRATION_DIRECTION!r}"
                "（DOWN/回滚 fail closed）"
            )
        identity = item.get("identity")
        if not isinstance(identity, str) or not identity.strip():
            violations.append(
                f"authorized_dev_db_verification.applied_migrations[{i}].identity: "
                "缺失或为空（migration 须绑定执行身份）"
            )
        if "exit_code" not in item:
            violations.append(
                f"authorized_dev_db_verification.applied_migrations[{i}].exit_code: "
                "缺失（须为整数或 null，如实登记命令退出码）"
            )
    if consumed and not migrations:
        violations.append(
            "authorized_dev_db_verification.applied_migrations: 已消费回执必须登记"
            f"实际应用的 migration（{AUTHORIZED_DEV_DB_MIGRATION_VERSION}/up）"
        )


def _authorized_dev_db_resource_violations(
    cv: dict[str, Any], violations: list[str]
) -> None:
    """资源必须精确归属唯一授权写面，且不得伪称可弃置/隔离。"""
    resources = cv.get("resources")
    if not isinstance(resources, list):
        return
    declared_canonical = any(
        isinstance(item, dict) and item.get("resource_id") == AUTHORIZED_DEV_DB_RESOURCE_ID
        for item in resources
    )
    if not declared_canonical:
        violations.append(
            "authorized_dev_db_verification.resources: 须登记唯一授权写面 "
            f"{AUTHORIZED_DEV_DB_RESOURCE_ID!r}（空清单或缺失该资源时效果不可归因）"
        )
    for i, item in enumerate(resources):
        if not isinstance(item, dict):
            violations.append(
                f"authorized_dev_db_verification.resources[{i}]: 非 object 形态"
            )
            continue
        rid = item.get("resource_id")
        if rid != AUTHORIZED_DEV_DB_RESOURCE_ID:
            violations.append(
                f"authorized_dev_db_verification.resources[{i}].resource_id: "
                f"必须精确为 {AUTHORIZED_DEV_DB_RESOURCE_ID!r}（唯一授权写面），"
                f"实际 {rid!r}"
            )
        identity = item.get("identity")
        if not isinstance(identity, str) or not identity.strip():
            violations.append(
                f"authorized_dev_db_verification.resources[{i}].identity: "
                "缺失或为空（须记录精确共享实例/库名/连接身份）"
            )
        for flag in ("isolated", "disposable"):
            if item.get(flag) is True:
                violations.append(
                    f"authorized_dev_db_verification.resources[{i}].{flag}: "
                    "dev 共享应用库不是可弃置/隔离资源，不得声明为 true"
                )


def _authorized_dev_db_command_violations(
    cv: dict[str, Any], violations: list[str]
) -> None:
    """命令须携带 command/identity/exit_code，且不得含破坏性/越权 token。"""
    commands = cv.get("commands")
    if not isinstance(commands, list):
        return
    for i, item in enumerate(commands):
        if not isinstance(item, dict):
            violations.append(
                f"authorized_dev_db_verification.commands[{i}]: 非 object 形态"
            )
            continue
        command = item.get("command")
        if not isinstance(command, str) or not command.strip():
            violations.append(
                f"authorized_dev_db_verification.commands[{i}].command: 缺失或为空"
            )
        else:
            lowered = command.lower()
            for token in _AUTHORIZED_DEV_DB_DENIED_TEXT_TOKENS:
                if token in lowered:
                    violations.append(
                        f"authorized_dev_db_verification.commands[{i}].command: "
                        f"含不可授权 token {token!r}（DOWN/reset/drop/truncate/delete/"
                        "commit/push/archive/spec-sync/apply 等一律 fail closed）"
                    )
                    break
        identity = item.get("identity")
        if not isinstance(identity, str) or not identity.strip():
            violations.append(
                f"authorized_dev_db_verification.commands[{i}].identity: 缺失或为空"
            )
        if "exit_code" not in item:
            violations.append(
                f"authorized_dev_db_verification.commands[{i}].exit_code: "
                "缺失（须为整数或 null）"
            )
        elif isinstance(item["exit_code"], bool) or not isinstance(
            item["exit_code"], (int, type(None))
        ):
            violations.append(
                f"authorized_dev_db_verification.commands[{i}].exit_code: "
                f"非 integer/null 形态 {item['exit_code']!r}"
            )


def _authorized_dev_db_within_target(target: str) -> bool:
    return target == AUTHORIZED_DEV_DB_RESOURCE_ID or target.startswith(
        AUTHORIZED_DEV_DB_RESOURCE_ID + "."
    ) or target.startswith(AUTHORIZED_DEV_DB_RESOURCE_ID + "/")


def _authorized_dev_db_effect_violations(
    cv: dict[str, Any], violations: list[str]
) -> None:
    """效果必须是精确枚举（migration-up）且落在授权开发库内。"""
    effects = cv.get("effects")
    if not isinstance(effects, list):
        return
    for i, item in enumerate(effects):
        if not isinstance(item, dict):
            violations.append(
                f"authorized_dev_db_verification.effects[{i}]: 非 object 形态"
            )
            continue
        operation = item.get("operation")
        if operation not in AUTHORIZED_DEV_DB_EFFECT_OPERATIONS:
            violations.append(
                f"authorized_dev_db_verification.effects[{i}].operation: "
                f"{operation!r} 不在许可效果枚举 "
                f"{list(AUTHORIZED_DEV_DB_EFFECT_OPERATIONS)}（仅应用既有 migration "
                "的 UP 方向；DOWN/reset/drop/truncate/delete 等一律拒绝）"
            )
        target = item.get("target")
        if not isinstance(target, str) or not target.strip():
            violations.append(
                f"authorized_dev_db_verification.effects[{i}].target: "
                "缺失或非字符串（无界效果不可授权）"
            )
        elif target.strip().lower() in _EFFECT_WILDCARD_TARGETS:
            violations.append(
                f"authorized_dev_db_verification.effects[{i}].target: "
                f"wildcard/无界 target {target!r} 被拒绝"
            )
        elif not _authorized_dev_db_within_target(target.strip()):
            violations.append(
                f"authorized_dev_db_verification.effects[{i}].target: "
                f"target {target!r} 不在授权开发库 {AUTHORIZED_DEV_DB_RESOURCE_ID!r} 内"
                "（效果必须落在唯一授权写面上）"
            )
        rid = item.get("resource_id")
        if rid != AUTHORIZED_DEV_DB_RESOURCE_ID:
            violations.append(
                f"authorized_dev_db_verification.effects[{i}].resource_id: "
                f"必须精确为 {AUTHORIZED_DEV_DB_RESOURCE_ID!r}，实际 {rid!r}"
            )
        identity = item.get("identity")
        if not isinstance(identity, str) or not identity.strip():
            violations.append(
                f"authorized_dev_db_verification.effects[{i}].identity: 缺失或为空"
            )


def _authorized_dev_db_observation_violations(
    cv: dict[str, Any], violations: list[str], point: Any,
    require_migration_phases: bool = True,
) -> None:
    """观测须覆盖 migration 前后（before/after），且归属授权库。

    ``require_migration_phases=False`` 用于「已消费、迁移未启动」分支（契约
    v2.6）：迁移未启动即不存在 after 观测，before 按实际取得如实保留。
    """
    observations = cv.get("observations")
    if not isinstance(observations, list):
        return
    phases: set[str] = set()
    for i, item in enumerate(observations):
        if not isinstance(item, dict):
            violations.append(
                f"authorized_dev_db_verification.observations[{i}]: 非 object 形态"
            )
            continue
        phase = item.get("phase")
        if phase is not None:
            phases.add(phase)
        rid = item.get("resource_id")
        if rid is not None and rid != AUTHORIZED_DEV_DB_RESOURCE_ID:
            violations.append(
                f"authorized_dev_db_verification.observations[{i}].resource_id: "
                f"必须精确为 {AUTHORIZED_DEV_DB_RESOURCE_ID!r}，实际 {rid!r}"
            )
    if require_migration_phases and point != "preflight-blocked":
        for phase in ("before", "after"):
            if phase not in phases:
                violations.append(
                    f"authorized_dev_db_verification.observations: 缺少 {phase!r} "
                    "取证（migration 前后 schema 版本/迁移台账观测必填）"
                )


def _authorized_dev_db_cleanup_violations(
    cv: dict[str, Any], violations: list[str]
) -> None:
    """dev 共享应用库非可弃置资源：cleanup 只允许 not-required，动作不得含破坏 token。"""
    cleanup = cv.get("cleanup")
    if not isinstance(cleanup, dict):
        return
    status = cleanup.get("status")
    if status is not None and status != "not-required":
        violations.append(
            f"authorized_dev_db_verification.cleanup.status: 实际 {status!r}，"
            "dev 共享应用库不是可弃置资源（不清库、不重置），只允许 'not-required'"
        )
    actions = cleanup.get("actions")
    if isinstance(actions, list):
        for i, action in enumerate(actions):
            if not isinstance(action, dict):
                continue
            text = str(action.get("action", ""))
            lowered = text.lower()
            for token in _AUTHORIZED_DEV_DB_DENIED_TEXT_TOKENS:
                if token in lowered:
                    violations.append(
                        f"authorized_dev_db_verification.cleanup.actions[{i}]: "
                        f"含不可授权 token {token!r}（对共享开发库的清理性破坏动作 fail closed）"
                    )
                    break


def _authorized_dev_db_claim_violations(
    ret: dict[str, Any], violations: list[str]
) -> None:
    """本模式禁止伪造 implementation/archive/push 声明（与 controlled 同口径）。"""
    if ret.get("pushed") is True:
        violations.append("pushed: authorized-dev-db-verification 回执不得声明 push")
    archive_commit = ret.get("archive_commit")
    if isinstance(archive_commit, str) and _ARCHIVE_COMMIT_SHA_RE.match(
        archive_commit.strip()
    ):
        violations.append(
            "archive_commit: authorized-dev-db-verification 回执不得携带归档提交声明"
        )
    changes = ret.get("changes")
    if changes is None:
        return
    if not isinstance(changes, list):
        violations.append(
            "changes: authorized-dev-db-verification 回执的 changes 须为空列表 []"
        )
        return
    if changes:
        violations.append(
            "changes: authorized-dev-db-verification 回执不得携带 change 执行条目（须为 []）"
        )
    for i, item in enumerate(changes):
        if not isinstance(item, dict):
            continue
        for key in ("feature_commit", "feature_commits", "archive_commit", "phase_record"):
            if item.get(key) is not None:
                violations.append(
                    f"changes[{i}].{key}: authorized-dev-db-verification 回执不得携带"
                    "实施/归档阶段声明"
                )


def _authorized_dev_db_pre_migration_stop_violations(
    cv: dict[str, Any], violations: list[str], point: Any, result: Any
) -> None:
    """「已消费、迁移未启动」分支（契约 v2.6）的协议级跨字段校验。

    分支成立条件（合取）：``consumption_point=first-db-command``、
    ``package_consumed=true``（由消费点一致性检查承担）、``stop_stage`` 在
    封闭词表内、``result`` 仅 blocked/failed、``applied_migrations`` 与
    ``effects`` 为空、无 after 取证、存在带 ``unit`` 的失败核验单元且其
    ``evidence_hashes`` 含同 ``unit`` 条目；before 取证按实际取得如实保留。
    迁移启动后的事实不得放入本分支。
    """
    if point != AUTHORIZED_DEV_DB_FIRST_DB_COMMAND_POINT:
        violations.append(
            "authorized_dev_db_verification.stop_stage: 仅适用于 consumption_point="
            f"{AUTHORIZED_DEV_DB_FIRST_DB_COMMAND_POINT!r} 的已消费回执，实际 {point!r}"
            "（preflight-blocked 为未消费；旧词表 first-side-effect / runtime-start "
            "不得声明迁移前停止）"
        )
    stage = cv.get("stop_stage")
    if stage not in AUTHORIZED_DEV_DB_PRE_MIGRATION_STOP_STAGES:
        violations.append(
            "authorized_dev_db_verification.stop_stage: 野值 "
            f"{stage!r}（不在词表 {list(AUTHORIZED_DEV_DB_PRE_MIGRATION_STOP_STAGES)}；"
            "迁移已启动或之后的阶段不得放入本分支）"
        )
    if result not in ("blocked", "failed"):
        violations.append(
            "authorized_dev_db_verification.result: 已消费、迁移未启动分支只能为 "
            f"'blocked' 或 'failed'，实际 {result!r}"
        )
    migrations = cv.get("applied_migrations")
    if isinstance(migrations, list) and migrations:
        violations.append(
            "authorized_dev_db_verification.applied_migrations: 已消费、迁移未启动分支"
            f"不得登记任何 migration（实际 {len(migrations)} 条；迁移已启动须按"
            "已消费迁移分支登记）"
        )
    effects = cv.get("effects")
    if isinstance(effects, list) and effects:
        violations.append(
            "authorized_dev_db_verification.effects: 已消费、迁移未启动分支不得记录"
            f"任何迁移效果（实际 {len(effects)} 条）"
        )
    observations = cv.get("observations")
    if isinstance(observations, list):
        for i, item in enumerate(observations):
            if isinstance(item, dict) and item.get("phase") == "after":
                violations.append(
                    f"authorized_dev_db_verification.observations[{i}]: 已消费、迁移未启动"
                    "分支不得携带 'after' 取证（迁移未启动，不存在 after 观测）"
                )
    commands = cv.get("commands")
    hashes = cv.get("evidence_hashes")
    command_items = commands if isinstance(commands, list) else []
    hash_items = hashes if isinstance(hashes, list) else []
    for i, item in enumerate(command_items):
        command = item.get("command") if isinstance(item, dict) else None
        if isinstance(command, str) and re.search(r"\b(?:dbops\s+migrate|alembic\s+upgrade)\b", command):
            violations.append(
                f"authorized_dev_db_verification.commands[{i}].command: "
                "迁移命令已登记，不得放入已消费、迁移未启动分支"
            )
    failed = []
    for i, item in enumerate(command_items):
        if not isinstance(item, dict):
            continue
        exit_code = item.get("exit_code")
        verification_result = item.get("verification_result")
        reason = item.get("failure_reason")
        has_reason = isinstance(reason, str) and bool(reason.strip())
        if "verification_result" in item or "failure_reason" in item:
            valid_failure = verification_result == "failed" and has_reason
            valid_pass = verification_result == "passed" and "failure_reason" not in item
            if not (valid_failure or valid_pass):
                violations.append(
                    f"authorized_dev_db_verification.commands[{i}]: "
                    "核验失败须登记 verification_result=failed 及非空 failure_reason"
                )
        if type(exit_code) is int and (
            exit_code != 0 or (verification_result == "failed" and has_reason)
        ):
            failed.append((i, item))
    if not failed:
        violations.append(
            "authorized_dev_db_verification.commands: 已消费、迁移未启动分支缺少失败证据"
            "（须登记客户端非零退出或显式核验失败及原因）"
        )
    for i, item in failed:
        unit = item.get("unit")
        if not isinstance(unit, str) or not unit.strip():
            violations.append(
                f"authorized_dev_db_verification.commands[{i}].unit: 失败单元须登记"
                "证据单元标识 unit（失败证据须与失败单元绑定）"
            )
        elif not any(
            isinstance(h, dict)
            and h.get("unit") == unit
            and h.get("algorithm") in ("sha256", "sha512")
            and isinstance(h.get("value"), str)
            and h["value"].strip()
            for h in hash_items
        ):
            violations.append(
                "authorized_dev_db_verification.evidence_hashes: 缺少失败单元 "
                f"{unit!r} 的证据哈希（失败证据须与失败单元绑定）"
            )


def authorized_dev_db_verification_return_violations(ret: dict[str, Any]) -> list[str]:
    """对一件回执做 authorized-dev-db-verification 分支的协议级跨字段校验。

    与 :func:`controlled_verification_return_violations` 完全隔离：本分支由
    authorized-dev-db 专属信号触发，controlled/legacy 回执零新增要求；反向亦然
    （本分支信号不触发 controlled 分支）。本分支不套用 controlled 的
    disposable/隔离判据——目标库是 postgres-shared 上的 dev 共享应用库，授权面
    收窄为：精确库标识 + 唯一 migration（000352/up）+ 签发授权标识 + 效果精确
    枚举且落在授权库内。无签发授权（package_authorization）即无本模式——不得
    把它当通用共享库写入模板复用。只读输入，返回确定性顺序的 violations。
    """
    violations: list[str] = []
    cv = ret.get("authorized_dev_db_verification")
    if cv is None:
        if not authorized_dev_db_verification_branch_engaged(ret):
            return violations  # 非 authorized-dev-db 回执：零新增要求
        if "authorized_dev_db_verification" in ret:
            return [
                "authorized_dev_db_verification: null 形态（台账缺失，"
                "不得降级为 legacy 通过）"
            ]
        return [
            "authorized_dev_db_verification: 缺失（回执已声明 authorized-dev-db-verification "
            "模式或协议版本，不得省略台账降级为 legacy 通过）"
        ]

    if not isinstance(cv, dict):
        return ["authorized_dev_db_verification: 非 object 形态"]

    mode = ret.get("execution_mode")
    if mode is not None and mode != AUTHORIZED_DEV_DB_VERIFICATION_MODE:
        violations.append(
            f"execution_mode: 授权开发库核验回执声明为 {mode!r}，"
            "与 authorized_dev_db_verification 台账不一致"
        )

    # 协议版本：固定值，缺失/非字符串/其他值均 fail closed。
    version = ret.get("executor_protocol_version")
    if version is None:
        violations.append(
            "executor_protocol_version: 缺失（authorized-dev-db-verification 分支必填，"
            f"固定为 {AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION!r}）"
        )
    elif not isinstance(version, str) or not version.strip():
        violations.append(f"executor_protocol_version: 非字符串形态 {version!r}")
    elif version != AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION:
        violations.append(
            f"executor_protocol_version: {version!r} 不是本分支固定协议版本 "
            f"{AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION!r}（fail closed，"
            "不落回 controlled-verification 或任何默认分支）"
        )

    # 签发授权标识：本模式的窄授权凭证，缺失/为空即无授权（不可复用为通用模式）。
    authorization = cv.get("package_authorization")
    if not isinstance(authorization, str) or not authorization.strip():
        violations.append(
            "authorized_dev_db_verification.package_authorization: 缺失或为空"
            "（本模式凭签发包授权生效，无授权标识即无 authorized-dev-db-verification，"
            "不得作为可复用的共享库写入模板）"
        )

    # 必填字段集与形态（schema 层 optional，协议层条件必填；值为 null 同样不合规）。
    for field in AUTHORIZED_DEV_DB_VERIFICATION_REQUIRED_FIELDS:
        if field not in cv:
            violations.append(
                f"authorized_dev_db_verification.{field}: 缺失"
                "（authorized-dev-db 模式必填）"
            )
    for field in _AUTHORIZED_DEV_DB_LIST_FIELDS:
        if field in cv and not isinstance(cv[field], list):
            violations.append(
                f"authorized_dev_db_verification.{field}: "
                f"非 list 形态 {type(cv[field]).__name__}"
            )
    for field in _AUTHORIZED_DEV_DB_OBJECT_FIELDS:
        if field in cv and not isinstance(cv[field], dict):
            violations.append(
                f"authorized_dev_db_verification.{field}: "
                f"非 object 形态 {type(cv[field]).__name__}"
            )

    result = cv.get("result")
    if result is not None and result not in AUTHORIZED_DEV_DB_VERIFICATION_RESULTS:
        violations.append(
            f"authorized_dev_db_verification.result: 野值 {result!r}（不在词表 "
            f"{list(AUTHORIZED_DEV_DB_VERIFICATION_RESULTS)}）"
        )

    # 消费点与一次性消费窗口（契约 v2.6 统一：首个申报的 DB 命令开始，含只读
    # preflight 连接；旧词表 first-side-effect / runtime-start 仅为既有回执保留）。
    point = cv.get("consumption_point")
    if point not in AUTHORIZED_DEV_DB_CONSUMPTION_POINTS:
        violations.append(
            f"authorized_dev_db_verification.consumption_point: 野值 {point!r}"
            f"（不在词表 {list(AUTHORIZED_DEV_DB_CONSUMPTION_POINTS)}）"
        )
    stopped = "stop_stage" in cv and point == AUTHORIZED_DEV_DB_FIRST_DB_COMMAND_POINT
    consumed = ret.get("package_consumed")
    if consumed is None:
        violations.append(
            "package_consumed: 缺失（authorized-dev-db-verification 回执必填消费窗口状态）"
        )
    elif point == "preflight-blocked" and consumed is not False:
        violations.append(
            "package_consumed: preflight-blocked 必须为 false（阻断发生在首个数据库命令前）"
        )
    elif point in AUTHORIZED_DEV_DB_CONSUMED_POINTS and consumed is not True:
        violations.append(
            f"package_consumed: {point} 后必须为 true（首个数据库命令启动即翻转）"
        )
    if point == "preflight-blocked":
        stage = cv.get("blocking_stage")
        if not isinstance(stage, str) or not stage.strip():
            violations.append(
                "authorized_dev_db_verification.blocking_stage: "
                "preflight-blocked 时缺失或为空"
            )
        if result is not None and result != "blocked":
            violations.append(
                "authorized_dev_db_verification.result: preflight-blocked 时必须为 "
                f"'blocked'，实际 {result!r}"
            )
        effects = cv.get("effects")
        if isinstance(effects, list) and effects:
            violations.append(
                "authorized_dev_db_verification.effects: preflight-blocked（未消费）"
                "不得记录任何副作用"
            )
        migrations = cv.get("applied_migrations")
        if isinstance(migrations, list) and migrations:
            violations.append(
                "authorized_dev_db_verification.applied_migrations: "
                "preflight-blocked（未消费）不得登记已应用 migration"
            )

    _authorized_dev_db_target_db_violations(cv, violations)
    _authorized_dev_db_migration_violations(
        cv, violations, consumed=point in AUTHORIZED_DEV_DB_CONSUMED_POINTS and not stopped
    )
    _authorized_dev_db_resource_violations(cv, violations)
    _authorized_dev_db_command_violations(cv, violations)
    _authorized_dev_db_effect_violations(cv, violations)
    _authorized_dev_db_observation_violations(
        cv, violations, point, require_migration_phases=not stopped
    )
    if "stop_stage" in cv:
        _authorized_dev_db_pre_migration_stop_violations(cv, violations, point, result)
    _authorized_dev_db_cleanup_violations(cv, violations)
    _authorized_dev_db_claim_violations(ret, violations)
    return violations


# ---------------------------------------------------------------------------
# lnkreport-r2-fuse-verification 回执分支（implementation-package
# lnkreport-r2-fuse-executor-support-20270101，维护切片 1：独立协议与严格回执
# 校验；探针草案 §3 A 修订追加 /2 两道准入门形态）。与
# controlled-verification / authorized-dev-db-verification 分支完全
# 隔离、互不覆盖、互不放宽：三个分支各自专属信号互不触发，本分支信号出现时
# 不得落回 legacy 或任何既有分支（fail-closed）。
#
# 分层（与既有两分支一致的契约分层）：JSON schema 声明字段形态与词表枚举
# （result / consumption_point / cleanup.status / residuals.state / effects
# .operation），compat 只做 schema 做不了的协议级语义：冻结面逐字匹配、
# 声明/观测分离且匹配、封闭 argv 结构、规范路径包含、固定数量上限、
# 结果条件与跨字段一致性。compat 不重复 schema 的枚举/形态检查。
#
# 版本与分发（无回退）：``/1`` 为历史回执形态（单门 claim-recorded，校验逻辑
# 保持不变，供既有回执核验）；``/2`` 为本批专用两道门形态（gate1 只读预检 →
# 持久排他占位 → gate2 创建/绑定核验 → 至多一次放行挂载）。分发按
# ``executor_protocol_version`` 精确匹配，既非 /1 也非 /2 的版本只产出单一
# fail-closed 违约，**不落回任一版本的校验**（no dispatch fallback）。
# ---------------------------------------------------------------------------

# /1（历史回执形态）唯一的协议版本。
LNKREPORT_R2_FUSE_VERIFICATION_PROTOCOL_VERSION: str = "lnkreport-r2-fuse-verification/1"

# 本分支声明的 execution_mode（与协议版本必须同时显式出现，见主校验函数）。
LNKREPORT_R2_FUSE_VERIFICATION_MODE: str = "lnkreport-r2-fuse-verification"

# 限定批次：仅此 package_id 可触发本分支（错批次即违约）。
LNKREPORT_R2_FUSE_PACKAGE_ID: str = "lnkreport-r2-v3-fuse-isolation-probe-20270101"

# 专属台账键（顶层，与 controlled/authorized 台账键同级互斥）。
LNKREPORT_R2_FUSE_LEDGER_KEY: str = "lnkreport_r2_fuse_verification"

# 台账内固定的公司标识（顶层无既有 company 字段，company_id 固定在台账）。
LNKREPORT_R2_FUSE_COMPANY_ID: str = "lanlnk"

# 专属证据根（挂载路径与证据文件均限于此根内）。
LNKREPORT_R2_FUSE_EVIDENCE_ROOT: str = (
    "/opt/code/logs/lnkreport-r2-v3-fuse-isolation-probe-20270101-project"
)

# 固定宿主身份：系统既有 fusermount3 助手、FUSE 设备、项目只读路径。
LNKREPORT_R2_FUSE_HELPER_PATH: str = "/usr/bin/fusermount3"
LNKREPORT_R2_FUSE_DEVICE_PATH: str = "/dev/fuse"
LNKREPORT_R2_FUSE_PROJECT_PATH: str = "/opt/code/lnkreport"

# 回执身份绑定：公司 lanlnk 基座下的 lnkreport（现有回执身份字段 product_id）。
LNKREPORT_R2_FUSE_PRODUCT_ID: str = "lnkreport"

# 消费点词表：preflight-blocked（纯只读预检失败，未消费）/ claim-recorded
# （原子排他记录占用执行权，已消费）。**消费点是原子独占 claim，不等价于已
# 观测副作用**——已消费回执允许零效果（claim 后停止/失败同样如实）。词表
# 用 claim-recorded 而非 first-side-effect：claim 与真实动作不可混淆。
LNKREPORT_R2_FUSE_CONSUMPTION_POINTS: tuple[str, ...] = (
    "preflight-blocked",
    "claim-recorded",
)

# 唯一例外效果枚举：一次专属挂载（mount）与至多一次普通卸载（unmount）。
LNKREPORT_R2_FUSE_EFFECT_OPERATIONS: tuple[str, ...] = ("mount", "unmount")

# result=passed 时必须全覆盖且 untouched 的保护面（封闭集合：项目非写资源 +
# 既有受保护面）。
_LNKREPORT_R2_FUSE_REQUIRED_PROTECTED_SURFACES: frozenset[str] = frozenset(
    {
        LNKREPORT_R2_FUSE_PROJECT_PATH,
        "product-code",
        "product-tests",
        "openspec",
        "docs-repo",
    }
)

# 协议级必填字段集（schema 层全 optional，条件由本模块承担）。
LNKREPORT_R2_FUSE_VERIFICATION_REQUIRED_FIELDS: tuple[str, ...] = (
    "result",
    "consumption_point",
    "package_id",
    "company_id",
    "helper",
    "device",
    "evidence_root",
    "resources",
    "commands",
    "effects",
    "observations",
    "cleanup",
    "residuals",
    "findings",
    "evidence_hashes",
    "limits",
    "protected_surfaces",
)

# 冻结资源绑定：resource_id → 精确身份（helper/设备/证据根/项目只读）。键集
# 覆盖两套命名：执行器封闭 envelope 的 resources（helper / device /
# evidence_root——值与冻结面共用）与本分支回执侧别名（fuse-helper /
# fuse-device / fuse-evidence-root / probe-project-readonly）。envelope 的
# helper_identity / device_identity 是观测身份（如 helper-fixture /
# device-fixture），**不进冻结 map**，仅按「声明/观测分离且匹配」校验；
# mount_path / namespace_id / parent_mount_id 值未冻结，同口径校验，其中
# mount_path 须规范落在专属证据根内。
_LNKREPORT_R2_FUSE_FROZEN_RESOURCES: dict[str, str] = {
    "fuse-helper": LNKREPORT_R2_FUSE_HELPER_PATH,
    "helper": LNKREPORT_R2_FUSE_HELPER_PATH,
    "fuse-device": LNKREPORT_R2_FUSE_DEVICE_PATH,
    "device": LNKREPORT_R2_FUSE_DEVICE_PATH,
    "fuse-evidence-root": LNKREPORT_R2_FUSE_EVIDENCE_ROOT,
    "evidence_root": LNKREPORT_R2_FUSE_EVIDENCE_ROOT,
    "probe-project-readonly": LNKREPORT_R2_FUSE_PROJECT_PATH,
}

# 挂载路径资源键（值未冻结，但必须规范落在专属证据根内，且作为
# mount/unmount 效果与助手 argv 操作数的唯一合法目标）。
_LNKREPORT_R2_FUSE_MOUNT_PATH_RESOURCE_IDS: frozenset[str] = frozenset(
    {"mount_path", "fuse-mount-path"}
)

# ---------------------------------------------------------------------------
# /2 两道准入门形态（探针草案 §3 A 裁定，仅本批专用）：/1 冻结面全部沿用，
# 消费点改由 gate1/gate2 + consumption_state 三态表达。
# ---------------------------------------------------------------------------

# /2 唯一的协议版本（本批专用；与 /1 并列登记，分发无回退）。
LNKREPORT_R2_FUSE_V2_PROTOCOL_VERSION: str = "lnkreport-r2-fuse-verification/2"

# /2 台账内固定的协议形态标记（区分两道门与历史单门形态）。
LNKREPORT_R2_FUSE_V2_PROTOCOL_SHAPE: str = "two-gate"

# /2 回执三态（严格区分未消费 / 已消费零挂载 / 已挂载；与 package_consumed
# 联动校验）。
LNKREPORT_R2_FUSE_V2_CONSUMPTION_STATES: tuple[str, ...] = (
    "unconsumed",
    "consumed-zero-mount",
    "mounted",
)

# gate1 / gate2 结果词表（schema 承担形态，此处钉语义）。
LNKREPORT_R2_FUSE_V2_GATE1_RESULTS: tuple[str, ...] = ("passed", "blocked")
LNKREPORT_R2_FUSE_V2_GATE2_RESULTS: tuple[str, ...] = ("passed", "blocked", "failed")

# /2 协议级必填字段集（schema 层全 optional，条件由本模块承担）。gate1 /
# consumption_state / protocol_shape 无条件必填；placeholder / gate2 的
# 存在性由 gate1 结果条件判定（gate1 通过 → 必须携带；被拒 → 必须缺失）。
LNKREPORT_R2_FUSE_V2_REQUIRED_FIELDS: tuple[str, ...] = (
    "result",
    "protocol_shape",
    "consumption_state",
    "gate1",
    "package_id",
    "company_id",
    "helper",
    "device",
    "evidence_root",
    "resources",
    "commands",
    "effects",
    "observations",
    "cleanup",
    "residuals",
    "findings",
    "evidence_hashes",
    "limits",
    "protected_surfaces",
)


def lnkreport_r2_fuse_verification_branch_engaged(ret: dict[str, Any]) -> bool:
    """回执是否触发 lnkreport-r2-fuse-verification 协议分支。

    触发条件（任一成立即触发，缺一不可降级）：

    - 携带 ``lnkreport_r2_fuse_verification`` 键（含显式 ``null``）；
    - ``execution_mode`` 声明为 ``lnkreport-r2-fuse-verification``；
    - ``executor_protocol_version`` 以 ``lnkreport-r2-fuse-verification/``
      为前缀（含 ``/2`` 等未支持版本——版本前缀出现即不得降级为 legacy，
      只能 fail closed）；
    - ``package_ref`` 等于限定批次 package_id（包 ID 信号同样不得降级）。

    未触发的回执（legacy / controlled / authorized-dev-db）零新增要求；触发后
    台账缺失、null 或非 object 均 fail-closed，不得降级为 legacy 通过。本分支
    专属信号不触发 controlled / authorized 分支（反向亦然）。
    """
    version = ret.get("executor_protocol_version")
    return (
        LNKREPORT_R2_FUSE_LEDGER_KEY in ret
        or ret.get("execution_mode") == LNKREPORT_R2_FUSE_VERIFICATION_MODE
        or (
            isinstance(version, str)
            and version.startswith(LNKREPORT_R2_FUSE_VERIFICATION_MODE + "/")
        )
        or ret.get("package_ref") == LNKREPORT_R2_FUSE_PACKAGE_ID
    )


def _fuse_within_evidence_root(path: Any) -> bool:
    """规范路径包含判定：非空、证据根直下子路径、无 //、不以 / 结尾、
    无 NUL、无 ``.``/``..`` 路径段（防 ``mnt/../../other`` 越界逃逸）。"""
    if not isinstance(path, str) or "\x00" in path:
        return False
    prefix = LNKREPORT_R2_FUSE_EVIDENCE_ROOT + "/"
    if not path.startswith(prefix) or path.endswith("/") or "//" in path:
        return False
    segments = path[len(prefix):].split("/")
    return bool(segments) and all(
        segment not in ("", ".", "..") for segment in segments
    )


def _fuse_resource_ids(fv: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    resources = fv.get("resources")
    if isinstance(resources, list):
        for item in resources:
            if isinstance(item, dict) and isinstance(item.get("resource_id"), str):
                ids.add(item["resource_id"])
    return ids


def _fuse_resource_violations(fv: dict[str, Any], violations: list[str]) -> None:
    """资源：声明与观测分离且必须逐字匹配；冻结身份逐字等于冻结值。

    每个资源条目须同时携带 ``identity``（声明）与 ``observed_identity``（实测
    观测）且一致——未冻结的宿主路径/身份（namespace、parent_mount 等）按此
    口径治理。冻结 resource_id 的 identity 必须逐字等于冻结值；mount_path 类
    资源必须规范落在专属证据根内。
    """
    resources = fv.get("resources")
    if not isinstance(resources, list):
        return
    for i, item in enumerate(resources):
        if not isinstance(item, dict):
            continue  # 形态由 schema 承担
        rid = item.get("resource_id")
        if not isinstance(rid, str) or not rid.strip():
            violations.append(
                f"lnkreport_r2_fuse_verification.resources[{i}].resource_id: "
                "缺失或为空"
            )
            continue
        identity = item.get("identity")
        observed = item.get("observed_identity")
        if not isinstance(identity, str) or not identity.strip():
            violations.append(
                f"lnkreport_r2_fuse_verification.resources[{i}].identity: "
                "缺失或为空（声明身份必填）"
            )
        elif rid in _LNKREPORT_R2_FUSE_FROZEN_RESOURCES and identity != _LNKREPORT_R2_FUSE_FROZEN_RESOURCES[rid]:
            violations.append(
                f"lnkreport_r2_fuse_verification.resources[{i}]: 冻结资源 "
                f"{rid!r} 身份必须逐字为 "
                f"{_LNKREPORT_R2_FUSE_FROZEN_RESOURCES[rid]!r}，实际 {identity!r}"
            )
        elif rid in _LNKREPORT_R2_FUSE_MOUNT_PATH_RESOURCE_IDS and not _fuse_within_evidence_root(identity):
            violations.append(
                f"lnkreport_r2_fuse_verification.resources[{i}]: 挂载路径 "
                f"{identity!r} 未规范落在专属证据根 "
                f"{LNKREPORT_R2_FUSE_EVIDENCE_ROOT!r} 内"
            )
        if not isinstance(observed, str) or not observed.strip():
            violations.append(
                f"lnkreport_r2_fuse_verification.resources[{i}].observed_identity: "
                "缺失或为空（宿主身份未冻结，声明与观测分离，观测必填）"
            )
        elif isinstance(identity, str) and identity.strip() and observed != identity:
            violations.append(
                f"lnkreport_r2_fuse_verification.resources[{i}]: 声明身份 "
                f"{identity!r} 与观测身份 {observed!r} 不一致（未证即不得作"
                "已核验）"
            )


def _fuse_mount_identities(fv: dict[str, Any]) -> set[str]:
    """已声明挂载路径资源的 identity 集合（mount/unmount 效果与助手 argv
    操作数的唯一合法目标）。"""
    identities: set[str] = set()
    resources = fv.get("resources")
    if isinstance(resources, list):
        for item in resources:
            if (
                isinstance(item, dict)
                and item.get("resource_id") in _LNKREPORT_R2_FUSE_MOUNT_PATH_RESOURCE_IDS
                and isinstance(item.get("identity"), str)
            ):
                identities.add(item["identity"])
    return identities


def _fuse_command_violations(fv: dict[str, Any], violations: list[str]) -> None:
    """命令为封闭 argv 结构（不做自由文本黑名单）。

    每条命令：``argv``（非空字符串列表，argv[0] 绝对路径）、``role``（封闭
    角色：host-lead / probe）、``identity``（执行身份）、``exit_code``
    （integer 或 null）。助手调用以 argv[0] 识别：必须逐字为固定
    ``/usr/bin/fusermount3``，**argv 恰为批准形状**——``[helper, mount]`` 或
    ``[helper, "-u", mount]``，操作数必须等于已声明挂载路径资源的 identity
    （不是仅落在证据根内的任意路径），且**只接受 host-lead 角色**（probe 角色
    不得调用助手）——sudo/allow_other/lazy/force 等不在批准形状内即天然拒绝。
    """
    commands = fv.get("commands")
    if not isinstance(commands, list):
        return
    mount_identities = _fuse_mount_identities(fv)
    for i, item in enumerate(commands):
        if not isinstance(item, dict):
            continue
        argv = item.get("argv")
        if (
            not isinstance(argv, list)
            or not argv
            or not all(isinstance(t, str) and t for t in argv)
        ):
            violations.append(
                f"lnkreport_r2_fuse_verification.commands[{i}].argv: "
                "缺失或非非空字符串列表（封闭 argv 结构必填）"
            )
        elif not argv[0].startswith("/"):
            violations.append(
                f"lnkreport_r2_fuse_verification.commands[{i}].argv[0]: "
                f"必须为绝对路径（规范命令），实际 {argv[0]!r}"
            )
        elif "fusermount" in argv[0] and argv[0] != LNKREPORT_R2_FUSE_HELPER_PATH:
            violations.append(
                f"lnkreport_r2_fuse_verification.commands[{i}].argv[0]: "
                f"助手必须使用固定路径 {LNKREPORT_R2_FUSE_HELPER_PATH!r}，"
                f"实际 {argv[0]!r}"
            )
        elif argv[0] == LNKREPORT_R2_FUSE_HELPER_PATH:
            if item.get("role") == "probe":
                violations.append(
                    f"lnkreport_r2_fuse_verification.commands[{i}]: probe 角色"
                    "不得调用挂载助手（helper 仅限 host-lead）"
                )
            approved = (
                (len(argv) == 2 and argv[1] in mount_identities)
                or (
                    len(argv) == 3
                    and argv[1] == "-u"
                    and argv[2] in mount_identities
                )
            )
            if not approved:
                violations.append(
                    f"lnkreport_r2_fuse_verification.commands[{i}].argv: "
                    "助手 argv 恰为批准形状 [helper, mount] 或 "
                    "[helper, '-u', mount]，且操作数等于已声明挂载路径资源"
                    f"的 identity（mount 资源 {sorted(mount_identities)!r}），"
                    f"实际 {argv!r}"
                )
            elif not _fuse_within_evidence_root(
                argv[1] if len(argv) == 2 else argv[2]
            ):
                violations.append(
                    f"lnkreport_r2_fuse_verification.commands[{i}].argv: "
                    "助手操作数必须规范落在专属证据根内"
                )
        role = item.get("role")
        if role not in ("host-lead", "probe"):
            violations.append(
                f"lnkreport_r2_fuse_verification.commands[{i}].role: "
                f"野值 {role!r}（封闭角色词表 host-lead / probe）"
            )
        if not isinstance(item.get("identity"), str) or not item.get("identity", "").strip():
            violations.append(
                f"lnkreport_r2_fuse_verification.commands[{i}].identity: 缺失或为空"
            )
        exit_code = item.get("exit_code")
        if "exit_code" not in item:
            violations.append(
                f"lnkreport_r2_fuse_verification.commands[{i}].exit_code: "
                "缺失（须为整数或 null，如实登记命令退出码）"
            )
        elif isinstance(exit_code, bool) or not isinstance(exit_code, (int, type(None))):
            violations.append(
                f"lnkreport_r2_fuse_verification.commands[{i}].exit_code: "
                f"非 integer/null 形态 {exit_code!r}"
            )


def _fuse_effect_violations(fv: dict[str, Any], violations: list[str]) -> None:
    """效果：封闭枚举 mount/unmount、目标等于已声明挂载路径资源 identity
    （不是仅落在证据根内的任意路径）、归属已声明资源、固定数量上限（至多
    一次挂载、至多一次普通卸载——分支不变量，与结果无关）。"""
    declared = _fuse_resource_ids(fv)
    mount_identities = _fuse_mount_identities(fv)
    effects = fv.get("effects")
    if not isinstance(effects, list):
        return
    counts: dict[str, int] = {}
    for i, item in enumerate(effects):
        if not isinstance(item, dict):
            continue
        operation = item.get("operation")
        if isinstance(operation, str):
            counts[operation] = counts.get(operation, 0) + 1
            target = item.get("target")
            if operation in LNKREPORT_R2_FUSE_EFFECT_OPERATIONS:
                if not _fuse_within_evidence_root(target):
                    violations.append(
                        f"lnkreport_r2_fuse_verification.effects[{i}].target: "
                        f"挂载路径 {target!r} 未规范落在专属证据根 "
                        f"{LNKREPORT_R2_FUSE_EVIDENCE_ROOT!r} 内"
                    )
                if not isinstance(target, str) or target not in mount_identities:
                    violations.append(
                        f"lnkreport_r2_fuse_verification.effects[{i}].target: "
                        f"目标 {target!r} 不等于任何已声明挂载路径资源的 "
                        f"identity（mount 资源 {sorted(mount_identities)!r}；"
                        "不接受证据根内任意路径）"
                    )
        rid = item.get("resource_id")
        if not isinstance(rid, str) or not rid:
            violations.append(
                f"lnkreport_r2_fuse_verification.effects[{i}].resource_id: "
                "缺失（效果必须归属已声明资源）"
            )
        elif rid not in declared:
            violations.append(
                f"lnkreport_r2_fuse_verification.effects[{i}]: 资源 {rid!r} "
                "未在 resources 声明（效果不可归因到无关资源）"
            )
        elif operation in LNKREPORT_R2_FUSE_EFFECT_OPERATIONS and (
            rid not in _LNKREPORT_R2_FUSE_MOUNT_PATH_RESOURCE_IDS
            or item.get("identity") != item.get("target")
        ):
            violations.append(
                f"lnkreport_r2_fuse_verification.effects[{i}]: 效果须归属声明的挂载路径及其身份"
            )
    if counts.get("mount", 0) > 1:
        violations.append(
            "lnkreport_r2_fuse_verification.effects: 挂载效果至多一次，实际 "
            f"{counts['mount']} 次"
        )
    if counts.get("unmount", 0) > 1:
        violations.append(
            "lnkreport_r2_fuse_verification.effects: 卸载效果至多一次，实际 "
            f"{counts['unmount']} 次"
        )


def _fuse_residual_violations(fv: dict[str, Any], violations: list[str]) -> None:
    """残留须归属已声明资源（state 词表由 schema 承担，显式申报义务由
    result 条件校验承担）。"""
    declared = _fuse_resource_ids(fv)
    residuals = fv.get("residuals")
    if not isinstance(residuals, list):
        return
    for i, item in enumerate(residuals):
        if not isinstance(item, dict):
            continue
        rid = item.get("resource_id")
        if not isinstance(rid, str) or not rid:
            violations.append(
                f"lnkreport_r2_fuse_verification.residuals[{i}].resource_id: "
                "缺失或为空"
            )
        elif rid not in declared:
            violations.append(
                f"lnkreport_r2_fuse_verification.residuals[{i}]: 资源 {rid!r} "
                "未在 resources 声明"
            )


def _fuse_result_violations(fv: dict[str, Any], violations: list[str]) -> None:
    """结果条件（schema 承担词表，本函数承担跨字段一致性）。

    - ``preflight-blocked``（未消费，纯只读预检失败）：result=blocked、**零
      命令**（preflight 不得执行任何命令）、零效果、零残留、
      cleanup=not-required、blocking_stage 必填——R01/R06。
    - ``claim-recorded``（已消费的原子独占 claim，**不等价于已观测副作用**，
      允许零效果如实发射）：证据摘要必填（独立于探针输出）；
      - result=passed 须完整闭环：恰一次 mount + 恰一次 unmount 效果、
        cleanup=succeeded 且携带独立证据引用、零残留、保护面全覆盖
        untouched 且逐条携带独立证据引用、after 观测、证据引用可稽核
        （规范路径落在证据根内）、**probe 角色命令正向通过**（exit_code=0）、
        命令退出码齐全、limits 定量正数——R08；
      - result=failed/blocked：回收未证（failed/partial/unproved）时必须显式
        声明残留（present/unknown）——R02/R03；有挂载效果却 cleanup=
        not-required 即自相矛盾。
    """
    result = fv.get("result")
    point = fv.get("consumption_point")
    cleanup = fv.get("cleanup") if isinstance(fv.get("cleanup"), dict) else {}
    residuals = fv.get("residuals") if isinstance(fv.get("residuals"), list) else []
    effects = fv.get("effects") if isinstance(fv.get("effects"), list) else []
    observations = (
        fv.get("observations") if isinstance(fv.get("observations"), list) else []
    )
    commands = fv.get("commands") if isinstance(fv.get("commands"), list) else []
    hashes = (
        fv.get("evidence_hashes")
        if isinstance(fv.get("evidence_hashes"), list)
        else []
    )
    surfaces = (
        fv.get("protected_surfaces")
        if isinstance(fv.get("protected_surfaces"), list)
        else []
    )
    limits = fv.get("limits") if isinstance(fv.get("limits"), dict) else {}

    if point == "preflight-blocked":
        if result is not None and result != "blocked":
            violations.append(
                "lnkreport_r2_fuse_verification.result: preflight-blocked（未消费）"
                f"时必须为 'blocked'，实际 {result!r}"
            )
        if commands:
            violations.append(
                "lnkreport_r2_fuse_verification.commands: preflight-blocked"
                "（未消费）不得执行任何命令（纯只读预检失败）"
            )
        if effects:
            violations.append(
                "lnkreport_r2_fuse_verification.effects: preflight-blocked"
                "（未消费）不得记录任何挂载副作用"
            )
        if residuals:
            violations.append(
                "lnkreport_r2_fuse_verification.residuals: preflight-blocked"
                "（未消费）不得声明残留（零效果即零残留）"
            )
        if cleanup.get("status") is not None and cleanup.get("status") != "not-required":
            violations.append(
                "lnkreport_r2_fuse_verification.cleanup.status: preflight-blocked"
                "（未消费）只允许 'not-required'"
            )
        stage = fv.get("blocking_stage")
        if not isinstance(stage, str) or not stage.strip():
            violations.append(
                "lnkreport_r2_fuse_verification.blocking_stage: "
                "preflight-blocked 时缺失或为空"
            )
        return

    # 已消费（claim-recorded）：原子独占 claim，不等价于已观测副作用。
    if not hashes:
        violations.append(
            "lnkreport_r2_fuse_verification.evidence_hashes: 已消费回执必须登记"
            "证据摘要（含独立于探针输出的失败/回收证据）"
        )

    cleanup_status = cleanup.get("status")
    if cleanup_status is None:
        violations.append("lnkreport_r2_fuse_verification.cleanup.status: 已消费回执须登记回收状态")
    if cleanup_status == "succeeded":
        readback = cleanup.get("readback")
        if not isinstance(readback, dict) or readback.get("mount_present") is not False:
            violations.append("lnkreport_r2_fuse_verification.cleanup.readback: 须证明挂载已退场")
    if result == "passed":
        ops = [
            item.get("operation") for item in effects if isinstance(item, dict)
        ]
        if ops.count("mount") != 1 or ops.count("unmount") != 1:
            violations.append(
                "lnkreport_r2_fuse_verification.effects: result=passed 须恰一次 "
                f"mount 且恰一次 unmount（正向探针 + 普通卸载闭环），实际 "
                f"mount×{ops.count('mount')} / unmount×{ops.count('unmount')}"
            )
        if cleanup.get("status") != "succeeded":
            violations.append(
                "lnkreport_r2_fuse_verification.cleanup.status: result=passed "
                f"要求回收完备（succeeded），实际 {cleanup.get('status')!r}"
                "（回收缺证不得宣称通过）"
            )
        if not _fuse_within_evidence_root(cleanup.get("evidence_path")):
            violations.append(
                "lnkreport_r2_fuse_verification.cleanup.evidence_path: "
                "result=passed 的回收记录须携带独立证据引用（规范路径落在"
                "专属证据根内）"
            )
        elif cleanup.get("evidence_path") not in {
            item.get("path")
            for item in hashes
            if isinstance(item, dict) and isinstance(item.get("path"), str)
        }:
            violations.append(
                "lnkreport_r2_fuse_verification.cleanup.evidence_path: "
                "独立证据引用须在 evidence_hashes 登记对应条目"
            )
        if residuals:
            violations.append(
                "lnkreport_r2_fuse_verification.residuals: result=passed 不得"
                f"声明残留（实际 {len(residuals)} 条；有残留即未通过）"
            )
        untouched = {
            item.get("surface")
            for item in surfaces
            if isinstance(item, dict)
            and isinstance(item.get("surface"), str)
            and item.get("comparison") == "untouched"
        }
        missing = sorted(_LNKREPORT_R2_FUSE_REQUIRED_PROTECTED_SURFACES - untouched)
        if missing:
            violations.append(
                "lnkreport_r2_fuse_verification.protected_surfaces: result=passed "
                f"须全覆盖 untouched，缺 {missing}（一条保护面不构成完整证据）"
            )
        registered_paths = {
            item.get("path")
            for item in hashes
            if isinstance(item, dict) and isinstance(item.get("path"), str)
        }
        for i, item in enumerate(surfaces):
            if not isinstance(item, dict) or not _fuse_within_evidence_root(
                item.get("evidence_path")
            ):
                violations.append(
                    f"lnkreport_r2_fuse_verification.protected_surfaces[{i}]: "
                    "result=passed 的每条保护面对照须携带独立证据引用"
                    "（规范路径落在专属证据根内）"
                )
            elif item.get("evidence_path") not in registered_paths:
                violations.append(
                    f"lnkreport_r2_fuse_verification.protected_surfaces[{i}]: "
                    "独立证据引用须在 evidence_hashes 登记对应条目"
                )
        if not any(
            isinstance(item, dict) and item.get("phase") == "after"
            for item in observations
        ):
            violations.append(
                "lnkreport_r2_fuse_verification.observations: result=passed 缺少 "
                "'after' 取证（挂载/进程回读必填）"
            )
        for i, item in enumerate(hashes):
            if not isinstance(item, dict) or not _fuse_within_evidence_root(item.get("path")):
                violations.append(
                    f"lnkreport_r2_fuse_verification.evidence_hashes[{i}].path: "
                    "result=passed 的证据引用必须可稽核（规范路径落在专属证据"
                    "根内）"
                )
        positive_probe = [
            item
            for item in commands
            if isinstance(item, dict)
            and item.get("role") == "probe"
            and item.get("exit_code") == 0
        ]
        if not positive_probe:
            violations.append(
                "lnkreport_r2_fuse_verification.commands: result=passed 须含"
                " probe 角色命令的正向通过（role=probe 且 exit_code=0）"
            )
        null_exit = [
            i for i, item in enumerate(commands)
            if isinstance(item, dict) and item.get("exit_code") is None
        ]
        if null_exit:
            violations.append(
                f"lnkreport_r2_fuse_verification.commands: result=passed 时退出码"
                f"不得为 null（索引 {null_exit}）"
            )
        if not limits:
            violations.append(
                "lnkreport_r2_fuse_verification.limits: result=passed 须登记非空"
                "范围限度（时限/容量上限）"
            )
        else:
            for key, value in limits.items():
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                    violations.append(
                        f"lnkreport_r2_fuse_verification.limits.{key}: "
                        f"须为定量正数，实际 {value!r}"
                    )
    elif result in ("failed", "blocked"):
        if cleanup.get("status") in ("failed", "partial", "unproved", "skipped") and not residuals:
            violations.append(
                "lnkreport_r2_fuse_verification.residuals: 已消费非通过且回收"
                f"未证（cleanup.status={cleanup.get('status')!r}）时必须显式声明"
                "残留/未知（present/unknown）——如实申报合法，静默缺省违约"
            )
        if effects and cleanup.get("status") == "not-required":
            violations.append(
                "lnkreport_r2_fuse_verification.cleanup.status: 已产生挂载效果却"
                "声明 not-required（回收面自相矛盾）"
            )


def _fuse_claim_violations(ret: dict[str, Any], violations: list[str]) -> None:
    """本分支禁止伪造 implementation/archive/push 声明（与既有两分支同口径）。"""
    if ret.get("pushed") is True:
        violations.append(
            "pushed: lnkreport-r2-fuse-verification 回执不得声明 push"
        )
    archive_commit = ret.get("archive_commit")
    if isinstance(archive_commit, str) and _ARCHIVE_COMMIT_SHA_RE.match(
        archive_commit.strip()
    ):
        violations.append(
            "archive_commit: lnkreport-r2-fuse-verification 回执不得携带归档"
            "提交声明"
        )
    for key in ("controlled_verification", "authorized_dev_db_verification", "archive_path",
                "feature_commit", "feature_commits", "open_spec_change_id", "phase_record"):
        if key in ret:
            violations.append(f"{key}: FUSE 回执不得混入既有台账或实施/归档声明")
    if ret.get("target_repo", LNKREPORT_R2_FUSE_PROJECT_PATH) != LNKREPORT_R2_FUSE_PROJECT_PATH:
        violations.append("target_repo: FUSE 回执不得绑定其他项目")
    if ret.get("package_ref", LNKREPORT_R2_FUSE_PACKAGE_ID) != LNKREPORT_R2_FUSE_PACKAGE_ID:
        violations.append("package_ref: FUSE 回执不得绑定其他实施包")
    changes = ret.get("changes")
    if not isinstance(changes, list):
        violations.append(
            "changes: lnkreport-r2-fuse-verification 回执的 changes 须为空列表 []"
        )
        return
    if changes:
        violations.append(
            "changes: lnkreport-r2-fuse-verification 回执不得携带 change 执行"
            "条目（须为 []；不混入既有模式账本或实施/发布声明）"
        )
    for i, item in enumerate(changes):
        if not isinstance(item, dict):
            continue
        for key in ("feature_commit", "feature_commits", "archive_commit", "phase_record"):
            if item.get(key) is not None:
                violations.append(
                    f"changes[{i}].{key}: lnkreport-r2-fuse-verification 回执"
                    "不得携带实施/归档阶段声明"
                )


def lnkreport_r2_fuse_verification_return_violations(
    ret: dict[str, Any],
) -> list[str]:
    """对一件回执做 lnkreport-r2-fuse-verification 分支的协议级跨字段校验。

    与既有两分支完全隔离：本分支由 fuse 专属信号（台账键 / 模式 / 版本前缀 /
    package_ref）触发，legacy / controlled / authorized-dev-db 回执零新增要求；
    反向亦然。台账缺失、null 或非 object 均 fail-closed（含版本前缀命中但
    台账缺失的 /2 信号——版本出现即不得降级 legacy）。

    版本分发（探针草案 §3 A，无回退）：

    - ``executor_protocol_version`` 逐字等于 ``/1`` → 历史（单门）形态校验
      （``_fuse_v1_violations``，逻辑不变，供既有回执核验）；
    - 逐字等于 ``/2`` → 本批两道门形态校验
      （:func:`lnkreport_r2_fuse_v2_verification_return_violations`）；
    - 其余（缺失/交叉/未支持版本）→ 单一 fail-closed 违约，**不落回任一
      版本的校验**（no dispatch fallback）。

    只读输入，返回确定性顺序的 violation 字符串列表。
    """
    if not lnkreport_r2_fuse_verification_branch_engaged(ret):
        return []  # 非 fuse 回执：零新增要求
    fv = ret.get(LNKREPORT_R2_FUSE_LEDGER_KEY)
    if fv is None:
        if LNKREPORT_R2_FUSE_LEDGER_KEY in ret:
            return [
                "lnkreport_r2_fuse_verification: null 形态（台账缺失，"
                "不得降级为 legacy 通过）"
            ]
        return [
            "lnkreport_r2_fuse_verification: 缺失（回执已声明 "
            "lnkreport-r2-fuse-verification 模式或协议版本，不得省略专属台账"
            "降级为 legacy 或既有分支通过）"
        ]

    if not isinstance(fv, dict):
        return ["lnkreport_r2_fuse_verification: 非 object 形态"]

    version = ret.get("executor_protocol_version")
    if version == LNKREPORT_R2_FUSE_VERIFICATION_PROTOCOL_VERSION:
        return _fuse_v1_violations(ret)
    if version == LNKREPORT_R2_FUSE_V2_PROTOCOL_VERSION:
        return lnkreport_r2_fuse_v2_verification_return_violations(ret)
    return [
        f"executor_protocol_version: FUSE 分支仅接受 "
        f"{LNKREPORT_R2_FUSE_VERIFICATION_PROTOCOL_VERSION!r}（历史回执）或 "
        f"{LNKREPORT_R2_FUSE_V2_PROTOCOL_VERSION!r}（本批两道门），实际 "
        f"{version!r}（独立分支无分发回退，fail closed，不得落回任一版本或 "
        "legacy）"
    ]


def _fuse_v1_violations(ret: dict[str, Any]) -> list[str]:
    """/1（历史单门 claim-recorded）形态的协议级校验——逻辑与维护切片 1
    完全一致，仅由分发器按版本精确进入；/1 历史回执核验行为不变。"""
    violations: list[str] = []
    fv = ret[LNKREPORT_R2_FUSE_LEDGER_KEY]

    # 模式与版本必须同时显式且逐字等于本分支常量。
    mode = ret.get("execution_mode")
    if mode != LNKREPORT_R2_FUSE_VERIFICATION_MODE:
        violations.append(
            f"execution_mode: FUSE 核验回执必须显式声明为 "
            f"{LNKREPORT_R2_FUSE_VERIFICATION_MODE!r}，实际 {mode!r}"
        )
    version = ret.get("executor_protocol_version")
    if version != LNKREPORT_R2_FUSE_VERIFICATION_PROTOCOL_VERSION:
        violations.append(
            f"executor_protocol_version: 必须显式为 "
            f"{LNKREPORT_R2_FUSE_VERIFICATION_PROTOCOL_VERSION!r}，实际 "
            f"{version!r}（独立分支，不得与既有协议版本交叉或落回 legacy）"
        )

    # 回执身份绑定：lanlnk 基座下的 lnkreport。
    if ret.get("product_id") != LNKREPORT_R2_FUSE_PRODUCT_ID:
        violations.append(
            f"product_id: FUSE 核验回执必须绑定 {LNKREPORT_R2_FUSE_PRODUCT_ID!r}"
            f"（lanlnk 基座限定批次），实际 {ret.get('product_id')!r}"
        )

    # 冻结面逐字校验：package_id / company_id / helper / device / evidence_root。
    for field, frozen in (
        ("package_id", LNKREPORT_R2_FUSE_PACKAGE_ID),
        ("company_id", LNKREPORT_R2_FUSE_COMPANY_ID),
        ("helper", LNKREPORT_R2_FUSE_HELPER_PATH),
        ("device", LNKREPORT_R2_FUSE_DEVICE_PATH),
        ("evidence_root", LNKREPORT_R2_FUSE_EVIDENCE_ROOT),
    ):
        actual = fv.get(field)
        if actual is None:
            violations.append(
                f"lnkreport_r2_fuse_verification.{field}: 缺失（冻结面必填）"
            )
        elif actual != frozen:
            violations.append(
                f"lnkreport_r2_fuse_verification.{field}: 实际 {actual!r}，"
                f"冻结值 {frozen!r}（限定批次/固定助手/设备/证据根，偏差即 "
                "fail closed）"
            )

    # /1 历史形态不得携带 /2 两道门字段（注入即违约，不静默忽略——
    # /1 与 /2 的台账互不混用，无分发回退）。
    for key in (
        "protocol_shape",
        "consumption_state",
        "gate1",
        "placeholder",
        "gate2",
    ):
        if key in fv:
            violations.append(
                f"lnkreport_r2_fuse_verification.{key}: /1 历史回执不得携带 "
                "/2 两道门字段（形态混用即 fail closed，不得静默忽略）"
            )

    # 必填字段集存在性（形态与词表由 schema 承担，此处不重复）。
    for field in LNKREPORT_R2_FUSE_VERIFICATION_REQUIRED_FIELDS:
        if field not in fv:
            violations.append(
                f"lnkreport_r2_fuse_verification.{field}: 缺失（fuse 模式必填）"
            )

    # 消费点与一次性消费窗口一致性。
    point = fv.get("consumption_point")
    consumed = ret.get("package_consumed")
    if consumed is None:
        violations.append(
            "package_consumed: 缺失（lnkreport-r2-fuse-verification 回执必填"
            "消费窗口状态）"
        )
    elif point == "preflight-blocked" and consumed is not False:
        violations.append(
            "package_consumed: preflight-blocked 必须为 false（纯只读预检失败"
            "保持未消费）"
        )
    elif point == "claim-recorded" and consumed is not True:
        violations.append(
            "package_consumed: claim-recorded 后必须为 true（原子排他记录"
            "占用执行权，窗口不可回退）"
        )

    _fuse_resource_violations(fv, violations)
    _fuse_command_violations(fv, violations)
    _fuse_effect_violations(fv, violations)
    _fuse_residual_violations(fv, violations)
    _fuse_result_violations(fv, violations)
    _fuse_claim_violations(ret, violations)
    return violations


def _fuse_helper_commands(fv: dict[str, Any]) -> list[int]:
    """已登记命令中 argv[0] 逐字为固定助手的索引（gate2 拒绝时必须为空）。"""
    commands = fv.get("commands")
    if not isinstance(commands, list):
        return []
    out: list[int] = []
    for i, item in enumerate(commands):
        if (
            isinstance(item, dict)
            and isinstance(item.get("argv"), list)
            and item["argv"]
            and item["argv"][0] == LNKREPORT_R2_FUSE_HELPER_PATH
        ):
            out.append(i)
    return out


def _fuse_mount_effect_count(fv: dict[str, Any]) -> int:
    effects = fv.get("effects")
    if not isinstance(effects, list):
        return 0
    return sum(
        1
        for item in effects
        if isinstance(item, dict) and item.get("operation") == "mount"
    )


# gate2 被拒时 prep_effects 条目的封闭操作词表（准备面动作；mount/unmount
# 与助手调用不在准备面——出现即违约，效果台账才是挂载面的唯一载体）。
_LNKREPORT_R2_FUSE_V2_PREP_OPERATIONS: tuple[str, ...] = (
    "namespace-create",
    "resource-prepare",
    "fd-handoff",
    "bind-verify",
)


def _fuse_v2_prep_effect_violations(
    fv: dict[str, Any], gate2: dict[str, Any], violations: list[str]
) -> None:
    """gate2 被拒时 prep_effects 的封闭审计形态与 cleanup/residuals 相关性。

    每条准备效果：封闭操作词表（准备面动作，mount/unmount/助手调用不可
    编码进准备面——效果与命令台账才是唯一载体）、归属已声明资源、非空
    detail；可选 evidence_path 须规范落在专属证据根内。准备效果非空时：
    回收不得声明 not-required（有清理面）；回收未证（非 succeeded）时须
    显式声明残留。
    """
    prep = gate2.get("prep_effects")
    if not isinstance(prep, list):
        return  # 键缺失/形态由 gate2 结构校验承担
    declared = _fuse_resource_ids(fv)
    cleanup = fv.get("cleanup") if isinstance(fv.get("cleanup"), dict) else {}
    residuals = fv.get("residuals") if isinstance(fv.get("residuals"), list) else []
    for i, item in enumerate(prep):
        if not isinstance(item, dict):
            violations.append(
                f"lnkreport_r2_fuse_verification.gate2.prep_effects[{i}]: "
                "非 object 形态（封闭审计结构必填）"
            )
            continue
        operation = item.get("operation")
        if operation not in _LNKREPORT_R2_FUSE_V2_PREP_OPERATIONS:
            violations.append(
                f"lnkreport_r2_fuse_verification.gate2.prep_effects[{i}].operation:"
                f" 野值 {operation!r}（不在准备面词表 "
                f"{list(_LNKREPORT_R2_FUSE_V2_PREP_OPERATIONS)}；挂载/助手调用"
                "不属于准备面，须走效果与命令台账）"
            )
        rid = item.get("resource_id")
        if not isinstance(rid, str) or not rid.strip():
            violations.append(
                f"lnkreport_r2_fuse_verification.gate2.prep_effects[{i}]"
                ".resource_id: 缺失或为空（准备效果须归属已声明资源）"
            )
        elif rid not in declared:
            violations.append(
                f"lnkreport_r2_fuse_verification.gate2.prep_effects[{i}]: 资源 "
                f"{rid!r} 未在 resources 声明（准备效果不可归因到无关资源）"
            )
        detail = item.get("detail")
        if not isinstance(detail, str) or not detail.strip():
            violations.append(
                f"lnkreport_r2_fuse_verification.gate2.prep_effects[{i}].detail:"
                " 缺失或为空（准备效果须携带可审计的事实描述）"
            )
        if "evidence_path" in item and not _fuse_within_evidence_root(
            item.get("evidence_path")
        ):
            violations.append(
                f"lnkreport_r2_fuse_verification.gate2.prep_effects[{i}]"
                ".evidence_path: 未规范落在专属证据根内（可稽核要求）"
            )
    if prep:
        if cleanup.get("status") == "not-required":
            violations.append(
                "lnkreport_r2_fuse_verification.cleanup.status: 准备效果已发生"
                "（prep_effects 非空）不得声明 not-required（须如实登记清理面）"
            )
        elif (
            cleanup.get("status") in ("failed", "partial", "unproved", "skipped")
            and not residuals
        ):
            violations.append(
                "lnkreport_r2_fuse_verification.residuals: 准备效果已发生且回收"
                f"未证（cleanup.status={cleanup.get('status')!r}）时必须显式"
                "声明残留/未知"
            )


def lnkreport_r2_fuse_v2_verification_return_violations(
    ret: dict[str, Any],
) -> list[str]:
    """/2 两道准入门形态（探针草案 §3 A，仅本批专用）的协议级跨字段校验。

    由分发器按 ``executor_protocol_version`` 逐字等于 /2 进入（独立可调用，
    非 fuse 回执零新增要求不在此处承担）。/1 冻结面全部沿用（package_id /
    company_id / helper / device / evidence_root / product_id 绑定 / 封闭
    argv / 规范路径 / mount-unmount 效果上限），在此之上实施两道门状态机：

    - **gate1（只读预检 → 持久占位）**：被拒（``result=blocked``）→
      回执未消费（``consumption_state=unconsumed``、``package_consumed=
      false``）、**零命令、零效果、零残留**、cleanup 仅 not-required、
      gate1 须带 ``blocking_stage``；此时不得携带 placeholder / gate2。
      gate1 通过 → 必须携带 ``placeholder``（持久排他：``placeholder_id``
      非空、``exclusive``/``persistent`` 严格 true）与 ``gate2``。
    - **gate2（创建 → 绑定核验 → 至多一次放行挂载）**：
      - 被拒（``blocked``/``failed``）→ 已消费零挂载
        （``consumption_state=consumed-zero-mount``、``package_consumed=
        true``）：**零助手调用**（``gate2.helper_invoked=false`` 且命令台账
        无任何助手 argv）、**零放行记录**（``releases`` 必须为空）、零挂载
        效果；须如实携带 ``stop_stage`` 与 ``prep_effects``（准备效果键
        必须存在，条目为封闭审计形态：操作封闭于准备面词表、归属已声明
        资源、非空 detail，且准备面不得编码 mount/unmount 或助手调用——
        效果台账才是挂载面唯一载体；准备效果非空时回收不得声明
        not-required，回收未证须显式残留）；**不得携带
        ``consumption_point``**（防止借 ``preflight-blocked`` 隐去准备
        效果）。
      - 通过（``passed``）→ ``helper_invoked=true``、``releases`` 恰一条
        （只放行一次），且必须携带 ``binding`` 绑定与重核证据
        （``namespace_id`` 等于已声明资源观测身份、``mount_path`` 等于
        放行记录的挂载路径且等于已声明挂载路径资源 identity、
        ``parent_mount_id`` 非空、``recheck.verified`` 严格 true——使用前
        重核）。已放行但**未观测到挂载**（助手调用失败、零挂载效果）不得
        冒充 'mounted'：仍是 consumed-zero-mount，``result`` 必须为
        'failed' 并登记非零退出的助手命令作失败证据（与门被拒分支
        严格区分，正向声明一律拒绝）。
    - 三态与 ``package_consumed`` 联动：unconsumed ⇒ false；
      consumed-zero-mount / mounted ⇒ true。``mounted``（已观测恰一次
      挂载）允许 ``result=failed``（挂载后探针/回收失败，如实申报残留），
      不强迫 passed；``result=passed`` 时沿用 /1 passed 闭合校验（缺回收
      证据仍报 passed 即违约）。
    - 占位真并发/跨启动防重用由执行器入口侧持久条目承担（不在本回执校验
      面）；回执侧只做结构性判定（单占位、占位三旗标、门-占位存在性）。

    只读输入，返回确定性顺序的 violations。
    """
    violations: list[str] = []
    fv = ret.get(LNKREPORT_R2_FUSE_LEDGER_KEY)
    if not isinstance(fv, dict):
        return ["lnkreport_r2_fuse_verification: 非 object 形态"]

    # 模式与版本必须同时显式且逐字等于本分支常量（独立可调用时同样成立）。
    mode = ret.get("execution_mode")
    if mode != LNKREPORT_R2_FUSE_VERIFICATION_MODE:
        violations.append(
            f"execution_mode: FUSE 核验回执必须显式声明为 "
            f"{LNKREPORT_R2_FUSE_VERIFICATION_MODE!r}，实际 {mode!r}"
        )
    version = ret.get("executor_protocol_version")
    if version != LNKREPORT_R2_FUSE_V2_PROTOCOL_VERSION:
        violations.append(
            f"executor_protocol_version: /2 两道门形态必须逐字为 "
            f"{LNKREPORT_R2_FUSE_V2_PROTOCOL_VERSION!r}，实际 {version!r}"
            "（独立分支，无分发回退）"
        )

    # 回执身份绑定：lanlnk 基座下的 lnkreport。
    if ret.get("product_id") != LNKREPORT_R2_FUSE_PRODUCT_ID:
        violations.append(
            f"product_id: FUSE 核验回执必须绑定 {LNKREPORT_R2_FUSE_PRODUCT_ID!r}"
            f"（lanlnk 基座限定批次），实际 {ret.get('product_id')!r}"
        )

    # 冻结面逐字校验（/1 冻结面 + /2 协议形态标记）。
    for field, frozen in (
        ("package_id", LNKREPORT_R2_FUSE_PACKAGE_ID),
        ("company_id", LNKREPORT_R2_FUSE_COMPANY_ID),
        ("helper", LNKREPORT_R2_FUSE_HELPER_PATH),
        ("device", LNKREPORT_R2_FUSE_DEVICE_PATH),
        ("evidence_root", LNKREPORT_R2_FUSE_EVIDENCE_ROOT),
        ("protocol_shape", LNKREPORT_R2_FUSE_V2_PROTOCOL_SHAPE),
    ):
        actual = fv.get(field)
        if actual is None:
            violations.append(
                f"lnkreport_r2_fuse_verification.{field}: 缺失（冻结面必填）"
            )
        elif actual != frozen:
            violations.append(
                f"lnkreport_r2_fuse_verification.{field}: 实际 {actual!r}，"
                f"冻结值 {frozen!r}（限定批次/固定助手/设备/证据根/两道门"
                "形态，偏差即 fail closed）"
            )

    # 必填字段集存在性（形态与词表由 schema 承担，此处不重复）。
    for field in LNKREPORT_R2_FUSE_V2_REQUIRED_FIELDS:
        if field not in fv:
            violations.append(
                f"lnkreport_r2_fuse_verification.{field}: 缺失（fuse /2 必填）"
            )

    # /2 严格两道门：不得携带 /1 的 consumption_point（防止已消费回执借
    # preflight-blocked 隐去 gate2 已发生的准备效果）。
    if "consumption_point" in fv:
        violations.append(
            "lnkreport_r2_fuse_verification.consumption_point: /2 两道门形态"
            "不得携带 /1 消费点字段（三态由 consumption_state 表达；已消费"
            "零挂载不得借 preflight-blocked 隐去准备效果）"
        )

    state = fv.get("consumption_state")
    if state not in LNKREPORT_R2_FUSE_V2_CONSUMPTION_STATES:
        violations.append(
            f"lnkreport_r2_fuse_verification.consumption_state: 野值 {state!r}"
            f"（不在词表 {list(LNKREPORT_R2_FUSE_V2_CONSUMPTION_STATES)}）"
        )

    gate1 = fv.get("gate1")
    gate1_result = None
    if not isinstance(gate1, dict):
        violations.append(
            "lnkreport_r2_fuse_verification.gate1: 缺失或非 object 形态"
            "（两道门状态机必填）"
        )
    else:
        gate1_result = gate1.get("result")
        if gate1_result not in LNKREPORT_R2_FUSE_V2_GATE1_RESULTS:
            violations.append(
                f"lnkreport_r2_fuse_verification.gate1.result: 野值 "
                f"{gate1_result!r}（不在词表 {list(LNKREPORT_R2_FUSE_V2_GATE1_RESULTS)}）"
            )
        if gate1_result == "blocked":
            stage = gate1.get("blocking_stage")
            if not isinstance(stage, str) or not stage.strip():
                violations.append(
                    "lnkreport_r2_fuse_verification.gate1.blocking_stage: "
                    "首门被拒时缺失或为空"
                )
            for key in ("commands", "effects", "residuals"):
                if gate1.get(key):
                    violations.append(
                        f"lnkreport_r2_fuse_verification.gate1.{key}: 首门"
                        "被拒（只读预检）不得记录任何条目"
                    )
            g1_cleanup = gate1.get("cleanup")
            if isinstance(g1_cleanup, dict) and g1_cleanup.get("status") not in (
                None,
                "not-required",
            ):
                violations.append(
                    "lnkreport_r2_fuse_verification.gate1.cleanup.status: 首门"
                    "被拒只允许 'not-required'"
                )
        if "result" in gate1 and gate1_result == "passed" and "blocking_stage" in gate1:
            violations.append(
                "lnkreport_r2_fuse_verification.gate1.blocking_stage: 仅在被拒"
                "（blocked）时出现，通过的首门不携带阻断阶段"
            )

    placeholder = fv.get("placeholder")
    gate2 = fv.get("gate2")

    # gate1 结果与 placeholder/gate2 的存在性约束。
    if gate1_result == "blocked":
        if placeholder is not None:
            violations.append(
                "lnkreport_r2_fuse_verification.placeholder: 首门被拒不得携带"
                "占位（只读失败未消费，不得伪造持久占位）"
            )
        if gate2 is not None:
            violations.append(
                "lnkreport_r2_fuse_verification.gate2: 首门被拒不得进入第二道"
                "门（未消费即终止）"
            )
    elif gate1_result == "passed":
        if not isinstance(placeholder, dict):
            violations.append(
                "lnkreport_r2_fuse_verification.placeholder: 首门通过后必须"
                "携带持久排他占位（缺一即违约）"
            )
        else:
            pid = placeholder.get("placeholder_id")
            if not isinstance(pid, str) or not pid.strip():
                violations.append(
                    "lnkreport_r2_fuse_verification.placeholder.placeholder_id: "
                    "缺失或为空（占位须携带不可伪造的排他标识）"
                )
            for flag in ("exclusive", "persistent"):
                if placeholder.get(flag) is not True:
                    violations.append(
                        f"lnkreport_r2_fuse_verification.placeholder.{flag}: "
                        "必须严格为 true（持久排他占位；并发或重启不可重用）"
                    )
        if not isinstance(gate2, dict):
            violations.append(
                "lnkreport_r2_fuse_verification.gate2: 首门通过（占位已记录）"
                "后必须携带第二道门台账"
            )

    gate2_result = None
    if isinstance(gate2, dict):
        gate2_result = gate2.get("result")
        if gate2_result not in LNKREPORT_R2_FUSE_V2_GATE2_RESULTS:
            violations.append(
                f"lnkreport_r2_fuse_verification.gate2.result: 野值 "
                f"{gate2_result!r}（不在词表 {list(LNKREPORT_R2_FUSE_V2_GATE2_RESULTS)}）"
            )
        helper_invoked = gate2.get("helper_invoked")
        if not isinstance(helper_invoked, bool):
            violations.append(
                "lnkreport_r2_fuse_verification.gate2.helper_invoked: 缺失或"
                "非 boolean（助手调用与否必须显式声明）"
            )
        releases = gate2.get("releases")
        if releases is not None:
            if not isinstance(releases, list):
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.releases: 非 list 形态"
                )
            elif len(releases) > 1:
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.releases: 第二道门至多"
                    f"放行一次挂载，实际 {len(releases)} 条（正例只放行一次）"
                )
            else:
                for i, item in enumerate(releases):
                    if not isinstance(item, dict) or not _fuse_within_evidence_root(
                        item.get("mount_path")
                    ):
                        violations.append(
                            f"lnkreport_r2_fuse_verification.gate2.releases[{i}]"
                            ".mount_path: 缺失或未规范落在专属证据根内"
                        )
        if gate2_result == "passed":
            if helper_invoked is not True:
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.helper_invoked: 门通过"
                    "（放行挂载）必须为 true"
                )
            if not isinstance(releases, list) or len(releases) != 1:
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.releases: 门通过须恰"
                    "一条放行记录（只放行一次）"
                )
            if "stop_stage" in gate2:
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.stop_stage: 仅在被拒"
                    "（blocked/failed）时出现（放行后的失败不是门被拒）"
                )
            # 门通过必须携带绑定与重核证据（namespace/父挂载/专属路径及
            # 资源身份；使用前重核），挂载路径与放行记录及已声明挂载路径
            # 资源 identity 三方一致。
            binding = gate2.get("binding")
            declared_identities = {
                item.get("identity")
                for item in (
                    fv.get("resources") if isinstance(fv.get("resources"), list) else []
                )
                if isinstance(item, dict) and isinstance(item.get("identity"), str)
            }
            mount_identities = _fuse_mount_identities(fv)
            if not isinstance(binding, dict):
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.binding: 门通过须携带"
                    "绑定与重核证据（namespace/父挂载/挂载路径/使用前重核）"
                )
            else:
                ns = binding.get("namespace_id")
                if not isinstance(ns, str) or not ns.strip():
                    violations.append(
                        "lnkreport_r2_fuse_verification.gate2.binding.namespace_id:"
                        " 缺失或为空（实际命名空间句柄必填）"
                    )
                elif ns not in declared_identities:
                    violations.append(
                        "lnkreport_r2_fuse_verification.gate2.binding.namespace_id:"
                        f" {ns!r} 不等于任何已声明资源身份（绑定证据须锚定资源台账）"
                    )
                bind_mount = binding.get("mount_path")
                release_mounts = [
                    item.get("mount_path")
                    for item in (releases if isinstance(releases, list) else [])
                    if isinstance(item, dict)
                ]
                if not isinstance(bind_mount, str) or bind_mount not in mount_identities:
                    violations.append(
                        "lnkreport_r2_fuse_verification.gate2.binding.mount_path: "
                        f"{bind_mount!r} 不等于已声明挂载路径资源的 identity"
                        f"（mount 资源 {sorted(mount_identities)!r}）"
                    )
                elif release_mounts and bind_mount not in release_mounts:
                    violations.append(
                        "lnkreport_r2_fuse_verification.gate2.binding.mount_path: "
                        f"{bind_mount!r} 与放行记录的挂载路径 {release_mounts!r}"
                        " 不一致（绑定证据须与放行挂载路径同一）"
                    )
                parent_mount = binding.get("parent_mount_id")
                if not isinstance(parent_mount, str) or not parent_mount.strip():
                    violations.append(
                        "lnkreport_r2_fuse_verification.gate2.binding."
                        "parent_mount_id: 缺失或为空（父挂载身份必填）"
                    )
                recheck = binding.get("recheck")
                if (
                    not isinstance(recheck, dict)
                    or recheck.get("verified") is not True
                ):
                    violations.append(
                        "lnkreport_r2_fuse_verification.gate2.binding.recheck: "
                        "使用前重核必须携带且 verified 严格为 true（绑定证据"
                        "须为放行前的重核结果）"
                    )
        else:
            if helper_invoked is not False:
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.helper_invoked: 第二道"
                    "门被拒必须为 false（缺证、漂移或准备失败均拒绝调用助手，"
                    "保留占位）"
                )
            if isinstance(releases, list) and releases:
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.releases: 第二道门被拒"
                    f"不得携带放行记录（实际 {len(releases)} 条；拒绝调用助手"
                    "即零放行）"
                )
            stage = gate2.get("stop_stage")
            if not isinstance(stage, str) or not stage.strip():
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.stop_stage: 第二道门"
                    "被拒时缺失或为空（如实记录拒绝阶段）"
                )
            if "prep_effects" not in gate2:
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.prep_effects: 第二道门"
                    "被拒时必须如实登记准备效果台账（键必填，可为空列表；"
                    "不得静默隐去已发生的准备效果）"
                )
            elif not isinstance(gate2["prep_effects"], list):
                violations.append(
                    "lnkreport_r2_fuse_verification.gate2.prep_effects: 非 list"
                    " 形态"
                )
            if gate2_result is not None and gate2_result != "passed":
                if state == "mounted":
                    violations.append(
                        "lnkreport_r2_fuse_verification.consumption_state: "
                        "gate2 未通过不得声明 'mounted'"
                    )

    # gate2 被拒时 prep_effects 的封闭审计形态 + 与 cleanup/residuals 的
    # 相关性校验（准备效果不得编码挂载面或助手调用）。
    if isinstance(gate2, dict) and gate2_result != "passed":
        _fuse_v2_prep_effect_violations(fv, gate2, violations)

    commands = fv.get("commands")
    helper_commands = [commands[i] for i in _fuse_helper_commands(fv)] if isinstance(commands, list) else []
    mount_commands = [item for item in helper_commands if len(item["argv"]) == 2]
    unmount_commands = [item for item in helper_commands if item["argv"][1:2] == ["-u"]]
    if len(mount_commands) > 1 or len(unmount_commands) > 1:
        violations.append("lnkreport_r2_fuse_verification.commands: 挂载和普通卸载的助手命令各至多调用一次")
    if gate2_result == "passed" and len(mount_commands) != 1:
        violations.append("lnkreport_r2_fuse_verification.commands: 放行挂载必须登记恰一次挂载助手命令")
    if isinstance(gate2, dict) and gate2_result == "passed" and isinstance(gate2.get("binding"), dict):
        bound_path = gate2["binding"].get("mount_path")
        if any(item["argv"][-1] != bound_path for item in mount_commands + unmount_commands):
            violations.append("lnkreport_r2_fuse_verification.commands: 助手目标须与绑定的挂载路径一致")

    # 三态与 package_consumed / 门结果的联动。
    consumed = ret.get("package_consumed")
    if consumed is None:
        violations.append(
            "package_consumed: 缺失（lnkreport-r2-fuse-verification 回执必填"
            "消费窗口状态）"
        )
    if state == "unconsumed":
        if consumed is not False:
            violations.append(
                "package_consumed: 首门被拒（unconsumed）必须为 false（纯只读"
                "预检失败保持未消费）"
            )
        if gate1_result != "blocked":
            violations.append(
                "lnkreport_r2_fuse_verification.consumption_state: "
                "unconsumed 仅适用于首门被拒，实际 gate1.result="
                f"{gate1_result!r}"
            )
        if fv.get("result") is not None and fv.get("result") != "blocked":
            violations.append(
                f"lnkreport_r2_fuse_verification.result: 未消费（首门被拒）时"
                f"必须为 'blocked'，实际 {fv.get('result')!r}"
            )
        if fv.get("commands"):
            violations.append(
                "lnkreport_r2_fuse_verification.commands: 首门被拒（未消费）"
                "不得执行任何命令（零副作用）"
            )
        if fv.get("effects"):
            violations.append(
                "lnkreport_r2_fuse_verification.effects: 首门被拒（未消费）"
                "不得记录任何挂载副作用"
            )
        if fv.get("residuals"):
            violations.append(
                "lnkreport_r2_fuse_verification.residuals: 首门被拒（未消费）"
                "不得声明残留（零效果即零残留）"
            )
        cleanup_status = (
            fv.get("cleanup", {}).get("status") if isinstance(fv.get("cleanup"), dict) else None
        )
        if cleanup_status is not None and cleanup_status != "not-required":
            violations.append(
                "lnkreport_r2_fuse_verification.cleanup.status: 首门被拒（未"
                "消费）只允许 'not-required'"
            )
    elif state == "consumed-zero-mount":
        if consumed is not True:
            violations.append(
                "package_consumed: 已消费（占位已记录）必须为 true（持久排他"
                "占位后不得重跑，窗口不可回退）"
            )
        if gate1_result != "passed":
            violations.append(
                "lnkreport_r2_fuse_verification.consumption_state: "
                "consumed-zero-mount 要求首门通过（占位在册），实际 gate1.result="
                f"{gate1_result!r}"
            )
        if fv.get("effects") or unmount_commands:
            violations.append(
                "lnkreport_r2_fuse_verification.effects: 记有挂载或卸载效果、或卸载助手调用时不得声明 'consumed-zero-mount'"
            )
        if isinstance(gate2, dict) and gate2_result == "passed":
            # 已放行但未观测到挂载（助手调用失败）：与门被拒严格区分——
            # 门通过、零挂载效果、result 必须为 failed 且有非零退出的助手
            # 命令失败证据；正向声明一律拒绝。
            helper_failures = [
                item for item in mount_commands
                if type(item.get("exit_code")) is int and item["exit_code"] != 0
            ]
            if not helper_failures:
                violations.append(
                    "lnkreport_r2_fuse_verification.commands: 门通过但零观测挂载"
                    "（助手调用失败）须登记非零退出的助手命令作失败证据"
                    "（不得静默省略）"
                )
            if fv.get("result") != "failed":
                violations.append(
                    "lnkreport_r2_fuse_verification.result: 门通过但零观测挂载"
                    f"必须为 'failed'（放行≠挂载成功，不得正向声明），实际 "
                    f"{fv.get('result')!r}"
                )
        else:
            # 门被拒（blocked/failed）：零助手调用、零放行（gate2 结构校验
            # 已判定），此处钉命令台账与结果语义。
            if _fuse_helper_commands(fv):
                violations.append(
                    "lnkreport_r2_fuse_verification.commands: 第二道门被拒零助手"
                    "调用（不得登记任何助手命令）"
                )
            if fv.get("result") not in (None, "blocked", "failed"):
                violations.append(
                    f"lnkreport_r2_fuse_verification.result: 已消费零挂载只能为 "
                    f"'blocked' 或 'failed'，实际 {fv.get('result')!r}"
                )
    elif state == "mounted":
        if consumed is not True:
            violations.append(
                "package_consumed: mounted（放行挂载）必须为 true"
            )
        if gate1_result != "passed":
            violations.append(
                "lnkreport_r2_fuse_verification.consumption_state: mounted 要求"
                f"首门通过，实际 gate1.result={gate1_result!r}"
            )
        if isinstance(gate2, dict) and gate2_result != "passed":
            violations.append(
                "lnkreport_r2_fuse_verification.consumption_state: mounted 要求"
                f"gate2 通过，实际 gate2.result={gate2_result!r}"
            )
        if _fuse_mount_effect_count(fv) != 1:
            violations.append(
                "lnkreport_r2_fuse_verification.effects: mounted 须恰一次已观测"
                f"挂载效果（门通过≠已观测挂载；助手失败零观测须走 "
                f"consumed-zero-mount + failed），实际 "
                f"{_fuse_mount_effect_count(fv)} 次"
            )
        if fv.get("result") == "blocked":
            violations.append(
                "lnkreport_r2_fuse_verification.result: mounted（已观测挂载）"
                "不得为 'blocked'（挂载后失败如实报 failed，回收/残留另判）"
            )
        elif fv.get("result") not in ("passed", "failed", None):
            violations.append(
                f"lnkreport_r2_fuse_verification.result: mounted 只能为 "
                f"'passed'（须回收完备）或 'failed'（如实申报失败与残留），"
                f"实际 {fv.get('result')!r}"
            )

    # 已消费（含零挂载与已挂载）分支的回收/证据条件：/1 已消费语义沿用
    # （证据摘要必填；passed 闭环；回收未证须显式残留）。
    if state in ("consumed-zero-mount", "mounted"):
        _fuse_result_violations(fv, violations)

    # /1 冻结面共享子校验（声明/观测分离、封闭 argv、效果上限、残留归属、
    # 禁止实施/归档/推送声明）全部沿用。
    _fuse_resource_violations(fv, violations)
    _fuse_command_violations(fv, violations)
    _fuse_effect_violations(fv, violations)
    _fuse_residual_violations(fv, violations)
    _fuse_claim_violations(ret, violations)
    return violations


def _flatten_trace_dict(value: dict[str, Any], prefix: tuple[str, ...] = ()) -> list[str]:
    out: list[str] = []
    for key, item in value.items():
        path = (*prefix, str(key))
        if isinstance(item, dict):
            out.extend(_flatten_trace_dict(item, path))
        elif isinstance(item, (list, tuple)):
            for leaf in item:
                if isinstance(leaf, _SCALAR):
                    out.append(".".join((*path, str(leaf))))
                else:
                    out.append(".".join(path))
        elif isinstance(item, _SCALAR):
            out.append(".".join((*path, str(item))))
        else:
            out.append(".".join(path))
    return out


def _as_commit_list(raw: Any, warnings: list[str], label: str) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, _SCALAR):
        return [str(raw)]
    if isinstance(raw, (list, tuple)):
        return [str(x) for x in raw if isinstance(x, _SCALAR)]
    warnings.append(f"{label}: 无法识别的提交形态 {type(raw).__name__}，已忽略")
    return []


def _normalize_changes(raw: Any, warnings: list[str]) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        warnings.append(f"changes: 非 list 形态 {type(raw).__name__}，已忽略")
        return []
    normalized: list[dict[str, Any]] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            warnings.append(f"changes[{i}]: 非 object 形态，已忽略")
            continue
        change_id: str | None = None
        for key in _CHANGE_ID_KEYS:
            if isinstance(item.get(key), str) and item[key]:
                change_id = item[key]
                break
        if change_id is None:
            preview = str(item)[:60]
            warnings.append(f"changes[{i}]: 未识别到 change_id/change/id 标识键（{preview}…）")
        feature_commits: list[str] = []
        if "feature_commits" in item:
            feature_commits = _as_commit_list(item["feature_commits"], warnings, f"changes[{i}].feature_commits")
        elif "feature_commit" in item:
            feature_commits = _as_commit_list(item["feature_commit"], warnings, f"changes[{i}].feature_commit")
        entry: dict[str, Any] = {"change_id": change_id, "feature_commits": feature_commits}
        if "supporting_commits" in item:
            entry["supporting_commits"] = _as_commit_list(
                item["supporting_commits"], warnings, f"changes[{i}].supporting_commits"
            )
        # done ≡ archived 同义（2026-10-21 第二波盘点口径），统一折叠为 done。
        raw_status = item.get("status")
        if raw_status is not None:
            entry["status"] = "done" if raw_status == "archived" else raw_status
        normalized.append(entry)
    return normalized


def _normalize_proposed_update_object(item: dict[str, Any]) -> dict[str, Any]:
    """两种结构体键集统一映射为 {target, update, disposition}（status 缺省 proposed）。"""
    target = item.get("target", item.get("destination_layer"))
    update = item.get("update", item.get("summary"))
    disposition = item.get("status", item.get("disposition"))
    return {
        "target": target,
        "update": update,
        "disposition": "proposed" if disposition is None else disposition,
    }


def _normalize_proposed_updates(raw: Any, warnings: list[str]) -> list[Any]:
    if raw is None:
        warnings.append("proposed_updates: 缺失")
        return []
    if isinstance(raw, str):
        return [{"target": None, "update": raw, "disposition": None}]
    if not isinstance(raw, list):
        warnings.append(f"proposed_updates: 非 list/str 形态 {type(raw).__name__}，已忽略")
        return []
    normalized: list[Any] = []
    for i, item in enumerate(raw):
        if isinstance(item, str):
            normalized.append({"target": None, "update": item, "disposition": None})
        elif isinstance(item, dict):
            normalized.append(_normalize_proposed_update_object(item))
        else:
            warnings.append(f"proposed_updates[{i}]: 非 str/object 形态，已忽略")
    return normalized


def normalize_implementation_return(ret: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """归一化一件 implementation-return 存量 JSON。

    返回 (normalized_view, warnings)。view 只含归一化后的可校验字段；
    warnings 记录全部 drift（标识键别名、trace_ids 形态、缺失、review_status
    野值/缺失、schema_version 非目标值等）。本函数只读输入，不写回文件。
    """
    warnings: list[str] = []
    view: dict[str, Any] = {}

    for key in ("return_id", "product_id", "target_repo", "origin_flow", "source_revision"):
        if ret.get(key) is not None:
            view[key] = ret[key]
    # schema_version 统一折叠为 "1.0"（第二波盘点口径：'1.0'/'1'/数字 1/'implementation-return/1.x'/缺失）。
    if "schema_version" not in ret or ret["schema_version"] is None:
        warnings.append("schema_version: 缺失，已折叠为 '1.0'")
    elif ret["schema_version"] != "1.0":
        warnings.append(f"schema_version: 非目标值 {ret['schema_version']!r}，已折叠为 '1.0'")
    view["schema_version"] = "1.0"

    # review_status：词表内原样通过；野值/缺失只记 warning，不进 view
    # （不猜测野值到词表的映射，保留原文于 warning 供 owner 裁决）。
    review_status = ret.get("review_status")
    if review_status is None:
        warnings.append("review_status: 缺失")
    elif review_status in REVIEW_STATUS_VOCAB:
        view["review_status"] = review_status
    else:
        warnings.append(f"review_status: 野值 {review_status!r}（不在词表 {sorted(REVIEW_STATUS_VOCAB)}），未猜测映射")

    # trace_ids：数组保留，字符串包一层，对象展开为 dotted-path 字符串。
    trace_raw = ret.get("trace_ids")
    if trace_raw is None:
        warnings.append("trace_ids: 缺失")
        view["trace_ids"] = []
    elif isinstance(trace_raw, str):
        warnings.append("trace_ids: 字符串形态已包为单元素列表")
        view["trace_ids"] = [trace_raw]
    elif isinstance(trace_raw, dict):
        warnings.append("trace_ids: 对象形态已展开为 dotted-path 字符串列表")
        view["trace_ids"] = _flatten_trace_dict(trace_raw)
    elif isinstance(trace_raw, list):
        view["trace_ids"] = [str(x) if isinstance(x, _SCALAR) else str(x) for x in trace_raw]
    else:
        warnings.append(f"trace_ids: 无法识别的形态 {type(trace_raw).__name__}")
        view["trace_ids"] = []

    view["changes"] = _normalize_changes(ret.get("changes"), warnings)
    # findings 变体（无 changes、以 findings/reconciliation_ids/verification_refs 承载）：
    # 不套 changes 模型、不伪造 changes，只记 warning。
    if not view["changes"] and isinstance(ret.get("findings"), list) and ret["findings"]:
        warnings.append("findings-variant: 无 changes 而以 findings 承载，不套 changes 模型")
    view["proposed_updates"] = _normalize_proposed_updates(ret.get("proposed_updates"), warnings)

    # 原样透传的常见存量字段（view 允许 additionalProperties，透传不产生警告）。
    # controlled-verification 分支（change add-controlled-isolated-verification-mode，
    # task 3.2）、authorized-dev-db-verification 分支（change
    # add-authorized-dev-db-verification-mode）与 lnkreport-r2-fuse-verification
    # 分支（implementation-package lnkreport-r2-fuse-executor-support-20270101）：
    # executor_protocol_version / controlled_verification /
    # authorized_dev_db_verification / lnkreport_r2_fuse_verification 同样只做
    # 「仅投影」——不归一化、不补造、不校验语义（协议校验分别在
    # controlled_verification_return_violations、
    # authorized_dev_db_verification_return_violations 与
    # lnkreport_r2_fuse_verification_return_violations），legacy 回执不带这些键，
    # 无影响。
    for key in (
        "verification_refs",
        "open_spec_change_id",
        "scan_coverage",
        "executor_protocol_version",
        "controlled_verification",
        "authorized_dev_db_verification",
        "lnkreport_r2_fuse_verification",
    ):
        if ret.get(key) is not None:
            view[key] = ret[key]

    return view, warnings
