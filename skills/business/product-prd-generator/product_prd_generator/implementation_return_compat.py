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

# executor 支持的受控验证协议版本（首个副作用前校验；缺失/不支持 fail-closed）。
SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS: frozenset[str] = frozenset(
    {"controlled-verification/1"}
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
    """
    return (
        "controlled_verification" in ret
        or ret.get("execution_mode") == CONTROLLED_VERIFICATION_MODE
        or "executor_protocol_version" in ret
    )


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
    # task 3.2）：executor_protocol_version / controlled_verification 同样只做
    # 「仅投影」——不归一化、不补造、不校验语义（协议校验在
    # controlled_verification_return_violations），legacy 回执不带这些键，无影响。
    for key in (
        "verification_refs",
        "open_spec_change_id",
        "scan_coverage",
        "executor_protocol_version",
        "controlled_verification",
    ):
        if ret.get(key) is not None:
            view[key] = ret[key]

    return view, warnings
