"""Cross-file contract checks: controlled-verification executor protocol.

Change ``add-controlled-isolated-verification-mode`` (tasks 2.1 / 2.4 / 4.1).
Reconciles four sources of truth, all read-only:

- ``skills/meta/implementation-package-execution/references/execution-protocol.md``
- ``skills/meta/implementation-package-execution/SKILL.md``
- ``skills/meta/openspec-practice/references/implementation-package.md``
  (authoritative mode × policy matrix and protected-permission list)
- ``skills/business/product-prd-generator``: shared ``implementation-return.schema.json``
  and the stdlib-only ``implementation_return_compat.py`` protocol validator

The existing generic modes use a prompt-driven executor. These tests pin the
protocol *text* that carries the fail-closed rules, so the rules cannot be
silently deleted or drift from the contract / schema / validator (e.g. the
supported ``executor_protocol_version`` set, the protected permissions that must
stay denied, the return ledger fields, and balanced code fences). They do NOT
exercise executor runtime behaviour: stopping before a connection is enforced by
the protocol text an agent follows, not by executable code. The batch-specific
FUSE admission has its own offline unit tests.

One exception, added by change ``skill-authorized-dev-db-sql-fail-closed``: the
read-only SQL fail-closed rules of the authorized-dev-db-verification branch are
backed by a reference command form (two fenced ``bash`` blocks in
execution-protocol.md). ``AuthorizedDevDbSqlFailClosedTest`` extracts those
blocks verbatim and executes them under ``set -euo pipefail`` against a stand-in
SQL client in a temp directory, so failure propagation, evidence preservation
and the sequence tri-state are exercised rather than only pinned as text. No
database is contacted: real PostgreSQL / ``psql`` behaviour is not exercised.
"""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
        # 抓取版本声明并与共享集合对账（包含批次专用协议）。
        declared = set(
            re.findall(r"`([a-z][a-z0-9-]*-verification/\d+)`", line)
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

    def test_fuse_admission_and_shared_return_protocol_match(self) -> None:
        path = EXECUTOR_DIR / "scripts" / "lnkreport_r2_fuse_admission.py"
        spec = importlib.util.spec_from_file_location("fuse_admission_contract", path)
        assert spec is not None and spec.loader is not None
        admission = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = admission
        try:
            spec.loader.exec_module(admission)
        finally:
            sys.modules.pop(spec.name)
        self.assertEqual(admission.VERSION, self.compat.LNKREPORT_R2_FUSE_V2_PROTOCOL_VERSION)
        self.assertEqual(admission.MODE, self.compat.LNKREPORT_R2_FUSE_VERIFICATION_MODE)
        self.assertEqual(admission.PACKAGE_ID, self.compat.LNKREPORT_R2_FUSE_PACKAGE_ID)
        self.assertIn(admission.LEDGER, json.loads(_read(SHARED_SCHEMA))["properties"])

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


# ---------------------------------------------------------------------------
# authorized-dev-db-verification: read-only SQL fail-closed and conditional
# sequence check (change ``skill-authorized-dev-db-sql-fail-closed``, contract v2.5)
# ---------------------------------------------------------------------------

AUTHORIZED_MODE = "authorized-dev-db-verification"
AUTHORIZED_CONTRACT_SECTION = "授权开发库核验包（authorized-dev-db-verification，v2.4）"
READONLY_TEMPLATE_HEADING = (
    "## 权限宣告（package_id: <id>，execution_mode: read-only-verification）"
)
# A line of each reference block in execution-protocol.md.
REFERENCE_FORM_MARKER = "sql_unit() {"
SEQUENCE_CALL_MARKER = 'sequence_state "$EVIDENCE_ROOT/s1-seq-assoc"'

# Markers of the v2.5 rules. In the protocol they are allowed only inside the
# authorized-dev-db regions, so the rules cannot leak into another mode.
PROTOCOL_MARKERS: tuple[str, ...] = (
    "ON_ERROR_STOP",
    "pipefail",
    "sql_unit",
    "sequence_state",
    "sequence_floor",
    "not-applicable",
    "setval",
)
# ``pipefail`` already appears in the contract's unrelated sign-off script, so
# only the backticked rule wording counts as a new marker there.
CONTRACT_MARKERS: tuple[str, ...] = (
    "ON_ERROR_STOP",
    "`pipefail`",
    "not-applicable",
    "`setval`",
)
# Text that would turn a read-only probe into a write. Nothing like it may be
# executed while a sequence association is absent or unknown.
WRITE_SQL_TOKENS: tuple[str, ...] = (
    "setval",
    "nextval",
    "create ",
    "alter ",
    "insert ",
    "update ",
    "delete ",
    "drop ",
    "truncate ",
)

# Stand-in for the SQL client. It is written into a temp directory by the
# executable tests and never contacts a database.
_STANDIN_CLIENT = r'''#!/usr/bin/env python3
"""Stand-in for psql, used only by offline contract tests; it never contacts a database.

It models the two psql behaviours the contract relies on:
* with ON_ERROR_STOP: the first failing statement makes the client exit non-zero
  immediately and no later statement runs;
* without ON_ERROR_STOP: a failing statement is reported on stderr, later
  statements still run and the client exits zero.

Sidecar files next to the SQL file drive the outcome:
  <sql>.result  canned stdout, written only when the run reaches the end of the file
  <sql>.fail    substring identifying the statement that fails
  <sql>.stderr  error text written for that statement
  <sql>.code    client exit code for the failure (default 3)
Each invocation appends one JSON line to the file named by $STANDIN_LOG.
"""
import json
import os
import sys
from pathlib import Path


def _log(record: dict) -> None:
    target = os.environ.get("STANDIN_LOG")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def main() -> int:
    args = sys.argv[1:]
    on_error_stop = False
    sql_file = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "-v" and index + 1 < len(args):
            index += 1
            on_error_stop = args[index] == "ON_ERROR_STOP=1"
        elif arg.startswith("--variable="):
            on_error_stop = arg == "--variable=ON_ERROR_STOP=1"
        elif arg in ("-f", "--file") and index + 1 < len(args):
            index += 1
            sql_file = args[index]
        elif arg.startswith("--file="):
            sql_file = arg.split("=", 1)[1]
        index += 1
    record = {"sql_file": sql_file, "on_error_stop": on_error_stop,
              "executed": [], "exit_code": None}
    path = Path(sql_file) if sql_file else None
    if path is None or not path.is_file():
        sys.stderr.write("psql: could not read from input file\n")
        record["exit_code"] = 2
        _log(record)
        return 2

    def sidecar(suffix: str) -> str | None:
        candidate = path.with_name(path.name + suffix)
        return candidate.read_text(encoding="utf-8") if candidate.is_file() else None

    fail_marker = (sidecar(".fail") or "").strip()
    error_text = (sidecar(".stderr") or "").strip() or (
        'column "%s" does not exist' % fail_marker
    )
    try:
        failure_code = int((sidecar(".code") or "3").strip())
    except ValueError:
        failure_code = 3
    statements = [chunk.strip() for chunk in path.read_text(encoding="utf-8").split(";")]
    exit_status = 0
    for number, statement in enumerate(statements, 1):
        if not statement or statement.startswith("--"):
            continue
        if fail_marker and fail_marker in statement:
            sys.stderr.write("psql:%s:%d: ERROR:  %s\n" % (path.name, number, error_text))
            if on_error_stop:
                record["exit_code"] = failure_code
                record["stopped_at"] = number
                _log(record)
                return failure_code
            exit_status = 0  # psql default: report the error and keep going
            continue
        record["executed"].append(statement)
    result = sidecar(".result")
    if result is not None:
        sys.stdout.write(result)
    record["exit_code"] = exit_status
    _log(record)
    return exit_status


if __name__ == "__main__":
    sys.exit(main())
'''


def _line_index(lines: list[str], prefix: str, start: int = 0) -> int | None:
    return next((i for i in range(start, len(lines)) if lines[i].startswith(prefix)), None)


def _fenced_block_end(lines: list[str], start: int) -> int | None:
    """Index of the first closing fence (a bare ``` line) after ``start``."""
    return next((i for i in range(start + 1, len(lines)) if lines[i].strip() == "```"), None)


class _AuthorizedDevDbDocs:
    """Documents shared by the two test classes below; has no tests of its own."""

    @classmethod
    def setUpClass(cls) -> None:
        for path in (CONTRACT, PROTOCOL, SKILL_MD, SHARED_SCHEMA, COMPAT):
            if not path.is_file():
                raise unittest.SkipTest(
                    f"contract source not found: {path}; cross-file check unavailable "
                    "(not silently passed)"
                )
        cls.contract = _read(CONTRACT)
        cls.contract_lines = cls.contract.splitlines()
        cls.contract_section = _section(cls.contract, AUTHORIZED_CONTRACT_SECTION)
        cls.protocol = _read(PROTOCOL)
        cls.protocol_lines = cls.protocol.splitlines()
        cls.skill_md = _read(SKILL_MD)
        cls.compat = _load_compat()
        cls.ledger_schema = json.loads(_read(SHARED_SCHEMA))["properties"][
            "authorized_dev_db_verification"
        ]["properties"]

    def _block(self, marker: str) -> str:
        """The fenced protocol block that contains ``marker`` (verbatim text)."""
        self.assertTrue(
            any(marker in ln for ln in self.protocol_lines),
            f"execution-protocol.md has no line with {marker!r}",
        )
        return _fenced_block_containing(self.protocol_lines, marker)

    def _protocol_slice(self, start_prefix: str, end_prefix: str) -> tuple[int, int]:
        lines = self.protocol_lines
        start = _line_index(lines, start_prefix)
        end = _line_index(lines, end_prefix, (start or 0) + 1)
        self.assertIsNotNone(start, f"protocol line missing: {start_prefix}")
        self.assertIsNotNone(end, f"protocol line missing: {end_prefix}")
        return start, end

    def _authorized_protocol_ranges(self) -> list[tuple[int, int]]:
        """[start, end) line ranges of the authorized-dev-db regions of the protocol."""
        lines = self.protocol_lines
        item13 = _line_index(lines, "- [ ] 13. ")
        self.assertIsNotNone(item13, "protocol preflight item 13 missing")
        item13_end = _fenced_block_end(lines, item13)
        self.assertIsNotNone(item13_end, "preflight checklist fence not closed")
        ranges = [(item13, item13_end), self._protocol_slice(
            "**authorized-dev-db-verification 执行纪律", "**实现模式执行循环**"
        )]
        for i, ln in enumerate(lines):
            if ln.startswith("- [ ] authorized-dev-db-verification 包的回执分支") or ln.startswith(
                "| 授权 dev 库"
            ):
                ranges.append((i, i + 1))
        return ranges


class AuthorizedDevDbSqlFailClosedTextTest(_AuthorizedDevDbDocs, unittest.TestCase):
    """Pins the v2.5 rules in the contract and the protocol, and their scope."""

    def test_contract_states_per_statement_fail_closed(self) -> None:
        for fragment in (
            "ON_ERROR_STOP",
            "`pipefail`",
            "`tee`",
            "不继续执行后续 statement",
            "立即停止后续核验单元与全部写动作",
            "不可覆盖",
            "不得由修正后重跑覆盖",
            "无自动回滚或补偿",
            "离线语法检查",
            "不扩大查询范围",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, self.contract_section)
        self.assertTrue(
            any(ln.startswith("| v2.5 |") for ln in self.contract_lines),
            "contract version table has no v2.5 row",
        )

    def test_contract_states_conditional_sequence_check(self) -> None:
        for fragment in (
            "`not-applicable`",
            "`setval`",
            "存在关联",
            "不存在关联",
            "关联未知",
            "低于下限",
            "不得按不存在处理",
            "不得推断通过",
            "仅在关联查询成功且明确无关联时成立",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, self.contract_section)

    def test_fail_closed_rules_are_scoped_to_the_authorized_dev_db_branch(self) -> None:
        protocol_ranges = self._authorized_protocol_ranges()
        for number, line in enumerate(self.protocol_lines, 1):
            for marker in PROTOCOL_MARKERS:
                if marker in line:
                    self.assertTrue(
                        any(start <= number - 1 < end for start, end in protocol_ranges),
                        f"{marker!r} outside the authorized-dev-db regions at "
                        f"execution-protocol.md:{number}",
                    )
        lines = self.contract_lines
        start = _line_index(lines, "## " + AUTHORIZED_CONTRACT_SECTION)
        end = _line_index(lines, "## ", (start or 0) + 1)
        self.assertIsNotNone(start)
        self.assertIsNotNone(end)
        for number, line in enumerate(lines, 1):
            for marker in CONTRACT_MARKERS:
                if marker in line:
                    self.assertTrue(
                        start <= number - 1 < end or line.startswith("| v2.5 |"),
                        f"{marker!r} outside the authorized-dev-db section at "
                        f"implementation-package.md:{number}",
                    )
        # The permission templates of the other verification modes stay free of the rules.
        for heading in (READONLY_TEMPLATE_HEADING, CONTROLLED_TEMPLATE_HEADING):
            with self.subTest(template=heading):
                block = _fenced_block_containing(self.protocol_lines, heading)
                for marker in PROTOCOL_MARKERS:
                    self.assertNotIn(marker, block)
        controlled_start, controlled_end = self._protocol_slice(
            "**受控核验执行纪律", "**authorized-dev-db-verification 执行纪律"
        )
        controlled = "\n".join(self.protocol_lines[controlled_start:controlled_end])
        for marker in PROTOCOL_MARKERS:
            self.assertNotIn(marker, controlled)

    def test_preflight_requires_error_closure_declaration_and_stop_rule(self) -> None:
        lines = self.protocol_lines
        start = _line_index(lines, "- [ ] 13. ")
        end = _fenced_block_end(lines, start)
        self.assertIsNotNone(start)
        self.assertIsNotNone(end)
        item = lines[start:end]
        plan = [ln for ln in item if "⑧" in ln]
        self.assertEqual(len(plan), 1, plan)
        for fragment in ("只读核验单元", "ON_ERROR_STOP", "pipefail"):
            self.assertIn(fragment, plan[0])
        stop = [ln for ln in item if ln.strip().startswith("⑫")]
        self.assertEqual(len(stop), 1, stop)
        for fragment in ("只读 SQL 单元闭锁", "sequence 条件式核验", "立即停止", "不得重跑"):
            self.assertIn(fragment, stop[0])

    def test_execution_discipline_states_closure_properties_and_sequence_table(self) -> None:
        start, end = self._protocol_slice(
            "**authorized-dev-db-verification 执行纪律", "**实现模式执行循环**"
        )
        discipline = "\n".join(self.protocol_lines[start:end])
        for fragment in (
            "**只读 SQL 单元闭锁（fail closed，契约 v2.5）**",
            "客户端错误闭锁",
            "管道失败传播",
            "不推断成功",
            "证据按单元绑定",
            "调用纪律",
            "`set -euo pipefail`",
            "离线语法检查",
            "不扩大查询范围",
            "不以修正后重跑覆盖原失败证据",
            "**sequence 条件式核验（契约 v2.5）**",
            "仅在关联查询成功且明确无关联时成立",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, discipline)
        # The decision table is indented under its bullet, so strip before parsing.
        rows = [
            [c.strip() for c in ln.strip().strip("|").split("|")]
            for ln in discipline.splitlines()
            if ln.strip().startswith("|")
        ]
        rows = [r for r in rows if not all(c.startswith("---") for c in r)]
        self.assertEqual([[c for c in r[1:2]] for r in rows[1:]],
                         [["present（存在关联 sequence）"], ["absent（无关联 sequence）"], ["unknown"]], rows)
        for fragment in ("低于下限", "`not-applicable`", "`setval`", "不得按 absent 处理，不得推断通过"):
            self.assertIn(fragment, " ".join(cell for row in rows for cell in row))

    def test_reference_blocks_are_closed_and_distinct(self) -> None:
        reference = self._block(REFERENCE_FORM_MARKER)
        for fragment in (
            "set -o pipefail",
            "-v ON_ERROR_STOP=1",
            "-X",
            "-At",
            "| tee ",
            'mkdir -p -- "$EVIDENCE_ROOT" || return 77',
            '[ -e "$dir" ] && return 78',
            'mkdir -- "$dir" || return 77',
            'sha256sum',
            '"$dir/command"',
            '"$dir/stderr"',
            '"$dir/stdout"',
            '"$dir/exit_code"',
            "unit_value() {",
            "sequence_state() {",
            "sequence_floor() {",
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, reference)
        call_form = self._block(SEQUENCE_CALL_MARKER)
        self.assertNotEqual(reference, call_form)
        self.assertEqual(call_form.count("'<下限>'"), 1, call_form)
        for fragment in ("present)", "absent)", "sequence_floor ", "not-applicable", "setval",
                         "*)", "unexpected sequence_state", "exit 1 ;;"):
            self.assertIn(fragment, call_form)

    def test_rejection_table_covers_masked_sql_failure_and_unknown_sequence(self) -> None:
        rows = _table_rows(_section(self.protocol, "常见拒绝原因表"))
        masked = [r for r in rows if r[0].startswith("授权 dev 库只读 SQL")]
        self.assertEqual(len(masked), 1, [r[0] for r in rows])
        for fragment in ("ON_ERROR_STOP", "pipefail", "tee", "立即停止", "不得重跑",
                         "不以修正后重跑覆盖原失败证据"):
            self.assertIn(fragment, " ".join(masked[0]))
        unknown = [r for r in rows if r[0].startswith("授权 dev 库 sequence")]
        self.assertEqual(len(unknown), 1, [r[0] for r in rows])
        for fragment in ("failed/blocked", "不得按不存在处理", "`setval`"):
            self.assertIn(fragment, " ".join(unknown[0]))

    def test_return_branch_maps_unit_evidence_and_sequence_state(self) -> None:
        item = [ln for ln in self.protocol_lines
                if ln.startswith("- [ ] authorized-dev-db-verification 包的回执分支")]
        self.assertEqual(len(item), 1)
        for fragment in (
            "`commands`",
            "`evidence_hashes`",
            "`observations`",
            "`exit_code`",
            "sequence_applicability",
            "`not-applicable`",
            "不得被后续记录替换",
        ):
            self.assertIn(fragment, item[0])
        # The existing shared ledger fields carry the evidence; no schema change is implied.
        for field in ("commands", "observations", "evidence_hashes", "findings"):
            self.assertIn(field, self.ledger_schema)
        for field in ("commands", "observations", "evidence_hashes"):
            self.assertTrue(
                self.ledger_schema[field]["items"].get("additionalProperties"),
                f"{field} items must allow the per-unit evidence keys",
            )

    def test_skill_md_does_not_duplicate_sql_command_forms(self) -> None:
        for marker in ("ON_ERROR_STOP", "pipefail", "psql", "sql_unit", "setval", "sequence_state"):
            self.assertNotIn(marker, self.skill_md)
        route = [ln for ln in self.skill_md.splitlines()
                 if f"`execution_mode: {AUTHORIZED_MODE}`" in ln]
        self.assertEqual(len(route), 1)
        self.assertIn("execution-protocol.md", route[0])

    def test_protocol_header_points_at_contract_v2_5(self) -> None:
        header = [ln for ln in self.protocol_lines if ln.startswith("> 契约权威：")]
        self.assertEqual(len(header), 1)
        self.assertIn("v2.5", header[0])


class AuthorizedDevDbSqlFailClosedExecutionTest(_AuthorizedDevDbDocs, unittest.TestCase):
    """Executes the protocol's reference command form against a stand-in SQL client.

    Real PostgreSQL / ``psql`` behaviour is not exercised: the stand-in only
    models stop-at-first-error (``ON_ERROR_STOP``) and ``NULL`` rendered as an
    empty line under ``-At``.
    """

    def setUp(self) -> None:
        if shutil.which("bash") is None or shutil.which("sha256sum") is None:
            raise unittest.SkipTest(
                "bash or sha256sum unavailable: the reference command form cannot be "
                "executed here (not silently passed)"
            )
        self._new_sandbox()

    def _new_sandbox(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="sql-fail-closed-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sql_dir = self.root / "sql"
        self.sql_dir.mkdir()
        self.standin = self.root / "standin_psql.py"
        self.standin.write_text(_STANDIN_CLIENT, encoding="utf-8")
        self.marker = self.root / "write-action-ran"  # stands in for the sole write action
        self.log = self.root / "standin.log"

    def _sql(self, name: str, text: str, **sidecars: Any) -> Path:
        path = self.sql_dir / name
        path.write_text(text, encoding="utf-8")
        for suffix, value in sidecars.items():
            path.with_name(f"{name}.{suffix}").write_text(str(value), encoding="utf-8")
        return path

    def _run(self, body: str, label: str = "run") -> tuple[subprocess.CompletedProcess[str], Path]:
        """Run a ``set -euo pipefail`` driver: reference block, overrides, then ``body``."""
        evidence = self.evidence_root / label
        script = self.root / f"driver-{label}.sh"
        script.write_text(
            "\n".join(
                [
                    "set -euo pipefail",
                    self._block(REFERENCE_FORM_MARKER),
                    'EVIDENCE_ROOT="$1"; SQL_DIR="$2"; WRITE_MARKER="$5"',
                    'SQL_CLIENT=("%s" "$3" -h db.example.invalid -U reader -d example_db)'
                    % sys.executable,
                    'export STANDIN_LOG="$4"',
                    body,
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        proc = subprocess.run(
            ["bash", str(script), str(evidence), str(self.sql_dir), str(self.standin),
             str(self.log), str(self.marker)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
        )
        return proc, evidence

    @property
    def evidence_root(self) -> Path:
        return self.root / "evidence"

    def _standin_calls(self) -> list[dict[str, Any]]:
        if not self.log.is_file():
            return []
        return [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines() if ln]

    def _unit_file(self, evidence: Path, unit: str, name: str) -> str:
        return (evidence / unit / name).read_text(encoding="utf-8")

    def _tree_hashes(self, evidence: Path) -> dict[str, str]:
        return {
            str(path.relative_to(evidence)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(evidence.rglob("*"))
            if path.is_file()
        }

    def _sequence_fixtures(
        self, assoc: str | None = None, value: str | None = None, **assoc_sidecars: Any
    ) -> None:
        assoc_sidecars = dict(assoc_sidecars)
        if assoc is not None:
            assoc_sidecars["result"] = assoc
        self._sql("seq-assoc.sql", "SELECT pg_get_serial_sequence('<table>', '<column>');\n",
                  **assoc_sidecars)
        value_sidecars = {"result": value} if value is not None else {}
        self._sql("seq-value.sql", "SELECT last_value FROM <sequence>;\n", **value_sidecars)

    def _sequence_body(self, floor: str = "100") -> str:
        call_form = self._block(SEQUENCE_CALL_MARKER)
        self.assertEqual(call_form.count("'<下限>'"), 1, call_form)
        return call_form.replace("'<下限>'", f"'{floor}'") + '\n: > "$WRITE_MARKER"'

    def _sequence_state_of(self, unit_dir: Path) -> tuple[int, str]:
        """Classify an existing unit directory with the documented ``sequence_state``."""
        rc_file = self.root / "classify.rc"
        script = self.root / "classify.sh"
        script.write_text(
            "\n".join(
                [
                    "set -uo pipefail",
                    self._block(REFERENCE_FORM_MARKER),
                    f'sequence_state "{unit_dir}"',
                    f'printf \'%s\\n\' "$?" > "{rc_file}"',
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=60)
        return int(rc_file.read_text(encoding="utf-8").strip()), (
            unit_dir / "sequence_state"
        ).read_text(encoding="utf-8")

    # --- acceptance 1: a failing statement fails the unit and stops the run ----

    def test_sql_failure_fails_the_unit_and_stops_later_units_and_the_write_action(self) -> None:
        self._sql("u01-identity.sql",
                  "SELECT no_such_column FROM identity;\nSELECT current_database();\n",
                  result="example_db\n", fail="no_such_column")
        self._sql("u02-after.sql", "SELECT count(*) FROM t;\n", result="42\n")
        proc, evidence = self._run(
            'sql_unit u01-identity "$SQL_DIR/u01-identity.sql"\n'
            ': > "$WRITE_MARKER"\n'
            'sql_unit u02-after "$SQL_DIR/u02-after.sql"\n'
        )
        self.assertEqual(proc.returncode, 3, proc.stderr)  # the client's exit code
        self.assertFalse(self.marker.exists(), "write action ran after a failed unit")
        self.assertFalse((evidence / "u02-after").exists(), "a later unit ran after a failure")
        self.assertEqual(self._unit_file(evidence, "u01-identity", "exit_code"), "3\n")
        self.assertIn('column "no_such_column" does not exist',
                      self._unit_file(evidence, "u01-identity", "stderr"))
        calls = self._standin_calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(calls[0]["executed"], [], "statements after the failing one ran")

    def test_on_error_stop_is_mandatory_and_stops_the_client_at_the_first_error(self) -> None:
        for fragment in ("-X", "-v ON_ERROR_STOP=1", "-At"):
            self.assertIn(fragment, self._block(REFERENCE_FORM_MARKER))
        sql = self._sql("u01-identity.sql",
                        "SELECT no_such_column FROM identity;\nSELECT current_database();\n",
                        result="example_db\n", fail="no_such_column")

        def direct(*flags: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, str(self.standin), "-X", *flags, "-At", "-f", str(sql)],
                capture_output=True, text=True, errors="replace", timeout=60,
                env={**os.environ, "STANDIN_LOG": str(self.log)},
            )

        # Negative control: without ON_ERROR_STOP the error is reported, later
        # statements still run and the client exits zero.
        masked = direct()
        self.assertEqual(masked.returncode, 0, masked.stderr)
        self.assertIn("example_db", masked.stdout)
        self.assertIn("ERROR", masked.stderr)
        self.assertEqual(self._standin_calls()[-1]["executed"], ["SELECT current_database()"])
        stopped = direct("-v", "ON_ERROR_STOP=1")
        self.assertEqual(stopped.returncode, 3, stopped.stderr)
        self.assertEqual(stopped.stdout, "")
        self.assertEqual(self._standin_calls()[-1]["executed"], [])

    # --- acceptance 2: tee success does not mask the client failure ------------

    def test_client_failure_behind_a_successful_tee_keeps_the_client_exit_code(self) -> None:
        self._sql("u01-identity.sql", "SELECT no_such_column FROM identity;\n", fail="no_such_column")
        closed, evidence = self._run(
            'sql_unit u01-identity "$SQL_DIR/u01-identity.sql"\n: > "$WRITE_MARKER"\n',
            label="closed",
        )
        self.assertEqual(closed.returncode, 3, closed.stderr)  # tee exited zero; the client did not
        self.assertFalse(self.marker.exists())
        self.assertTrue((evidence / "u01-identity" / "stdout").exists(), "tee wrote no stdout evidence")
        self.assertIn('column "no_such_column" does not exist',
                      self._unit_file(evidence, "u01-identity", "stderr"))
        # Negative control: same client behind the same tee without pipefail.
        control, control_evidence = self._run(
            'rc=0; dir="$EVIDENCE_ROOT/control"\n'
            'mkdir -p -- "$EVIDENCE_ROOT" && mkdir -- "$dir"\n'
            '( set +o pipefail; "${SQL_CLIENT[@]}" -X -v ON_ERROR_STOP=1 -At '
            '-f "$SQL_DIR/u01-identity.sql" 2> "$dir/stderr" | tee "$dir/stdout" ) || rc=$?\n'
            'printf \'%s\\n\' "$rc" > "$dir/exit_code"\n'
            ': > "$WRITE_MARKER"\n',
            label="control",
        )
        self.assertEqual(control.returncode, 0, control.stderr)
        self.assertEqual(self._unit_file(control_evidence, "control", "exit_code"), "0\n")
        self.assertIn("ERROR", self._unit_file(control_evidence, "control", "stderr"))
        self.assertTrue(self.marker.exists(), "without pipefail the masked failure lets the run go on")

    # --- acceptance 3: evidence is bound per unit and never overwritten --------

    def test_unit_evidence_binds_command_streams_exit_code_and_hashes(self) -> None:
        sql = self._sql("u01-before.sql", "SELECT count(*) FROM t;\n", result="42\n")
        proc, evidence = self._run(
            'sql_unit u01-before "$SQL_DIR/u01-before.sql"\n: > "$WRITE_MARKER"\n'
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.marker.exists())
        unit = evidence / "u01-before"
        self.assertEqual(sorted(p.name for p in unit.iterdir()),
                         ["command", "exit_code", "sha256sums", "stderr", "stdout"])
        self.assertEqual((unit / "exit_code").read_text(encoding="utf-8"), "0\n")
        self.assertEqual((unit / "stdout").read_text(encoding="utf-8"), "42\n")
        self.assertEqual((unit / "stderr").read_text(encoding="utf-8"), "")
        command = (unit / "command").read_text(encoding="utf-8")
        self.assertIn("-v ON_ERROR_STOP=1", command)
        self.assertIn(str(sql), command)
        listed: dict[str, str] = {}
        for line in (unit / "sha256sums").read_text(encoding="utf-8").splitlines():
            digest, name = line.split(None, 1)
            listed[name.strip()] = digest
        self.assertEqual(sorted(listed), ["command", "exit_code", "stderr", "stdout"])
        for name, digest in listed.items():
            self.assertEqual(
                hashlib.sha256((unit / name).read_bytes()).hexdigest(), digest, name
            )

    def test_failed_evidence_is_not_overwritten_by_a_repeated_unit(self) -> None:
        self._sql("u01-identity.sql", "SELECT no_such_column FROM identity;\n", fail="no_such_column")
        self._sql("u01-identity-corrected.sql", "SELECT 1;\n", result="1\n")
        self._sql("u02-sibling.sql", "SELECT count(*) FROM t;\n", result="42\n")
        first, evidence = self._run(
            'sql_unit u01-identity "$SQL_DIR/u01-identity.sql" '
            '|| printf \'%s\\n\' "$?" > "$WRITE_MARKER"\n'
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(self.marker.read_text(encoding="utf-8"), "3\n")
        self.assertEqual(self._unit_file(evidence, "u01-identity", "exit_code"), "3\n")
        before = {k: v for k, v in self._tree_hashes(evidence).items() if k.startswith("u01-identity")}
        # Same unit identifier, corrected SQL: must be refused, not run.
        second, _ = self._run(
            'sql_unit u01-identity "$SQL_DIR/u01-identity-corrected.sql"\n'
        )
        self.assertEqual(second.returncode, 78, second.stderr)  # 78 = unit directory already exists
        self.assertEqual(self._tree_hashes(evidence), before, "failed evidence was changed")
        self.assertEqual(len(self._standin_calls()), 1, "the client ran again for the same unit")
        # The refusal is unit-specific: a different unit in the same evidence root still runs.
        sibling, _ = self._run('sql_unit u02-sibling "$SQL_DIR/u02-sibling.sql"\n')
        self.assertEqual(sibling.returncode, 0, sibling.stderr)
        self.assertEqual(self._unit_file(evidence, "u02-sibling", "exit_code"), "0\n")
        after = self._tree_hashes(evidence)
        self.assertEqual(
            {k: v for k, v in after.items() if k.startswith("u01-identity")}, before,
            "refused unit evidence changed while a sibling unit ran",
        )

    # --- acceptance 4-6: sequence present / absent / unknown --------------------

    def test_sequence_present_passes_at_or_above_the_floor(self) -> None:
        for label, value in (("above", "250\n"), ("at", "100\n")):
            with self.subTest(case=label):
                self._new_sandbox()
                self._sequence_fixtures(assoc="public.example_id_seq\n", value=value)
                proc, evidence = self._run(self._sequence_body(floor="100"), label=label)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertTrue(self.marker.exists())
                self.assertEqual(self._unit_file(evidence, "s1-seq-assoc", "sequence_state"), "present\n")
                self.assertEqual(
                    self._unit_file(evidence, "s1-seq-assoc", "sequence_name"),
                    "public.example_id_seq\n",
                )
                self.assertEqual(self._unit_file(evidence, "s2-seq-value", "sequence_floor"), "passed\n")

    def test_sequence_present_below_the_floor_fails_and_stops(self) -> None:
        self._sequence_fixtures(assoc="public.example_id_seq\n", value="90\n")
        proc, evidence = self._run(self._sequence_body(floor="100"))
        self.assertNotEqual(proc.returncode, 0, "a value below the floor must fail")
        self.assertFalse(self.marker.exists())
        self.assertEqual(self._unit_file(evidence, "s2-seq-value", "sequence_floor"), "below-floor\n")

    def test_sequence_absent_records_not_applicable_without_write_sql(self) -> None:
        self._sequence_fixtures(assoc="\n")
        proc, evidence = self._run(self._sequence_body())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.marker.exists())
        self.assertEqual(self._unit_file(evidence, "s1-seq-assoc", "sequence_state"),
                         "absent\nnot-applicable\n")
        self.assertEqual([p.name for p in evidence.iterdir()], ["s1-seq-assoc"],
                         "no value query or repair SQL may follow an absent association")
        calls = self._standin_calls()
        self.assertEqual([Path(c["sql_file"]).name for c in calls], ["seq-assoc.sql"])
        for statement in (stmt for call in calls for stmt in call["executed"]):
            lowered = statement.lower()
            for token in WRITE_SQL_TOKENS:
                self.assertNotIn(token, lowered, statement)

    def test_sequence_unknown_is_blocked_and_never_recorded_as_absent(self) -> None:
        cases: dict[str, dict[str, Any]] = {
            "permission-denied": {
                "fail": "pg_get_serial_sequence",
                "stderr": "permission denied for function pg_get_serial_sequence",
                "code": 3,
            },
            "zero-rows": {"assoc": ""},
            "two-rows": {"assoc": "public.a_seq\npublic.b_seq\n"},
        }
        for label, spec in cases.items():
            with self.subTest(case=label):
                self._new_sandbox()
                self._sequence_fixtures(value="250\n", **spec)
                proc, evidence = self._run(self._sequence_body())
                self.assertNotEqual(proc.returncode, 0, "an unknown association must stop the run")
                self.assertFalse(self.marker.exists())
                code, state = self._sequence_state_of(evidence / "s1-seq-assoc")
                self.assertNotEqual(code, 0)
                self.assertEqual(state, "unknown\n")
                self.assertNotIn("absent", state)
                self.assertNotIn("not-applicable", state)
                self.assertFalse((evidence / "s2-seq-value").exists(), "a value query ran")
        with self.subTest(case="unreadable-value"):
            self._new_sandbox()
            self._sequence_fixtures(assoc="public.example_id_seq\n", value="not-a-number\n")
            proc, evidence = self._run(self._sequence_body())
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(self.marker.exists())
            self.assertEqual(self._unit_file(evidence, "s1-seq-assoc", "sequence_state"), "present\n")
            self.assertEqual(self._unit_file(evidence, "s2-seq-value", "sequence_floor"), "unknown\n")

    # --- existing return fields can carry the evidence --------------------------

    def test_stand_in_run_fits_the_existing_return_fields(self) -> None:
        self._sql("u01-before.sql", "SELECT count(*) FROM t;\n", result="42\n")
        self._sql("u02-after.sql", "SELECT no_such_column FROM effects;\n", fail="no_such_column")
        self._sql("seq-assoc.sql", "SELECT pg_get_serial_sequence('<table>', '<column>');\n",
                  fail="pg_get_serial_sequence",
                  stderr="permission denied for function pg_get_serial_sequence")
        # "|| true" keeps the driver running past failed units on purpose: this harness
        # assembles evidence for a failed-phase ledger. The protocol's rule for a real
        # run is to stop at the first failed unit (covered by the tests above).
        proc, evidence = self._run(
            'sql_unit u01-before "$SQL_DIR/u01-before.sql"\n'
            ': > "$WRITE_MARKER"\n'
            'sql_unit u02-after "$SQL_DIR/u02-after.sql" || true\n'
            'sql_unit s1-seq-assoc "$SQL_DIR/seq-assoc.sql" || true\n'
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        compat = self.compat
        resource_id = compat.AUTHORIZED_DEV_DB_RESOURCE_ID
        # The shared validator rejects some words in command text; make sure the
        # test environment itself does not put one there.
        for token in getattr(compat, "_AUTHORIZED_DEV_DB_DENIED_TEXT_TOKENS", ()):
            self.assertNotIn(token, (str(self.root) + sys.executable).lower(), token)
        commands: list[dict[str, Any]] = []
        observations: list[dict[str, Any]] = []
        evidence_hashes: list[dict[str, Any]] = []
        units = (("u01-before", "before", None), ("u02-after", "after", None),
                 ("s1-seq-assoc", "after", "unknown"))
        for unit, phase, applicability in units:
            directory = evidence / unit
            exit_code = int((directory / "exit_code").read_text(encoding="utf-8"))
            commands.append({
                "command": (directory / "command").read_text(encoding="utf-8").strip(),
                "identity": "stand-in read-only role",
                "resource_id": resource_id,
                "exit_code": exit_code,
                "unit": unit,
            })
            observation: dict[str, Any] = {
                "resource_id": resource_id, "phase": phase, "unit": unit, "exit_code": exit_code,
            }
            if applicability is not None:
                observation["sequence_applicability"] = applicability
            observations.append(observation)
            for name in ("command", "stdout", "stderr", "exit_code"):
                evidence_hashes.append({
                    "algorithm": "sha256",
                    "value": hashlib.sha256((directory / name).read_bytes()).hexdigest(),
                    "path": str(directory / name),
                    "unit": unit,
                    "kind": name,
                })
        self.assertEqual([c["exit_code"] for c in commands], [0, 3, 3])
        ledger = {
            "result": "failed",
            "consumption_point": "first-side-effect",
            "package_authorization": "stand-in package authorization",
            "target_db": {
                "cluster": compat.AUTHORIZED_DEV_DB_CLUSTER,
                "database": compat.AUTHORIZED_DEV_DB_NAME,
                "environment": compat.AUTHORIZED_DEV_DB_ENVIRONMENT,
                "identity": "stand-in database identity",
            },
            "applied_migrations": [{
                "version": compat.AUTHORIZED_DEV_DB_MIGRATION_VERSION,
                "direction": compat.AUTHORIZED_DEV_DB_MIGRATION_DIRECTION,
                "command": "stand-in migration command",
                "identity": "stand-in migration identity",
                "exit_code": 0,
            }],
            "resources": [{"resource_id": resource_id, "identity": "stand-in database identity"}],
            "commands": commands,
            "effects": [{
                "resource_id": resource_id,
                "operation": compat.AUTHORIZED_DEV_DB_EFFECT_OPERATIONS[0],
                "target": resource_id + ".<table>",
                "identity": "stand-in migration identity",
            }],
            "observations": observations,
            "cleanup": {"status": "not-required"},
            "findings": ["stand-in: an after-phase read-only unit failed; sequence association unknown"],
            "evidence_hashes": evidence_hashes,
            "limits": {"stand_in": True},
            "protected_surfaces": [{"surface": "stand-in surface", "comparison": "untouched"}],
        }
        ret = {
            "execution_mode": compat.AUTHORIZED_DEV_DB_VERIFICATION_MODE,
            "executor_protocol_version": compat.AUTHORIZED_DEV_DB_VERIFICATION_PROTOCOL_VERSION,
            "package_consumed": True,
            "pushed": False,
            "changes": [],
            "authorized_dev_db_verification": ledger,
        }
        self.assertEqual(compat.authorized_dev_db_verification_return_violations(ret), [])
        # Only existing ledger fields are used, with the shared schema's vocabularies.
        props = self.ledger_schema
        self.assertTrue(set(ledger) <= set(props), set(ledger) - set(props))
        self.assertIn(ledger["result"], props["result"]["enum"])
        self.assertIn(ledger["consumption_point"], props["consumption_point"]["enum"])
        self.assertIn("not-required", props["cleanup"]["properties"]["status"]["enum"])
        self.assertIn("untouched", props["protected_surfaces"]["items"]["properties"]["comparison"]["enum"])
        self.assertIn("sha256", props["evidence_hashes"]["items"]["properties"]["algorithm"]["enum"])
        self.assertEqual(
            sorted({o["phase"] for o in observations}),
            sorted(props["observations"]["items"]["properties"]["phase"]["enum"]),
        )


if __name__ == "__main__":
    unittest.main()
