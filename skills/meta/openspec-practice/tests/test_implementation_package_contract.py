"""Cross-file contract checks for references/implementation-package.md.

Guards the controlled-verification (v2.3) additions of
add-controlled-isolated-verification-mode:

- mode × policy 语义矩阵 structure and per-cell verdicts (fail-closed 安全关键判定逐格断言)
- 兼容默认 statement and the "no default interpretation" claim for controlled-verification
- 受控核验包 section: manifest elements, ungrantable protected surfaces,
  one-shot consumption point, executor-version release gate
- 受控核验包示例 section: positive skeleton + four fail-closed counterexamples
- 包体骨架 controlled-verification row and the v2.3 version record

Structure-aware (table/section parsing), not full-text verbatim comparison,
so wording tweaks do not break the tests; only the safety-critical
拒绝/合法 verdicts are asserted cell by cell.
"""

import json
import re
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
DOC = SKILL_DIR / "references" / "implementation-package.md"
SHARED_SCHEMA = (
    SKILL_DIR.parents[1]
    / "business"
    / "product-prd-generator"
    / "references"
    / "product-governance"
    / "implementation-return.schema.json"
)

ROW_DEFAULT = "缺省"
ROW_AUTO = "autonomous-batch"
ROW_PLAN = "plan-and-apply"
ROW_ROV = "read-only-verification"
ROW_CV = "controlled-verification"
ROW_ADB = "authorized-dev-db-verification"
ROW_UNKNOWN = "未知/null/畸形"

COL_DEFAULT = "缺省"
COL_CONSUME = "consume-existing"
COL_CREATE = "create-or-consume"
COL_NONE = "none"
COL_UNKNOWN = "未知/null/畸形"

POLICY_COLS = [COL_DEFAULT, COL_CONSUME, COL_CREATE, COL_NONE, COL_UNKNOWN]

# Verdict tokens per (row, col). "拒绝" / "合法" / "正常" are asserted verbatim;
# "解释" and "别名" mark legacy-compat default/alias cells (must NOT contain 拒绝).
MATRIX_VERDICTS = {
    ROW_DEFAULT: {
        COL_DEFAULT: "解释",
        COL_CONSUME: "正常",
        COL_CREATE: "合法",
        COL_NONE: "拒绝",
        COL_UNKNOWN: "拒绝",
    },
    ROW_AUTO: {
        COL_DEFAULT: "解释",
        COL_CONSUME: "正常",
        COL_CREATE: "合法",
        COL_NONE: "拒绝",
        COL_UNKNOWN: "拒绝",
    },
    ROW_PLAN: {
        COL_DEFAULT: "解释",
        COL_CONSUME: "正常",
        COL_CREATE: "合法",
        COL_NONE: "拒绝",
        COL_UNKNOWN: "拒绝",
    },
    ROW_ROV: {
        COL_DEFAULT: "解释",
        COL_CONSUME: "别名",
        COL_CREATE: "拒绝",
        COL_NONE: "合法",
        COL_UNKNOWN: "拒绝",
    },
    ROW_CV: {
        COL_DEFAULT: "拒绝",
        COL_CONSUME: "拒绝",
        COL_CREATE: "拒绝",
        COL_NONE: "合法",
        COL_UNKNOWN: "拒绝",
    },
    ROW_ADB: {
        COL_DEFAULT: "拒绝",
        COL_CONSUME: "拒绝",
        COL_CREATE: "拒绝",
        COL_NONE: "合法",
        COL_UNKNOWN: "拒绝",
    },
    ROW_UNKNOWN: {col: "拒绝" for col in POLICY_COLS},
}


