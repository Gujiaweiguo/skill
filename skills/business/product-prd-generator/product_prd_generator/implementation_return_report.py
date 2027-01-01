"""implementation-return 严格校验三段报告（source / normalization / normalized）。

背景（change align-governance-handoff-contracts A4，2026-11-13）：lnkcard IC1 实践
中源件 2 errors、docs 规范化后通过，需要机械化的三段可区分输出，避免「规范化
通过」被冒称为「源件严格通过」。本模块是相邻报告模块：

- 复用 ``implementation_return_compat.normalize_implementation_return``（stdlib-only，
  API 不变，不迁移不写回）；
- 本模块自身依赖 jsonschema（pyproject dev 依赖，不进 runtime dependencies）；
  缺依赖时抛 ``ReportDependencyError``（明确的依赖错误，不是校验通过/失败）；
- schema 解析走本地 referencing Registry（注册 references/product-governance/
  全部 *.schema.json），无网络请求；
- 三段各自独立：source 与 normalized 都允许失败，报告全部剩余错误；规范化
  不补造 review_owner / verification_refs / change 标识等任何事实。

第四段 ``controlled_verification``（change add-controlled-isolated-verification-mode）：
回执触发 controlled-verification 分支时，协议级跨字段条件（分支触发后台账不可
省略、必填字段集、资源可弃置且隔离、消费点一致性、禁止实施/归档/推送声明）由
``implementation_return_compat.controlled_verification_return_violations`` 承担，
与 JSON schema 校验明确分离——schema 只验形态，不伪称做了 conditional enforcement。

第五段 ``authorized_dev_db_verification``（change add-authorized-dev-db-verification-mode）：
回执触发 authorized-dev-db-verification 分支（postgres-shared 上 lnkcre_dev 应用
migration 000352/up 的窄授权核验）时，协议级跨字段条件由
``implementation_return_compat.authorized_dev_db_verification_return_violations``
承担，与 controlled 分支完全隔离——controlled/legacy 回执该段 present 恒为
False，行为不变。

第六段 ``lnkreport_r2_fuse_verification``（implementation-package
lnkreport-r2-fuse-executor-support-20270101；探针草案 §3 A 追加 /2）：
回执触发 lnkreport-r2-fuse-verification 分支（LnkReport R2 单次 FUSE 探针
的独立核验分支）时，协议级跨字段条件由
``implementation_return_compat.lnkreport_r2_fuse_verification_return_violations``
承担（按 ``executor_protocol_version`` 精确分发：/1 历史单门形态与 /2 本批
两道准入门形态，无分发回退），与既有两分支完全隔离——legacy / controlled /
authorized 回执该段 present 恒为 False，行为不变。

CLI（退出码语义：source 是裁决输入；受控核验/授权开发库核验/FUSE 核验协议级
违约同样计入失败）::

    uv run python -m product_prd_generator.implementation_return_report <return.json>

    0 = source 严格校验通过（即使 normalized 另有结果），且无 controlled /
        authorized-dev-db / lnkreport-r2-fuse 协议级违约
    1 = source 严格校验失败（即使 normalized 通过，也不冒称源件通过）；或回执触发
        controlled-verification / authorized-dev-db-verification /
        lnkreport-r2-fuse-verification 分支且存在协议级违约（见
        strict_validation_report）
    2 = 依赖缺失 / 输入文件不可读或非 object 等操作性错误

legacy 回执（不带 ``controlled_verification`` /
``authorized_dev_db_verification`` / ``lnkreport_r2_fuse_verification``，
``execution_mode`` 既非 ``controlled-verification`` 也非
``authorized-dev-db-verification`` 也非 ``lnkreport-r2-fuse-verification``，
且 ``executor_protocol_version`` 不在这三个分支版本内）不触发三个新分支，退出
码行为不变。
"""

from __future__ import annotations

import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

from product_prd_generator.implementation_return_compat import (
    authorized_dev_db_verification_branch_engaged,
    authorized_dev_db_verification_return_violations,
    controlled_verification_branch_engaged,
    controlled_verification_return_violations,
    lnkreport_r2_fuse_verification_branch_engaged,
    lnkreport_r2_fuse_verification_return_violations,
    normalize_implementation_return,
)

CONTRACTS_DIR: Path = Path(__file__).resolve().parents[1] / "references" / "product-governance"
SCHEMA_NAME = "implementation-return.schema.json"

# 归一化动作说明中用于区分「键缺失」与「值为 None」的哨兵（仅出现在报告中，
# 不进 normalized view，不写回任何文件）。
_MISSING = "<missing>"


class ReportDependencyError(RuntimeError):
    """报告模块依赖（jsonschema/referencing）不可用——操作性错误，非校验结论。"""


