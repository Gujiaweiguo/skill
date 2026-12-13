# product-prd-generator

## Purpose

通用产品 PRD 生成 Skill。以现有代码库作为产品基线，结合客户需求、竞品资料、手册、蓝图、
截图和图片证据，生成统一功能清单、差距分析和内部产品 PRD。适用于商管/会员/CRM/供应链等多业务系统，
并支持多产品（商管系统 / langchat / LnkChatBI）配置化扩展。

> **Path 迁移说明**：本 spec 原 delta 引用 `$LANLNK_BASE/out/prd/<project>/output/ontology.yaml`
> 作为项目级配置路径。自 document-control-plane 迁移（commits `73d534e` / `b2611ff`）后，
> 项目级配置的权威路径变为 `$LANLNK_BASE/30-products/<canonical-dir>/ontology.yaml`。
> 路径解析 helper 实现了三级 fallback（30-products → out/prd legacy → config 默认），
> 本 spec 的 scenarios 反映当前权威路径。

## Requirements

### Requirement: Multi-project ontology loading

The skill SHALL support loading product-specific ontology.yaml per `--project` argument, falling back to
商管系统 defaults when project-specific config is absent.

#### Scenario: --project 商管系统 (default, backward compat)

- **WHEN** `_load_aliases(skill_root)` or `_load_ontology()` is called without `project` parameter
- **THEN** ontology is loaded from `$LANLNK_BASE/config/ontology/business-ontology.yaml` (via fallback,
  since no project-specific ontology.yaml exists for 商管 in `30-products/lnkcre/`)
- **AND** term-aliases is loaded from `skill_root/references/term-aliases.yaml`
- **AND** behavior is byte-identical to pre-change

#### Scenario: --project langchat

- **WHEN** `_load_aliases(skill_root, project="langchat")` is called
- **AND** `$LANLNK_BASE/30-products/langchat/ontology.yaml` exists
- **THEN** ontology is loaded from that path
- **AND** term-aliases is loaded from `$LANLNK_BASE/30-products/langchat/term-aliases.yaml`
- **AND** 商管 modules (招商/合同/财务/营运/物业/系统/推广/资源) are NOT loaded

#### Scenario: --project LnkChatBI

- **WHEN** `_load_aliases(skill_root, project="LnkChatBI")` is called
- **AND** `$LANLNK_BASE/out/prd/LnkChatBI/output/ontology.yaml` exists (legacy path; LnkChatBI
  not yet migrated to 30-products/)
- **THEN** ontology is loaded from that path
- **AND** term-aliases is loaded from `$LANLNK_BASE/out/prd/LnkChatBI/output/term-aliases.yaml`
- **AND** langchat concepts (Workflow/Capability/SkillRelease) are NOT loaded

#### Scenario: --project 不存在 (fallback)

- **WHEN** `_load_aliases(skill_root, project="不存在的项目")` is called
- **AND** no project-specific ontology exists in any resolved path
- **THEN** ontology is loaded from `$LANLNK_BASE/config/ontology/business-ontology.yaml` (fallback)
- **AND** no exception raised

### Requirement: Configurable competitors root

The skill SHALL support a `--competitors-root` CLI argument to override the default three-hop relative path
used by coverage-validate mode.

#### Scenario: --competitors-root not passed (default)

- **WHEN** `--mode coverage-validate` is invoked without `--competitors-root`
- **THEN** the legacy behavior is preserved: `extra = docs_root.parent.parent.parent / "materials" / "13-competitors"`

#### Scenario: --competitors-root passed

- **WHEN** `--mode coverage-validate --competitors-root /custom/path` is invoked
- **AND** `/custom/path` is a directory
- **THEN** `--extra-docs-root /custom/path` is added to the doc_map command

#### Scenario: --competitors-root passed but path missing

- **WHEN** `--competitors-root /nonexistent` is invoked
- **THEN** `extra.is_dir()` returns False
- **AND** no `--extra-docs-root` is added (silent skip, matches current behavior)

### Requirement: Path resolution helpers