def _split_table_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_matrix(text: str) -> tuple[list[str], dict[str, dict[str, str]]]:
    """Parse the mode × policy 语义矩阵 into {row: {col: cell}}."""
    lines = text.splitlines()
    header_idx = None
    for i, line in enumerate(lines):
        if "execution_mode" in line and "change_policy" in line and line.lstrip().startswith("|"):
            header_idx = i
            break
    assert header_idx is not None, "mode × policy matrix header not found"
    header = _split_table_row(lines[header_idx])
    body: dict[str, dict[str, str]] = {}
    for line in lines[header_idx + 2 :]:
        if not line.lstrip().startswith("|"):
            break
        cells = _split_table_row(line)
        if len(cells) != len(header):
            break
        body[cells[0]] = dict(zip(header[1:], cells[1:]))
    return header, body


def section(text: str, title: str) -> str:
    """Extract a section (##/###) body by its heading line prefix."""
    pat = re.compile(rf"^(##+)\s+{re.escape(title)}\s*$", re.MULTILINE)
    m = pat.search(text)
    assert m is not None, f"section not found: {title}"
    start = m.end()
    nxt = re.compile(r"^##\s+", re.MULTILINE).search(text, start)
    return text[start : nxt.start() if nxt else len(text)]


class ImplementationPackageContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.doc = DOC.read_text(encoding="utf-8")

    # --- 1) matrix shape -------------------------------------------------

    def test_matrix_has_seven_rows_and_five_policy_columns(self) -> None:
        header, body = parse_matrix(self.doc)
        self.assertEqual(
            [c.strip() for c in header[1:]],
            ["缺省", "`consume-existing`", "`create-or-consume`", "`none`", "未知/null/畸形"],
        )
        self.assertEqual(
            list(body),
            [
                ROW_DEFAULT,
                "`autonomous-batch`",
                "`plan-and-apply`",
                "`read-only-verification`",
                "`controlled-verification`",
                "`authorized-dev-db-verification`",
                ROW_UNKNOWN,
            ],
        )

    # --- 2) per-cell verdicts (safety-critical, asserted cell by cell) ---

    def test_matrix_cell_verdicts(self) -> None:
        _, body = parse_matrix(self.doc)
        rows = {
            ROW_DEFAULT: body[ROW_DEFAULT],
            ROW_AUTO: body["`autonomous-batch`"],
            ROW_PLAN: body["`plan-and-apply`"],
            ROW_ROV: body["`read-only-verification`"],
            ROW_CV: body["`controlled-verification`"],
            ROW_ADB: body["`authorized-dev-db-verification`"],
            ROW_UNKNOWN: body[ROW_UNKNOWN],
        }
        cols = {
            COL_DEFAULT: "缺省",
            COL_CONSUME: "`consume-existing`",
            COL_CREATE: "`create-or-consume`",
            COL_NONE: "`none`",
            COL_UNKNOWN: "未知/null/畸形",
        }
        for row_name, cols_map in rows.items():
            for col_name, col_key in cols.items():
                expected = MATRIX_VERDICTS[row_name][col_name]
                cell = cols_map[col_key]
                with self.subTest(row=row_name, col=col_name):
                    if expected == "拒绝":
                        self.assertIn("拒绝", cell)
                    elif expected == "合法":
                        self.assertIn("合法", cell)
                        self.assertFalse(
                            cell.startswith("拒绝") or "**拒绝**" in cell,
                            f"cell claims 合法 but is deny-qualified: {cell}",
                        )
                    elif expected == "正常":
                        self.assertIn("正常", cell)
                        self.assertNotIn("拒绝", cell)
                    else:  # legacy default/alias interpretation cell
                        self.assertTrue(
                            ("解释" in cell) or ("别名" in cell) or ("兼容默认" in cell),
                            f"expected legacy default/alias interpretation, got: {cell}",
                        )
                        self.assertNotIn("拒绝", cell)

    def test_controlled_verification_none_cell_requires_closed_ids_and_version(self) -> None:
        _, body = parse_matrix(self.doc)
        cell = body["`controlled-verification`"]["`none`"]
        self.assertIn("allowed_change_ids", cell)
        self.assertIn("[]", cell)
        self.assertIn("executor_protocol_version", cell)

    # --- 3) compatibility defaults ---------------------------------------

    def test_legacy_default_and_no_default_for_controlled(self) -> None:
        self.assertRegex(
            self.doc,
            r"包体未写这两个字段时，按\s*`autonomous-batch`\s*\+\s*`consume-existing`\s*解释",
        )
        _, body = parse_matrix(self.doc)
        cv_default = body["`controlled-verification`"]["缺省"]
        self.assertIn("拒绝", cv_default)
        self.assertIn("无缺省解释", cv_default)

    # --- 4) 受控核验包 section --------------------------------------------

    def test_controlled_section_manifest_elements(self) -> None:
        sec = section(self.doc, "受控核验包（controlled-verification，v2.3）")
        for kw in [
            "资源",
            "可弃置",
            "隔离",
            "命令与身份",
            "禁通配符",
            "定量上限",
            "保护资源",
            "前后观测",
            "清理与回读",
            "停止条件",
        ]:
            self.assertIn(kw, sec, f"manifest element keyword missing: {kw}")

    def test_controlled_section_ungrantable_surfaces(self) -> None:
        sec = section(self.doc, "受控核验包（controlled-verification，v2.3）")
        for kw in [
            "产品代码与测试写入",
            "OpenSpec",
            "业务库写入",
            "既有用户/权限行",
            "提权",
            "commit/archive/spec sync/push",
            "docs 写入",
        ]:
            self.assertIn(kw, sec, f"protected-surface keyword missing: {kw}")

    def test_controlled_section_one_shot_consumption(self) -> None:
        sec = section(self.doc, "受控核验包（controlled-verification，v2.3）")
        self.assertIn("首个已申报副作用或运行时启动", sec)
        self.assertIn("package_consumed=false", sec)
        self.assertIn("不得重跑", sec)

    def test_controlled_section_return_ledger_fields(self) -> None:
        sec = section(self.doc, "受控核验包（controlled-verification，v2.3）")
        for kw in [
            "changes=[]",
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
            "deviations",
            "blocking_stage",
        ]:
            self.assertIn(kw, sec, f"return ledger keyword missing: {kw}")
        self.assertIn("effects` 为空", sec)

    def test_controlled_section_release_gate(self) -> None:
        sec = section(self.doc, "受控核验包（controlled-verification，v2.3）")
        self.assertIn("executor_protocol_version", sec)
        self.assertIn("不得 release", sec)
        self.assertIn("签发与发布门禁", sec)
        self.assertIn("不得静默变更", sec)

    def test_release_gate_referenced_from_signoff_check(self) -> None:
        signoff = section(self.doc, "签发路径检查")
        self.assertIn("签发与发布门禁", signoff)
        self.assertIn("controlled-verification", signoff)

    # --- 5) examples section ----------------------------------------------

    def test_examples_section_positive_skeleton(self) -> None:
        sec = section(self.doc, "受控核验包示例")
        self.assertIn("isolated_effects", sec)
        for kw in [
            "<disposable-test-db>",
            "<batch-role>",
            "disposable_proof",
            "isolation_proof",
            "limits",
            "protected_surfaces",
            "before",
            "after",
            "cleanup",
            "readback",
            "stop_conditions",
            "executor_protocol_version",
        ]:
            self.assertIn(kw, sec, f"positive skeleton keyword missing: {kw}")
        # terminology consistency: schema/protocol keys, no legacy id:/on: keys
        for kw in ["resource_id", "operation", "target"]:
            self.assertIn(kw, sec, f"skeleton key missing: {kw}")
        self.assertNotRegex(sec, r"(?m)^\s*-\s+id:\s")
        self.assertNotRegex(sec, r"(?m)^\s*-\s+on:\s")
        self.assertIn("真实库名", sec)
        self.assertIn("角色名、端口", sec)
        # no product-real identifiers smuggled into the shared skeleton
        for banned in ["lanlnk", "lnkcre", "lnkcrm", "lnkreport", "postgres-shared"]:
            self.assertNotIn(banned, sec)

    def test_examples_section_fail_closed_counterexamples(self) -> None:
        sec = section(self.doc, "受控核验包示例")
        for kw in [
            "通配/无界",
            "业务库",
            "未在清单显式授予",
            "executor_protocol_version` 缺失",
            "不支持",
        ]:
            self.assertIn(kw, sec, f"fail-closed counterexample keyword missing: {kw}")
        self.assertIn("在任何带副作用的命令执行前拒绝", sec)
        self.assertIn("连接前即停", sec)

    # --- cross-file alignment with shared implementation-return schema ----

    def _load_shared_schema_cv(self) -> dict:
        if not SHARED_SCHEMA.is_file():
            self.skipTest(
                f"shared schema not found at {SHARED_SCHEMA}; "
                "cross-file alignment check unavailable (not silently passed)"
            )
        schema = json.loads(SHARED_SCHEMA.read_text(encoding="utf-8"))
        cv = schema["properties"]["controlled_verification"]["properties"]
        return cv

    def test_result_and_consumption_point_vocab_match_shared_schema(self) -> None:
        cv = self._load_shared_schema_cv()
        sec = section(self.doc, "受控核验包（controlled-verification，v2.3）")
        clause4 = next(
            (ln for ln in sec.splitlines() if "一次性消费窗口与核验回执" in ln), None
        )
        self.assertIsNotNone(clause4, "clause 4 not found")
        result_enum = cv["result"]["enum"]
        consumption_enum = cv["consumption_point"]["enum"]
        for field, schema_enum in [
            ("result", result_enum),
            ("consumption_point", consumption_enum),
        ]:
            for value in schema_enum:
                self.assertIn(f"`{value}`", clause4, f"{field} value `{value}` missing from doc clause 4")
        # doc must not use off-enum result values (e.g. "succeeded")
        result_clause = re.search(r"result`（([^）]*)）", clause4)
        assert result_clause is not None
        doc_result_values = set(re.findall(r"`([a-z-]+)`", result_clause.group(1)))
        self.assertLessEqual(doc_result_values, set(result_enum))
        # 括注内以「；」分隔取值与说明，取值段止于首个「；」或闭合括号。
        consumption_clause = re.search(r"consumption_point`（([^；）]*)", clause4)
        assert consumption_clause is not None
        doc_consumption_values = set(re.findall(r"`([a-z-]+)`", consumption_clause.group(1)))
        self.assertLessEqual(doc_consumption_values, set(consumption_enum))

    def test_ledger_fields_exist_in_shared_schema(self) -> None:
        cv = self._load_shared_schema_cv()
        sec = section(self.doc, "受控核验包（controlled-verification，v2.3）")
        clause4 = next(
            (ln for ln in sec.splitlines() if "一次性消费窗口与核验回执" in ln), None
        )
        assert clause4 is not None
        for field in [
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
        ]:
            self.assertIn(field, cv, f"{field} missing from schema controlled_verification")
            self.assertIn(f"`{field}`", clause4, f"{field} missing from doc clause 4")
        for field in ["blocking_stage", "deviations"]:
            self.assertIn(field, cv, f"{field} missing from schema controlled_verification")
            self.assertIn(f"`{field}`", clause4, f"{field} missing from doc clause 4")

    # --- 6) package skeleton row and version record -----------------------

    def test_package_skeleton_controlled_row(self) -> None:
        sec = section(self.doc, "包体骨架（复制后填写）")
        self.assertIn("controlled-verification 专用行", sec)
        self.assertIn("executor_protocol_version", sec)
        self.assertIn("allowed_change_ids: []", sec)

    def test_version_record_v2_3(self) -> None:
        sec = section(self.doc, "版本")
        m = re.search(r"^\|\s*v2\.3\s*\|", sec, re.MULTILINE)
        self.assertIsNotNone(m, "v2.3 version record row missing")
        self.assertIn("controlled-verification", sec)


if __name__ == "__main__":
    unittest.main()