def _load_validator() -> Any:
    try:
        from jsonschema import Draft202012Validator
        from referencing import Registry, Resource
        from referencing.jsonschema import DRAFT202012
    except ImportError as exc:  # pragma: no cover - 环境相关
        raise ReportDependencyError(
            "implementation_return_report 依赖 jsonschema（pyproject "
            "[project.optional-dependencies] dev extra）。安装/运行："
            "uv sync --extra dev 或 uv run --extra dev python -m …。"
            "该错误是操作性依赖错误，不代表任何校验通过或失败。"
        ) from exc

    registry: Any = Registry()
    for schema_path in sorted(CONTRACTS_DIR.glob("*.schema.json")):
        resource = Resource.from_contents(
            json.loads(schema_path.read_text(encoding="utf-8")),
            default_specification=DRAFT202012,
        )
        schema_id = resource.id()
        if schema_id is not None:
            registry = registry.with_resource(schema_id, resource)
    schema = json.loads((CONTRACTS_DIR / SCHEMA_NAME).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=registry)


def _path_of(error: Any) -> str:
    parts = list(error.absolute_path)
    if not parts:
        return "$"
    out = "$"
    for part in parts:
        out += f"[{part}]" if isinstance(part, int) else f".{part}"
    return out


def _validate_section(validator: Any, value: Any) -> dict[str, Any]:
    errors = [
        {"path": _path_of(e), "message": e.message}
        for e in sorted(validator.iter_errors(value), key=lambda e: (list(e.absolute_path), e.message))
    ]
    return {"ok": not errors, "error_count": len(errors), "errors": errors}


def _source_value(raw: dict[str, Any], key: str) -> Any:
    if key not in raw:
        return _MISSING
    return raw[key]


# 已知字段的语义化动作标签（可选，增强可读性；没有标签的字段用通用分类）。
_SPECIAL_LABELS: dict[str, str] = {
    "schema_version": "folded-to-'1.0'",
    "review_status": "wild-or-missing-value-not-mapped",
    "trace_ids": "shape-normalized",
    "changes": "identifier/commit-keys-normalized",
    "proposed_updates": "shapes-normalized",
}


def _summarize_actions(raw: dict[str, Any], view: dict[str, Any]) -> list[dict[str, Any]]:
    """source→view 的确定性逐键通用 diff（仅事实对照，不补造字段）。

    覆盖两侧行（键）的全集：任何被投影丢弃的键（如 review_owner / findings /
    phase_record 所在的 changes 结构差异）都会出现为 ``projected-out``，不静默
    消失。每条动作携带：

    - ``source_present`` / ``view_present``：布尔存在性——用于区分「键缺失」与
      「字面量 '<missing>' 字符串值」（哨兵 ``source_value``/``view_value`` 在
      缺失时也写 '<missing>'，存在性布尔才是权威判据）；
    - ``source_value`` / ``view_value``：原始值 / 视图值（缺失时为哨兵）。

    动作分类：``projected-out``（源有视图无）/ ``added-by-normalization``
    （视图有源无）/ ``changed``（两侧都在且值不同，已知字段用语义化标签）。
    两侧都在且值相等的键不产生动作。
    """
    actions: list[dict[str, Any]] = []
    for key in sorted(set(raw) | set(view)):
        source_present = key in raw
        view_present = key in view
        source_value = raw[key] if source_present else _MISSING
        view_value = view[key] if view_present else _MISSING
        if source_present and not view_present:
            action = "projected-out"
        elif not source_present and view_present:
            action = "added-by-normalization"
        elif source_value != view_value:
            action = "changed"
        else:
            continue  # 未变化，无动作
        entry: dict[str, Any] = {
            "field": key,
            "action": action,
            "source_present": source_present,
            "view_present": view_present,
            "source_value": source_value,
            "view_value": view_value,
        }
        if key in _SPECIAL_LABELS:
            entry["label"] = _SPECIAL_LABELS[key]
        actions.append(entry)
    return actions


