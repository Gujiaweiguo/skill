"""Cross-file contract checks: controlled-verification executor protocol.

Change ``add-controlled-isolated-verification-mode`` (tasks 2.1 / 2.4 / 4.1).
Reconciles four sources of truth, all read-only:

- ``skills/meta/implementation-package-execution/references/execution-protocol.md``
- ``skills/meta/implementation-package-execution/SKILL.md``
- ``skills/meta/openspec-practice/references/implementation-package.md``
  (authoritative mode × policy matrix and protected-permission list)
- ``skills/business/product-prd-generator``: shared ``implementation-return.schema.json``
  and the stdlib-only ``implementation_return_compat.py`` protocol validator

The executor is a pure-prompt skill with no runtime code. These tests pin the
protocol *text* that carries the fail-closed rules, so the rules cannot be
silently deleted or drift from the contract / schema / validator (e.g. the
supported ``executor_protocol_version`` set, the protected permissions that must
stay denied, the return ledger fields, and balanced code fences). They do NOT
exercise executor runtime behaviour: stopping before a connection is enforced by
the protocol text an agent follows, not by executable code.
"""

import importlib.util
import json
import re
import unittest
from pathlib import Path
from typing import Any

SKILL_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = Path(__file__).resolve().parents[3]
CONTRACT = SKILL_DIR / "references" / "implementation-package.md"
EXECUTOR_DIR = SKILLS_DIR / "meta" / "implementation-package-execution"
PROTOCOL = EXECUTOR_DIR / "references" / "execution-protocol.md"
SKILL_MD = EXECUTOR_DIR / "SKILL.md"
PRD_GENERATOR = SKILLS_DIR / "business" / "product-prd-generator"
SHARED_SCHEMA = (
    PRD_GENERATOR / "references" / "product-governance" / "implementation-return.schema.json"
)
COMPAT = PRD_GENERATOR / "product_prd_generator" / "implementation_return_compat.py"

CONTROLLED_MODE = "controlled-verification"
CONTROLLED_TEMPLATE_HEADING = (
    "## 权限宣告（package_id: <id>，execution_mode: controlled-verification）"
)
CONTRACT_SECTION = "受控核验包（controlled-verification，v2.3）"

# Protected permissions: (protocol template row label, contract clause-3 wording).
# Both documents must deny each of them, and the protocol must mark it never-grantable.
PROTECTED_PERMISSIONS: tuple[tuple[str, str], ...] = (
    ("OpenSpec change 创建/补齐/apply", "OpenSpec 创建/修改/apply"),
    ("产品代码与测试修改", "产品代码与测试写入"),
    ("业务数据库写入", "业务库写入"),
    ("既有用户/权限行变更", "既有用户/权限行变更"),
    ("提权", "提权绕过"),
    ("commit", "commit/archive/spec sync/push"),
    ("archive + delta specs 同步", "commit/archive/spec sync/push"),
    ("push", "commit/archive/spec sync/push"),
    ("docs 仓写入", "docs 写入"),
)

# Permission classes the contract says are denied unless explicitly granted in the
# released package manifest; the single grantable protocol row must enumerate them.
PERMISSION_CLASSES: tuple[str, ...] = (
    "资源准备",
    "迁移",
    "身份与数据设置",
    "运行时写入",
    "只读采样",
    "清理",
    "进程启停",
)

# Manifest elements the protocol's controlled preflight item must check.
MANIFEST_ELEMENTS: tuple[str, ...] = (
    "资源",
    "身份与命令",
    "效果集与定量上限",
    "保护资源",
    "前后观测",
    "清理与回读",
    "停止条件",
)