The skill SHALL expose `ontology_path_for_project(project: str) -> Path` and `term_aliases_path_for_project(project: str, skill_root: Path) -> Path` in `product_prd_generator/_paths.py`. Both MUST return a `Path` (never raise on a missing project-specific file), implement three-tier fallback (document-control-plane `30-products/` -> legacy `out/prd/` -> default), be importable without side effects, and resolve `$LANLNK_BASE` at call time from `os.environ` with default `/opt/code/docs/lanlnk`.

#### Scenario: project-specific ontology exists in 30-products (migrated path)

- **WHEN** `ontology_path_for_project("langchat")` is called
- **AND** `$LANLNK_BASE/30-products/langchat/ontology.yaml` is a file
- **THEN** returns `$LANLNK_BASE/30-products/langchat/ontology.yaml`

#### Scenario: project-specific ontology in legacy out/prd path (pre-migration)

- **WHEN** `ontology_path_for_project("LnkChatBI")` is called
- **AND** no `30-products/LnkChatBI/ontology.yaml` exists (LnkChatBI not in canonical dir map)
- **AND** `$LANLNK_BASE/out/prd/LnkChatBI/output/ontology.yaml` is a file
- **THEN** returns `$LANLNK_BASE/out/prd/LnkChatBI/output/ontology.yaml`

#### Scenario: project-specific ontology missing, fallback engaged

- **WHEN** `ontology_path_for_project("商管系统")` is called
- **AND** no project-specific ontology.yaml exists under `30-products/lnkcre/` or `out/prd/商管系统/output/`
- **THEN** returns `$LANLNK_BASE/config/ontology/business-ontology.yaml`
- **AND** does not raise even if the fallback path also does not exist (caller handles missing file)

#### Scenario: project-specific term-aliases exists

- **WHEN** `term_aliases_path_for_project("langchat", skill_root=Path("/skill"))` is called
- **AND** `$LANLNK_BASE/30-products/langchat/term-aliases.yaml` is a file
- **THEN** returns that path (NOT `skill_root/references/term-aliases-langchat.yaml`)

#### Scenario: project-specific term-aliases missing, fallback engaged

- **WHEN** `term_aliases_path_for_project("商管系统", skill_root=Path("/skill"))` is called
- **AND** no project-specific term-aliases exists
- **THEN** returns `/skill/references/term-aliases.yaml`

### Requirement: Project-scoped code scanning rules

The skill SHALL support loading project-specific code-map scanning rules from
`references/code-map-rules-<project>.yaml`, falling back to legacy hardcoded 商管 behavior when the
yaml is missing.

#### Scenario: --project 商管系统 with yaml present (default path)

- **WHEN** `extract(code_root, project="商管系统", skill_root=<skill_root>)` is called
- **AND** `<skill_root>/references/code-map-rules-商管系统.yaml` is a file
- **THEN** rules are loaded from that yaml
- **AND** `specs_root = code_root / "openspec/specs"` (per yaml)
- **AND** `matrix_path = code_root / "artifacts/alignment/product-definition-matrix.md"` (per yaml, matrix.enabled=true)
- **AND** spec_capabilities count and matrix_rows count match pre-Phase-B behavior

#### Scenario: --project langchat with yaml present

- **WHEN** `extract(code_root, project="langchat", skill_root=<skill_root>)` is called
- **AND** `<skill_root>/references/code-map-rules-langchat.yaml` is a file
- **THEN** rules are loaded from that yaml
- **AND** `specs_root = code_root / "openspec/specs"` (per yaml)
- **AND** matrix scanning is skipped (matrix.enabled=false)
- **AND** spec_capabilities contains langchat domain IDs (assistant-workflow-*, api-key-*, admin-*)
- **AND** spec_capabilities does NOT contain 商管 IDs (asset-budget-planning, lease-contract-management)
- **AND** matrix_rows is empty tuple

#### Scenario: --project LnkChatBI with yaml present

- **WHEN** `extract(code_root, project="LnkChatBI", skill_root=<skill_root>)` is called
- **AND** `<skill_root>/references/code-map-rules-LnkChatBI.yaml` is a file
- **THEN** rules are loaded from that yaml
- **AND** matrix scanning is skipped
- **AND** spec_capabilities contains LnkChatBI domain IDs (datasource-*, chat-*, custom-prompt-*)

#### Scenario: yaml missing, fallback engaged (backward compat)

