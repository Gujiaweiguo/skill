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
# authorized-dev-db-verification/1——两个分支各自的版本校验仍用各自常量：
# controlled 分支查本集合（集合与 executor 协议文首声明对账），authorized-dev-db
# 分支用固定常量 AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION，不接受
# controlled 版本。有序 tuple（controlled 在前）：兼容既有测试按插入序取首个。
SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "controlled-verification/1",
    "authorized-dev-db-verification/1",
)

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
    仍照常触发。
    """
    if "controlled_verification" in ret:
        return True
    if ret.get("execution_mode") == CONTROLLED_VERIFICATION_MODE:
        return True
    if authorized_dev_db_verification_branch_engaged(ret):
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
    elif version not in SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS:
        violations.append(
            f"executor_protocol_version: 不支持的协议版本 {version!r}（"
            f"支持集 {sorted(SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS)}）"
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
    # task 3.2）与 authorized-dev-db-verification 分支（change
    # add-authorized-dev-db-verification-mode）：executor_protocol_version /
    # controlled_verification / authorized_dev_db_verification 同样只做
    # 「仅投影」——不归一化、不补造、不校验语义（协议校验分别在
    # controlled_verification_return_violations 与
    # authorized_dev_db_verification_return_violations），legacy 回执不带这些键，
    # 无影响。
    for key in (
        "verification_refs",
        "open_spec_change_id",
        "scan_coverage",
        "executor_protocol_version",
        "controlled_verification",
        "authorized_dev_db_verification",
    ):
        if ret.get(key) is not None:
            view[key] = ret[key]

    return view, warnings