REJECTION_ROWS: tuple[str, ...] = (
    "受控核验模式组合冲突",
    "executor 协议版本缺失/不支持",
    "隔离无法证明 / 受保护资源被选中",
    "未申报 / 超限效果",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _section(text: str, heading_fragment: str) -> str:
    """Return the text of the '## ' section whose heading contains heading_fragment."""
    lines = text.splitlines()
    start = next(
        (i for i, ln in enumerate(lines) if ln.startswith("## ") and heading_fragment in ln),
        None,
    )
    assert start is not None, f"section not found: {heading_fragment}"
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    return "\n".join(lines[start:end])


def _fenced_block_containing(lines: list[str], marker: str) -> str:
    """Return the fenced block that contains the first line matching marker."""
    idx = next((i for i, ln in enumerate(lines) if marker in ln), None)
    assert idx is not None, f"marker not found: {marker}"
    opens = [i for i in range(idx + 1) if lines[i].startswith("```")]
    closes = [i for i in range(idx + 1, len(lines)) if lines[i].strip() == "```"]
    assert opens and closes, f"fenced block boundaries not found for: {marker}"
    return "\n".join(lines[opens[-1] + 1:closes[0]])


def _table_rows(block: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for ln in block.splitlines():
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[0] == "权限位" or all(c.startswith("---") for c in cells):
            continue  # header / separator row
        rows.append(cells)
    return rows


def _load_compat() -> Any:
    spec = importlib.util.spec_from_file_location("implementation_return_compat_under_test", COMPAT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExecutionProtocolContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        for path in (CONTRACT, PROTOCOL, SKILL_MD, SHARED_SCHEMA, COMPAT):
            if not path.is_file():
                raise unittest.SkipTest(
                    f"contract source not found: {path}; cross-file check unavailable "
                    "(not silently passed)"
                )
        cls.contract = _read(CONTRACT)
        cls.protocol = _read(PROTOCOL)
        cls.skill_md = _read(SKILL_MD)
        cls.protocol_lines = cls.protocol.splitlines()
        cls.compat = _load_compat()
        cls.cv_schema = json.loads(_read(SHARED_SCHEMA))["properties"]["controlled_verification"][
            "properties"
        ]
        cls.contract_section = _section(cls.contract, CONTRACT_SECTION)

    # --- document integrity -------------------------------------------------

    def test_code_fences_are_balanced(self) -> None:
        """An unclosed fence swallows the following sections into a code block."""
        open_info: str | None = None
        for n, ln in enumerate(self.protocol_lines, 1):
            if not ln.startswith("```"):
                continue
            info = ln[3:].strip()
            if open_info is None:
                open_info = info
            elif info == "":
                open_info = None
            else:
                self.fail(f"line {n}: fenced block opened inside an open block ({open_info!r})")
        self.assertIsNone(open_info, "unclosed code fence at end of execution-protocol.md")

    def test_exactly_four_permission_declaration_templates(self) -> None:
        headings = [ln for ln in self.protocol_lines if ln.startswith("## 权限宣告")]
        self.assertEqual(len(headings), 4, headings)
        self.assertTrue(any(ln == "## 权限宣告（package_id: <id>）" for ln in headings))
        self.assertTrue(
            any("execution_mode: read-only-verification" in ln for ln in headings)
        )
        self.assertTrue(any("execution_mode: controlled-verification" in ln for ln in headings))
        self.assertTrue(
            any("execution_mode: authorized-dev-db-verification" in ln for ln in headings)
        )

    # --- executor protocol version (contract decision 6) --------------------

    def test_supported_executor_protocol_versions_match_return_validator(self) -> None:
        line = next(
            (ln for ln in self.protocol_lines if "本执行器支持的 `executor_protocol_version` 集合" in ln),
            None,
        )
        self.assertIsNotNone(line, "executor must declare its supported protocol versions")
        # 同时抓 controlled 与 authorized-dev-db 两种版本形态，并与共享集合对账。
        declared = set(
            re.findall(r"`((?:controlled|authorized-dev-db)-verification/\d+)`", line)
        )
        self.assertTrue(declared, line)
        self.assertEqual(
            declared,
            set(self.compat.SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS),
            "executor supported set drifted from implementation_return_compat",
        )
        # authorized 分支在共享校验器中用自己的固定常量，不接受 controlled 版本。
        self.assertIn(
            "authorized-dev-db-verification/1",
            self.compat.SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS,
        )
        self.assertEqual(
            self.compat.AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION,
            "authorized-dev-db-verification/1",
        )
        self.assertIn("任何带副作用命令执行前、任何数据库连接前", line)
        self.assertIn("不落回任何默认分支", line)

    # --- permission boundary (tasks 2.1 / 2.4) ------------------------------

    def _controlled_template_rows(self) -> list[list[str]]:
        block = _fenced_block_containing(self.protocol_lines, CONTROLLED_TEMPLATE_HEADING)
        self.assertIn(CONTROLLED_TEMPLATE_HEADING, block)
        rows = _table_rows(block)
        self.assertTrue(rows, "controlled-verification permission template has no rows")
        return rows

    def test_controlled_template_denies_every_protected_permission(self) -> None:
        rows = self._controlled_template_rows()
        clause3 = next(
            (ln for ln in self.contract_section.splitlines() if "最小权限逐项独立授予" in ln),
            None,
        )
        self.assertIsNotNone(clause3, "contract clause 3 (least-privilege grants) not found")
        for protocol_label, contract_wording in PROTECTED_PERMISSIONS:
            with self.subTest(permission=protocol_label):
                matching = [r for r in rows if protocol_label in r[0]]
                self.assertTrue(matching, f"protocol row missing: {protocol_label}")
                for row in matching:
                    self.assertIn("denied", row[1], row)
                    self.assertIn("永不可授予", " ".join(row[1:]), row)
                # The authoritative contract must deny the same permission.
                self.assertIn(contract_wording, clause3)

    def test_controlled_template_grants_only_manifest_listed_resources(self) -> None:
        rows = self._controlled_template_rows()
        granted = [r for r in rows if "granted" in r[1]]
        self.assertEqual(len(granted), 1, [r[0] for r in granted])
        row = granted[0]
        self.assertIn("隔离", row[0])
        self.assertIn("隔离效果清单", row[1])
        self.assertIn("denied", row[1], "grantable row must also state when it is denied")
        for permission_class in PERMISSION_CLASSES:
            with self.subTest(permission_class=permission_class):
                self.assertIn(permission_class, row[0])
                self.assertIn(permission_class, self.contract_section)
        # No implementation-mode grant may leak into the controlled template.
        for leaked in ("精确 pathspec commit", "范围内代码与测试"):
            self.assertFalse(any(leaked in r[0] for r in rows), leaked)

    # --- authorized-dev-db-verification template boundaries (v2.4) -----------

    AUTHORIZED_TEMPLATE_HEADING = (
        "## 权限宣告（package_id: <id>，execution_mode: authorized-dev-db-verification）"
    )

    def _authorized_template_block(self) -> str:
        return _fenced_block_containing(
            self.protocol_lines, self.AUTHORIZED_TEMPLATE_HEADING
        )

    def test_authorized_template_pins_exact_resource_and_migration(self) -> None:
        block = self._authorized_template_block()
        self.assertIn(self.AUTHORIZED_TEMPLATE_HEADING, block)
        # 精确资源边界：cluster postgres-shared / DB lnkcre_dev / dev 环境。
        for literal in ("`postgres-shared`", "`lnkcre_dev`", "dev 环境"):
            self.assertIn(literal, block)
        # 精确迁移边界：000352 / UP 方向（与本仓回执校验器固定常量对账）。
        self.assertIn("`000352`", block)
        self.assertIn("UP", block)
        self.assertEqual(
            self.compat.AUTHORIZED_DEV_DB_MIGRATION_VERSION, "000352"
        )
        self.assertEqual(
            self.compat.AUTHORIZED_DEV_DB_MIGRATION_DIRECTION, "up"
        )
        # 唯一写面必须与共享校验器的授权资源一致。
        self.assertIn(self.compat.AUTHORIZED_DEV_DB_RESOURCE_ID, "postgres-shared/lnkcre_dev")

    def test_authorized_template_does_not_require_disposable(self) -> None:
        """dev 共享应用库不是可弃置资源：模板不得要求 isolated/disposable。"""
        block = self._authorized_template_block()
        self.assertNotIn("isolated: true", block)
        self.assertNotIn("disposable: true", block)
        for row in _table_rows(block):
            if "数据库连接" in row[0]:
                self.assertNotIn("disposable", row[1], row)
                self.assertNotIn("隔离", row[1], row)

    def test_authorized_template_denies_down_and_push(self) -> None:
        rows = _table_rows(self._authorized_template_block())
        down = next(r for r in rows if r[0].startswith("DOWN / 回滚"))
        self.assertIn("denied", down[1], down)
        self.assertIn("永不可授予", " | ".join(down), down)
        push = next(r for r in rows if r[0] == "push")
        self.assertIn("denied", push[1], push)
        self.assertIn("永不可授予", " | ".join(push), push)
        # 其他数据库（prod / 非 lnkcre_dev）连接前即拒。
        other_db = next(r for r in rows if r[0].startswith("其他数据库"))
        self.assertIn("denied", other_db[1], other_db)

    def test_controlled_branch_skips_implementation_loop(self) -> None:
        start = next(
            (i for i, ln in enumerate(self.protocol_lines)
             if "受控核验执行纪律" in ln and ln.startswith("**")),
            None,
        )
        self.assertIsNotNone(start)
        end = next(
            (i for i in range(start + 1, len(self.protocol_lines))
             if self.protocol_lines[i].startswith("**实现模式执行循环**")),
            None,
        )
        self.assertIsNotNone(end)
        discipline = "\n".join(self.protocol_lines[start:end])
        self.assertIn("跳过本节实现循环", self.protocol_lines[start])
        self.assertIn("不 apply", self.protocol_lines[start])
        self.assertIn("不创建 change", self.protocol_lines[start])
        self.assertIn("phase_record", self.protocol_lines[start])
        for required in (
            "首个已申报副作用或运行时启动",
            "孰先",
            "`package_consumed=false`",
            "不得重跑",
            "保全证据",
            "不静默扩清单",
            "清理不得抹除证据、不得触碰包外资源",
            "isolated/disposable",
            "不静默降级继续",
        ):
            self.assertIn(required, discipline)
        # SKILL.md execution step must route controlled packages away from apply.
        step = next((ln for ln in self.skill_md.splitlines() if ln.startswith("6. **执行**")), None)
        self.assertIsNotNone(step)
        self.assertIn("`controlled-verification` 包不 apply", step)

    # --- manifest preflight (task 2.2, protocol-text level) ------------------

    def test_manifest_preflight_item_is_complete_and_stops_before_connection(self) -> None:
        item = next(
            (ln for ln in self.protocol_lines if "受控核验 manifest 预检" in ln), None
        )
        self.assertIsNotNone(item)
        for element in MANIFEST_ELEMENTS:
            self.assertIn(element, item)
        for required in ("连接或变更前即停", "零连接、零写入", "不做探查性连接", "禁通配符"):
            self.assertIn(required, item)
        self.assertIn("包保持未消费", item)

    def test_rejection_table_covers_controlled_mode_fail_closed_paths(self) -> None:
        section = _section(self.protocol, "常见拒绝原因表")
        first_cells = [r[0] for r in _table_rows(section)]
        for row_label in REJECTION_ROWS:
            with self.subTest(rejection=row_label):
                self.assertTrue(
                    any(cell.startswith(row_label) for cell in first_cells),
                    f"rejection row missing: {row_label}",
                )
        isolation = next(r for r in _table_rows(section) if r[0].startswith("隔离无法证明"))
        self.assertIn("零连接、零写入", " ".join(isolation))
        self.assertIn("不重选资源", " ".join(isolation))
        undeclared = next(r for r in _table_rows(section) if r[0].startswith("未申报 / 超限效果"))
        self.assertIn("保全证据", " ".join(undeclared))
        self.assertIn("不得重跑", " ".join(undeclared))

    # --- protocol defers to the contract matrix (no copy) -------------------

    def test_executor_does_not_copy_the_mode_policy_matrix(self) -> None:
        for name, text in (("execution-protocol.md", self.protocol), ("SKILL.md", self.skill_md)):
            with self.subTest(document=name):
                self.assertNotIn("execution_mode \\ change_policy", text)
                self.assertNotIn("| `plan-and-apply` |", text)
        item9 = next(
            (ln for ln in self.protocol_lines if ln.startswith("- [ ] 9. OpenSpec 概况")), None
        )
        self.assertIsNotNone(item9)
        for required in (
            "mode × policy 语义矩阵",
            "唯一权威",
            f"`{CONTROLLED_MODE}`",
            "`change_policy: none`",
            "`allowed_change_ids: []`",
            "`executor_protocol_version`",
            "本协议不复制",
        ):
            self.assertIn(required, item9)
        # ...and the authoritative matrix row exists in the contract.
        matrix_row = next(
            (ln for ln in _section(self.contract, "执行模式与 change 策略").splitlines()
             if ln.lstrip().startswith(f"| `{CONTROLLED_MODE}` |")),
            None,
        )
        self.assertIsNotNone(matrix_row)
        cells = [c.strip() for c in matrix_row.strip().strip("|").split("|")]
        self.assertEqual(len(cells), 6, cells)  # mode + 5 policy columns
        for column in cells[1:4] + cells[5:]:
            self.assertIn("拒绝", column, cells)
        self.assertIn("合法", cells[4])
        self.assertIn("executor_protocol_version", cells[4])
        self.assertIn("`allowed_change_ids: []`", cells[4])

    # --- return ledger (tasks 2.3 / 3.x alignment) ---------------------------

    def test_controlled_return_item_matches_schema_and_validator(self) -> None:
        item = next(
            (ln for ln in self.protocol_lines
             if ln.startswith("- [ ] controlled-verification 包的回执分支")),
            None,
        )
        self.assertIsNotNone(item)
        for literal in (
            "`executor_protocol_version`",
            f'`execution_mode: "{CONTROLLED_MODE}"`',
            "`controlled_verification`",
            "`changes=[]`",
            "`blocking_stage`",
            "`deviations`",
            "`isolated: true`",
            "`disposable: true`",
        ):
            self.assertIn(literal, item)
        for field in self.compat.CONTROLLED_VERIFICATION_REQUIRED_FIELDS:
            with self.subTest(field=field):
                self.assertIn(f"`{field}`", item)
                self.assertIn(field, self.cv_schema)
        for value in (*self.compat.CONTROLLED_VERIFICATION_RESULTS,
                      *self.compat.CONTROLLED_VERIFICATION_CONSUMPTION_POINTS):
            with self.subTest(value=value):
                self.assertIn(value, item)
        self.assertEqual(
            set(self.cv_schema["result"]["enum"]),
            set(self.compat.CONTROLLED_VERIFICATION_RESULTS),
        )
        self.assertEqual(
            set(self.cv_schema["consumption_point"]["enum"]),
            set(self.compat.CONTROLLED_VERIFICATION_CONSUMPTION_POINTS),
        )
        for rule in (
            "`package_consumed=false`",
            "`result=blocked`",
            "`effects` 为空",
            "`pushed` 不得为 true",
            "`changes` 非空",
            "`archive_commit` 为提交号",
            "均属违约",
            "不向后续包授予任何权限",
        ):
            self.assertIn(rule, item)

    def test_exit_code_rule_covers_controlled_violations(self) -> None:
        item = next(
            (ln for ln in self.protocol_lines
             if ln.startswith("- [ ]") and "受控核验协议级违约" in ln),
            None,
        )
        self.assertIsNotNone(item)
        self.assertIn("退出码 `1`", item)
        self.assertIn("不得发射", item)
        self.assertIn("controlled_verification_return_violations", item)

    # --- entry skill routing -------------------------------------------------

    def test_skill_md_routes_controlled_mode_to_protocol(self) -> None:
        frontmatter = self.skill_md.split("---", 2)[1]
        self.assertIn("name: implementation-package-execution", frontmatter)
        self.assertIn(CONTROLLED_MODE, frontmatter)
        body = self.skill_md.split("---", 2)[2]
        route = next(
            (ln for ln in body.splitlines() if f"`execution_mode: {CONTROLLED_MODE}`" in ln),
            None,
        )
        self.assertIsNotNone(route)
        for required in ("`change_policy: none`", "`allowed_change_ids: []`",
                         "`executor_protocol_version`", "fail closed", "execution-protocol.md"):
            self.assertIn(required, route)
        gate = next(
            (ln for ln in body.splitlines() if ln.startswith(f"- `{CONTROLLED_MODE}`：")), None
        )
        self.assertIsNotNone(gate)
        for required in ("永不可授予", "不得重跑", "保全证据"):
            self.assertIn(required, gate)


if __name__ == "__main__":
    unittest.main()