- **WHEN** `extract(code_root, project="X")` is called with `skill_root=None` or yaml missing
- **THEN** legacy hardcoded rules apply
- **AND** `specs_root = code_root / "openspec/specs"`
- **AND** `matrix_path = code_root / "artifacts/alignment/product-definition-matrix.md"`
- **AND** behavior is byte-identical to pre-Phase-B

#### Scenario: unknown project, fallback engaged

- **WHEN** `extract(code_root, project="不存在的项目", skill_root=<skill_root>)` is called
- **AND** `<skill_root>/references/code-map-rules-不存在的项目.yaml` does NOT exist
- **THEN** legacy hardcoded rules apply (no exception)

### Requirement: Code-map rules yaml schema

The skill SHALL recognize this top-level yaml schema for `references/code-map-rules-<project>.yaml`:

- `project`: string (project name)
- `description`: string (short description)
- `specs`: object with `path` (relative to code_root)
- `matrix`: object with `enabled` (bool) and `path` (only when enabled)
- `future_scanners`: optional object of placeholders (all `enabled: false` in Phase B)
- `exclude_paths`: list of glob patterns applied to all scanners

#### Scenario: minimal valid yaml

- **WHEN** a yaml file contains only `project`, `specs.path`, `matrix.enabled: false`
- **THEN** loading succeeds
- **AND** `future_scanners` defaults to empty dict
- **AND** `exclude_paths` defaults to empty list

#### Scenario: future_scanners placeholders

- **WHEN** a yaml contains `future_scanners.fastapi_routes.enabled: false` with `include_patterns` and `exclude_patterns`
- **THEN** `_load_code_map_rules` parses the entry without error
- **AND** code_map.py does NOT invoke any fastapi_routes scanner (Phase B scope: schema only, not activation)

### Requirement: Production-ready input directories for non-商管 projects

The skill SHALL have production-ready directory infrastructure for `langchat` and `LnkChatBI` projects under
`$LANLNK_BASE`, mirroring the existing `商管系统` directory conventions.

#### Scenario: langchat raw directory ready

- **WHEN** the user invokes `--project langchat --docs-root $LANLNK_BASE/raw/prd-langchat`
- **THEN** `$LANLNK_BASE/raw/prd-langchat/` exists with subdirectories `00-current-product/`,
  `01-customer-requirements/`, `02-competitors/` (each containing a `.gitkeep` placeholder)
- **AND** the run completes without directory-not-found errors (empty content is acceptable)

#### Scenario: LnkChatBI raw directory ready

- **WHEN** the user invokes `--project LnkChatBI --docs-root $LANLNK_BASE/raw/prd-LnkChatBI`
- **THEN** `$LANLNK_BASE/raw/prd-LnkChatBI/` exists with the same 3 subdirectories
- **AND** the run completes without directory-not-found errors

#### Scenario: langchat incoming directory ready

- **WHEN** the user drops original langchat customer-requirement or competitor files into
  `$LANLNK_BASE/incoming/prd-langchat/`
- **THEN** the directory exists and accepts files
- **AND** `material-importer` skill can read from this path

#### Scenario: LnkChatBI incoming directory ready

- **WHEN** the user drops original LnkChatBI files into `$LANLNK_BASE/incoming/prd-LnkChatBI/`
- **THEN** the directory exists and accepts files

### Requirement: Documentation reflects new paths

The docs repo metadata SHALL list the new langchat/LnkChatBI paths so maintainers can discover them.

#### Scenario: BACKUP.md updated

- **WHEN** a maintainer reads `BACKUP.md` §7 「当前目录结构概览」
- **THEN** they see langchat and LnkChatBI listed alongside 商管系统 in the lanlnk/out/ block
- **AND** the structure matches the actual filesystem

#### Scenario: indexes/lanlnk.md updated

- **WHEN** a maintainer reads `indexes/lanlnk.md` `out/prd/` 子项目 section
- **THEN** they see entries for `prd-langchat/` and `prd/LnkChatBI/` with status 「目录就绪，等待素材」

### Requirement: check-drift.sh compatibility

The new directories SHALL NOT trigger false drift warnings in `check-drift.sh`.

#### Scenario: check-drift.sh passes after Phase C