def strict_validation_report(raw: dict[str, Any]) -> dict[str, Any]:
    """对一件 implementation-return 原始 JSON 产出三段报告。

    返回结构::

        {
          "schema": "implementation-return.schema.json",
          "source":  {"ok", "error_count", "errors": [{"path", "message"}, …]},
          "normalization": {"warnings": […], "actions": [{"field", "action",
                                                          "source_value", "view_value"}, …]},
          "normalized": {"ok", "error_count", "errors": […]},
          "controlled_verification": {"present", "violations": […]},  # 受控分支协议级跨字段条件，与 schema 分离
          "authorized_dev_db_verification": {"present", "violations": […]},  # 授权开发库核验分支，与 schema 及受控分支均分离
          "lnkreport_r2_fuse_verification": {"present", "violations": […]}  # LnkReport R2 FUSE 核验分支，与 schema 及前两分支均分离
        }

    ``controlled_verification.present`` 表示回执触发了 controlled-verification
    分支（按 ``controlled_verification_branch_engaged`` 的触发条件判定，而非只看
    台账键是否存在）；触发后省略台账同样计入 ``violations``。
    ``authorized_dev_db_verification.present`` 同理（authorized-dev-db 专属信号
    触发，且不触发 controlled 分支——两分支完全隔离）。

    source 校验独立的深拷贝原件；normalized 校验 compat helper 的归一化视图，
    允许仍失败（剩余错误如实列出）。warnings/actions 保留原始值，不猜测映射、
    不补造事实。本函数只读输入，不写回文件。
    """
    if not isinstance(raw, dict):
        raise TypeError(f"implementation-return 必须是 JSON object，收到 {type(raw).__name__}")

    validator = _load_validator()
    source_value = deepcopy(raw)
    view, warnings = normalize_implementation_return(source_value)
    return {
        "schema": SCHEMA_NAME,
        "source": _validate_section(validator, source_value),
        "normalization": {
            "warnings": list(warnings),
            "actions": _summarize_actions(source_value, view),
        },
        "normalized": _validate_section(validator, view),
        # controlled-verification 分支（change add-controlled-isolated-verification-mode，
        # task 3.2）：协议级跨字段条件单独成段，与 JSON schema 校验明确分离——
        # schema 只验形态（字段全 optional），本段不伪称 schema 做了 conditional
        # enforcement。以 source（原始回执）为裁决输入；legacy 回执 present=False、
        # violations 恒空，报告语义不变。present 按分支触发条件判定（台账键、
        # execution_mode 声明或 executor_protocol_version 任一存在）——声明了受控
        # 核验却省略台账的回执 present=True 且 violations 非空，不得降级为 legacy。
        "controlled_verification": {
            "present": controlled_verification_branch_engaged(raw),
            "violations": controlled_verification_return_violations(raw),
        },
        # authorized-dev-db-verification 分支（change add-authorized-dev-db-
        # verification-mode）：协议级跨字段条件单独成段，与 JSON schema 校验明确
        # 分离（schema 只验形态、字段全 optional）。以 source（原始回执）为裁决
        # 输入；legacy / controlled 回执 present=False、violations 恒空，报告语义
        # 不变；本分支信号同样不改变 controlled_verification 段的触发判定（两
        # 分支完全隔离）。
        "authorized_dev_db_verification": {
            "present": authorized_dev_db_verification_branch_engaged(raw),
            "violations": authorized_dev_db_verification_return_violations(raw),
        },
        # lnkreport-r2-fuse-verification 分支（implementation-package
        # lnkreport-r2-fuse-executor-support-20270101）：协议级跨字段条件单独
        # 成段，与 JSON schema 校验明确分离（schema 只验形态与词表、字段全
        # optional）。以 source（原始回执）为裁决输入；legacy / controlled /
        # authorized 回执 present=False、violations 恒空，报告语义不变；本分支
        # 信号同样不改变前两段的触发判定（三分支完全隔离）。
        "lnkreport_r2_fuse_verification": {
            "present": lnkreport_r2_fuse_verification_branch_engaged(raw),
            "violations": lnkreport_r2_fuse_verification_return_violations(raw),
        },
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(json.dumps({
            "operational_error": "用法: python -m product_prd_generator.implementation_return_report <return.json>",
        }, ensure_ascii=False))
        return 2

    path = Path(args[0])
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"operational_error": f"输入文件读取/解析失败: {exc}"}, ensure_ascii=False))
        return 2
    if not isinstance(raw, dict):
        print(json.dumps({
            "operational_error": f"implementation-return 必须是 JSON object，收到 {type(raw).__name__}",
        }, ensure_ascii=False))
        return 2

    try:
        report = strict_validation_report(raw)
    except ReportDependencyError as exc:
        print(json.dumps({"operational_error": str(exc)}, ensure_ascii=False))
        return 2
    except (OSError, json.JSONDecodeError) as exc:
        # schema 文件读取/解析失败是操作性错误（exit 2），不是校验结论，也不 traceback
        print(json.dumps({
            "operational_error": f"schema 契约文件读取/解析失败: {exc}",
        }, ensure_ascii=False))
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    # 退出码看 source 与两个协议分支的协议级违约：normalized 通过不能追溯为
    # 源件通过（A4 红线）；分支由回执自身的新键触发，legacy 回执 violations 恒空，
    # 退出码行为不变。协议违约时 schema 形态可能仍然通过——此时同样返回 1，
    # 否则「发射前以退出码为准」的守卫会放行违约回执。
    controlled = report["controlled_verification"]
    dev_db = report["authorized_dev_db_verification"]
    fuse = report["lnkreport_r2_fuse_verification"]
    failed = not report["source"]["ok"] or (
        (controlled["present"] and bool(controlled["violations"]))
        or (dev_db["present"] and bool(dev_db["violations"]))
        or (fuse["present"] and bool(fuse["violations"]))
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