- **WHEN** `bash /opt/code/docs/scripts/check-drift.sh` is run after Phase C
- **THEN** section [1] 关键文件检查 passes (BACKUP.md etc. exist)
- **AND** section [2] 顶层目录 vs 索引记录 shows no new drift (the script checks `/opt/code/docs/`
  top-level only; new `lanlnk/raw/prd-X/` subdirs are not in scope)
- **AND** section [5] skill 契约最小校验 still passes (bid-doc-master symlink, PRD feature list,
  proposals dir, pricing-basis.yaml all unchanged)

### Requirement: Test coverage for multi-product helpers

The skill SHALL include unit tests covering the fallback semantics of `_paths.ontology_path_for_project`,
`_paths.term_aliases_path_for_project`, and `code_map._load_code_map_rules`.

#### Scenario: pytest discovers and runs all unit tests

- **WHEN** `cd skills/business/product-prd-generator && uv run pytest tests/ -v` is invoked
- **THEN** pytest discovers tests/test_paths.py + tests/test_code_map_rules.py + tests/test_integration_e2e.py
- **AND** all unit tests in test_paths.py (8 scenarios) pass
- **AND** all unit tests in test_code_map_rules.py (5 scenarios) pass
- **AND** integration tests in test_integration_e2e.py either pass (env available) or skip with clear reason

#### Scenario: ontology fallback test passes

- **WHEN** `ontology_path_for_project("不存在的项目")` is invoked in a test
- **THEN** the returned path equals `$LANLNK_BASE/config/ontology/business-ontology.yaml`
- **AND** no exception is raised

### Requirement: SKILL.md reflects multi-product reality

The skill documentation SHALL accurately describe the current multi-product support, removing obsolete
"AI 产品必须手工生成" warning and adding onboarding instructions for new products.

#### Scenario: obsolete warning removed

- **WHEN** a maintainer reads SKILL.md 已知限制 section
- **THEN** the paragraph starting 「AI 产品 PRD 适配说明」 (originally line 472) is removed
- **AND** a brief forward-pointer to 「添加新产品的步骤」 replaces it

#### Scenario: new onboarding section added

- **WHEN** a maintainer reads SKILL.md
- **THEN** a new section 「## 添加新产品的步骤」 exists
- **AND** it documents a 6-step recipe (ontology / term-aliases / raw / incoming / code-map-rules / verify)

### Requirement: troubleshooting.md includes ontology design guidance

The troubleshooting guide SHALL include a section guiding maintainers on how to design ontology for a new project.

#### Scenario: new section accessible

- **WHEN** a maintainer reads references/troubleshooting.md
- **THEN** a section 「## 如何为新项目设计 ontology」 exists
- **AND** it covers: design principles / required fields / anti-patterns / verification method

### Requirement: 复利工程 沉淀 records 4-Phase refactor

The docs repo 复利工程 更新日志 SHALL include an entry summarizing the 4-Phase multi-product refactor experience.

#### Scenario: entry added

- **WHEN** a maintainer reads `/opt/code/docs/opencode/90-复利工程/更新日志.md`
- **THEN** a new entry dated 2026-07-19 exists describing:
  - path 硬编码 → 配置化 fallback 模式
  - skeptical re-scan 发现 Risks 误判（coverage_validate.py + word_export.py）
  - future_scanners 占位 schema 模式

### Requirement: Full and incremental PRDs SHALL preserve distinct inputs and semantic provenance
The skill SHALL support first/full PRDs as versioned baselines and incremental PRDs as deltas against a prior baseline. Both modes SHALL preserve customer requirements, competitor evidence, code facts, ontology references, and owner/OPC judgments as distinct input classes with source references, revisions, confidence/review state, and stable trace identifiers for actionable items. It SHALL accept a subset of input classes matching the task and SHALL NOT force every upstream skill to run.

#### Scenario: First/full PRD combines available inputs
- **WHEN** an owner requests a first/full PRD for an in-scope product
- **THEN** the output SHALL identify the ontology basis, code baseline, available customer requirements, available competitor evidence, and owner/OPC decisions, and SHALL disclose absent or unreviewed input classes

#### Scenario: Incremental PRD compares against a prior baseline
- **WHEN** an owner requests an incremental PRD after new evidence, decisions, or implementation changes
- **THEN** the output SHALL identify the prior PRD baseline and ontology release/model version, classify new or changed inputs, and retain trace links to their sources

#### Scenario: Owner/OPC business judgment is provided
- **WHEN** a product owner provides a business interpretation, decision, or priority
- **THEN** the skill SHALL record it as a product decision with owner, rationale, status, and supporting evidence when available, separate from observed customer or competitor evidence

#### Scenario: Competitor evidence is used in a PRD
- **WHEN** competitor analysis contributes to an actionable PRD item
- **THEN** the PRD item SHALL retain the competitor capability/evidence identifiers and SHALL NOT treat competitor observation alone as an approved product decision

#### Scenario: Ontology concept is missing during PRD analysis
- **WHEN** a requirement or decision uses a semantic concept absent from the current ontology
- **THEN** the skill SHALL be able to synthesize a proposed ontology delta from the classified source and link it to the PRD item, while keeping the PRD decision and ontology authority separately reviewable

#### Scenario: Owner approves an ontology delta
- **WHEN** an ontology delta synthesized from customer, competitor, code, or owner input is approved and promoted
- **THEN** the PRD workflow SHALL compare affected PRD items against the new ontology version and record whether a PRD update is needed, without silently rewriting the PRD baseline

#### Scenario: Inputs are incomplete or not requested
- **WHEN** one or more input classes are unavailable or the task does not require them
- **THEN** the skill SHALL mark them unavailable, not scanned, or not applicable as appropriate and SHALL continue only within the declared scope without implying a complete three-layer reconciliation

### Requirement: Archive gate SHALL accept a pinned committed equivalent report

当归档目录缺 `verification-report.md` 且能力映射条目在 `gate_evidence.equivalent_report` 声明等价回执时，归档证据门禁 SHALL 接受该回执作为等价证据，条件全部满足才晋升：path 为代码仓内相对路径（无反斜杠、无 `..` 段）；sha256 为 64 位十六进制且与 `git show HEAD:<path>` 的字节一致；内容为 JSON 对象且其 `changes` 列表含该 change 的记录；记录引用的 SHA 集合包含映射的 `verification_sha`；记录的 `archive_path` 与 `archive_dir` 一致（若有）；记录的 `archive_commit` 是代码仓 HEAD 祖先（若有）。其余门禁条件 SHALL 保持不变，任一等价证据核验失败 SHALL fail closed 并给出精确原因。

#### Scenario: 等价证据通过

- **WHEN** 归档目录缺 `verification-report.md`，且 `gate_evidence.equivalent_report` 指向代码仓 HEAD 已提交、sha256 一致、引用 verification_sha 且 archive_path/archive_commit 一致的回执 JSON
- **THEN** 门禁 SHALL 通过，成功结果的 evidence 标记为 `equivalent-report`

#### Scenario: 钉住的 sha256 不符被拒

- **WHEN** 声明的 `equivalent_report.sha256` 不是 64 位十六进制，或与代码仓 HEAD 该文件的字节 sha256 不一致
- **THEN** 门禁 SHALL 失败并返回对应的 sha256 形状或内容不符原因

#### Scenario: 未提交或仅工作区的证据被拒

- **WHEN** `equivalent_report.path` 在代码仓 HEAD 上不存在（仅在未提交的工作区中，或 `git show` 失败）
- **THEN** 门禁 SHALL 失败，原因指出该文件不是代码仓 HEAD 已提交的文件

#### Scenario: 回执未引用验证 SHA 被拒

- **WHEN** 回执中该 change 记录的 verification_sha / verification / feature_commit / feature_commits / supporting_commits 均不含映射的 `verification_sha`
- **THEN** 门禁 SHALL 失败，原因指出等价证据未引用 verification_sha

#### Scenario: tasks 未全部勾选仍被拒

- **WHEN** 等价证据本身有效，但归档目录 tasks.md 存在未勾选项
- **THEN** 门禁 SHALL 失败于 tasks 未全部完成，等价证据不放宽该条件

#### Scenario: 归档内已有 verification-report.md 时行为不变

- **WHEN** 归档目录存在 `verification-report.md`
- **THEN** 门禁 SHALL 走既有报告引用核验路径并忽略 `equivalent_report`，evidence 标记为 `verification-report`，未声明 equivalent_report 的既有条目失败原因保持 `归档目录缺 verification-report.md`

### Requirement: Equivalent report SHALL accept a full-length SHA token inside reference fields

等价回执记录的 SHA 引用核验 SHALL 在整串相等之外，接受映射的 `verification_sha` 作为独立的完整 40 位十六进制标记出现在记录任一 SHA 字符串值中；标记边界 SHALL 由 `(?<![0-9a-zA-Z])<sha>(?![0-9a-zA-Z])`（对 sha 做 `re.escape`）钉死。缩写（7～39 位）与夹在更长十六进制串里的片段 SHALL NOT 通过；失败原因字符串 SHALL 保持 `等价证据未引用 verification_sha：{path}`。

#### Scenario: 说明文字里的完整 SHA 通过

- **WHEN** 回执记录的 `verification_sha` 字段是夹着多个 SHA 的说明文字，其中含作为独立完整 40 位标记的映射 verification_sha
- **THEN** 门禁 SHALL 通过该引用核验

#### Scenario: 缩写不通过

- **WHEN** 说明文字里只出现该 SHA 的 7 位缩写（无完整 40 位标记、也无整串相等）
- **THEN** 引用核验 SHALL 失败，原因仍为 `等价证据未引用 verification_sha：{path}`

#### Scenario: 夹在更长十六进制串里不通过

- **WHEN** 该 40 位 SHA 作为某个 64 位十六进制摘要的子串出现（前后字符均为十六进制字符）
- **THEN** 引用核验 SHALL 失败

### Requirement: Archive gate SHALL waive declared post-archive bookkeeping tasks

当归档目录 `tasks.md` 存在未勾选任务时，若条目在 `gate_evidence.unchecked_tasks_waiver` 显式声明豁免（映射且 `approved_by` 为非空字符串）、所有未勾选任务行去掉行首章节编号后以 `Push`（后跟词边界）、`Receipt commit`（中间可有空白）、`推送`、`回执提交` 之一开头（不区分大小写）、且加入 `tasks.md` 的归档提交是 `refs/remotes/origin/main` 的祖先，归档证据门禁 SHALL 视为 tasks 条件满足并记录豁免数量。任一条件不满足 SHALL fail closed 并给出精确原因；未声明豁免时失败原因 SHALL 保持原文 `tasks 未全部完成（{completed}/{total}）`；`total == 0` SHALL 仍直接失败；任务全部勾选时行为 SHALL 与未加该规则前完全一致。

#### Scenario: 声明豁免且任务全为推送、回执类、归档提交在 origin/main 时通过

- **WHEN** tasks.md 有未勾选的 `11.8 Push — awaits authorization.`，条目声明 `unchecked_tasks_waiver`（approved_by 非空），且归档提交已在 origin/main
- **THEN** 门禁 SHALL 通过，`tasks_waived` 记为未勾选数；晋升备注含按声明豁免的说明且不阻止晋升；证据 note 追加 `; tasks-waived={n}`

#### Scenario: 未声明时原因不变

- **WHEN** tasks.md 有未勾选任务且条目未声明 `unchecked_tasks_waiver`
- **THEN** 门禁 SHALL 失败，原因仍为 `tasks 未全部完成（{completed}/{total}）`

#### Scenario: 非推送、回执类任务被拒

- **WHEN** 未勾选任务为普通实现任务（如 `2.3 Implement retry`）
- **THEN** 门禁 SHALL 失败，原因指出该任务不属于归档后的推送、回执类

#### Scenario: approved_by 为空被拒

- **WHEN** 声明了 `unchecked_tasks_waiver` 但 `approved_by` 缺失、为空或不是字符串
- **THEN** 门禁 SHALL 失败，原因指出 `approved_by` 不能为空

#### Scenario: 归档提交不在 origin/main 被拒

- **WHEN** 仓库没有 `refs/remotes/origin/main`（或归档提交不是其祖先），或取不到归档提交
- **THEN** 门禁 SHALL 失败，原因指出归档提交不在 origin/main 中或 git 不可用

#### Scenario: 任务全部勾选时行为不变

- **WHEN** tasks.md 全部勾选（无论是否声明豁免）
- **THEN** 门禁行为与证据 note SHALL 与未加该规则前完全一致，note 不含 `tasks-waived`
