# AGENTS.md

## Repository Purpose

OpenCode skills repository for 蓝联科技 (Lanlnk). **Skill definitions** (markdown) + **rendering engines** (Python/Node.js). No runtime web app.

Two skill types:
- **OpenSpec skills** (12) in `.agents/skills/openspec-*/` — REAL directories (not symlinks). Bundled upstream, **read-only**.（2026-11-20 OpenSpec 2.1.0 sync：`openspec update --force` 把 upstream 实体目录从 `.opencode/skills/openspec-*/` 换位到 `.agents/skills/`，tracked 位置等价平移——2026-11-01 曾补 track 防丢，本次同批 `git add -u` 入链删除侧）
- **Custom skills** (32) in `skills/<category>/<name>/` — symlinks from `.opencode/skills/<name>`.

## Critical Paths

| What | Where |
|------|-------|
| Edit skills here | `skills/<category>/<name>/` |
| OpenCode symlinks | `.opencode/skills/<name>` → `../../skills/...` (relative) or `/opt/code/skill/skills/...` (absolute) |
| OpenSpec skills | `.agents/skills/openspec-*/`（upstream artifacts，read-only；2.1.0 sync。另有一个目录级标记文件 `.agents/skills/.openspec-target`，不在各 openspec-*/ 目录内） |
| External data (business skills) | `$LANLNK_BASE` = `/opt/code/docs/lanlnk` (not in this repo) |
| External data (user guides) | `$USERGUIDE_BASE` = `<COMPANY_BASE>/materials/03-products/user-guides` (derived from company base, see COMPANIES.md §3) |
| Config | `config/lanlnk.yaml` |
| Cross-skill document quality | `references/docspec/` |

**Never edit** `.agents/skills/openspec-*/` — these are upstream artifacts.

## Environment Setup

```bash
export COMPANY_BASE=/opt/code/docs/lanlnk           # 多公司契约（docs 仓 COMPANIES.md §3）；兼容变量 LANLNK_BASE 等价
export USERGUIDE_BASE=$COMPANY_BASE/materials/03-products/user-guides   # required for doc-generator skill（COMPANIES.md §3：从 COMPANY_BASE 派生）
```

Python skills use **uv exclusively** (never pip). Each skill has its own `.venv`:
```bash
cd skills/<category>/<skill> && uv sync && uv run <entry-point>
```

PPT skills use Node.js (`pptxgenjs`):
```bash
cd skills/ppt/ppt-master && npm install   # one-time
```

## External Data ($LANLNK_BASE / $COMPANY_BASE)

多公司契约见 docs 仓 `COMPANIES.md`（公司发现规则：`docs/<company>/config/company.yaml` 存在即为公司，当前 lanlnk / lianyou；推荐 `COMPANY_BASE`，兼容 `LANLNK_BASE`，无静默默认）。lanlnk 基座结构（5 锚点 + 00-90 编号树，2026-09 docs 三层整理后）：

```
/opt/code/docs/lanlnk/
├── config/       # company.yaml + 词表 + ontology/business-ontology.yaml（机器规则）
├── incoming/     # 全部原始输入入口（按主题子目录）
├── raw/          # 中间产物：markitdown 转换件 + _media/ 图片（gitignore，百度盘）
├── materials/    # 结构化素材 8 大类+（01-company-overview … 16-customers，带 frontmatter）
├── out/          # 交付物分型层：strategy/ prd/ proposals/ bidding/ …（平铺只放最终文件）
├── 30-products/  # 产品三层基线入口（lnkcre/lnkchat/lnkreport/lnkchatbi/lnkvision/lnkgateway/lnkcrm/lnkwebsite/lnkcard/lnkretail/lnkmember，各产品目录含 INDEX.md）
└── 00-90 编号树   # 00-governance / 10-strategy / 40-delivery / 90-legacy（历史快照，只读）。
                  # 20-architecture / 25-product-assets / 35-domain-packages 已于 2026-09
                  # 三层整理移除：产品本体/PRD 归位 30-products/<产品>/{ontology,prd}/，
                  # 机器本体 business-ontology.yaml 留守 config/ontology/（不迁移）
```

Three-tier flow: `incoming/` → `raw/` → `materials/`. Content packages go to `out/proposals/<client>/content-packages/` or `out/bidding/<project>/content-packages/`. 顶层 `bidding/`（南光/果正）为历史遗留，只读，新产物一律走 `out/bidding/`。

## Tools & Commands

### Validators (run before rendering)

```bash
# Material files (56 files in materials/)
cd skills/business/material-importer
uv run scripts/validate_material.py $LANLNK_BASE/materials [--json]

# Word content packages (.word-content.md)
cd skills/word/word-master
uv run scripts/validate_package.py <file-or-dir> [--verbose] [--json]

# PPT YAML configs
cd skills/ppt/ppt-master/templates/proposal-pptx
uv run ../../scripts/validate_ppt_package.py <yaml-or-dir> [--verbose] [--json]
```

### Generators

```bash
# Word .docx from content package
cd skills/word/word-master
uv run python -m src.main <content.word-content.md> [--output out.docx] [-v]

# PPT .pptx from YAML config (3 modes: proposal/intro/tender)
cd skills/ppt/ppt-master/templates/proposal-pptx
uv run python compile.py <config.yaml> [--base ref.pptx] [--output out.pptx]

# Bid doc content packages from tender file
cd skills/business/bid-doc-master
uv run python -m src.main extract <tender.docx> [-o raw.json]
uv run python -m src.main generate <tender_info.json> --bidder "广州市蓝联科技有限公司" [--slide]

# Pricing spreadsheet from YAML
cd skills/business/bid-doc-master
uv run scripts/pricing_compiler.py <pricing.yaml> [--output out.xlsx]

# Operation manual from analysis + manifest (doc-generator skill)
cd skills/docs/doc-generator
uv run python scripts/render_manual.py \
  --analysis <analysis.json> \
  --manifest <manifest.json> \
  --style-fingerprint <style-fingerprint.json> \
  --output-dir <output-dir>
```

### Case Matcher

```bash
cd skills/business/material-importer
uv run scripts/case_matcher.py --industry 商业地产 --scenarios 会员营销,积分 [--limit 5] [--json]
uv run scripts/case_matcher.py --list-tags   # list all industries + scenarios
```

Scoring weights: industry ×3.0, scenario ×2.5, keyword ×1.5, scale ×1.0, completeness ×0.5.

### Cert Checker

```bash
cd skills/business/material-importer
uv run scripts/check_cert.py $LANLNK_BASE/materials [--json]
```

### OCR Image Extraction (DeepSeek-OCR-2)

```bash
# Extract structured text from image-heavy PPT/Word/Excel docs
# Uses DeepSeek-OCR-2 (VLM, 3B params, ~8GB VRAM, outputs markdown + bbox)
# PEP 723 inline deps — no need to modify material-importer pyproject.toml
uv run scripts/ocr_extract.py <input_dir> [<input_dir> ...] \
  --sql-dir <sql_ddl_dir> \
  --output-dir <output_dir> \
  [--skip-existing]   # resume after interruption (reads slides.jsonl checkpoint)

# Example: extract Haiding business-logic table structures from PPT images
uv run scripts/ocr_extract.py \
  /opt/code/docs/lanlnk/raw/prd-商管系统/02-competitors/海鼎/04-产品功能/业务逻辑 \
  --output-dir /opt/code/docs/lanlnk/raw/prd-商管系统/02-competitors/海鼎/04-产品功能/业务逻辑/_extracted \
  --skip-existing
# （--sql-dir <sql_ddl_dir> 可选：有 SQL DDL ground-truth 时用于校准形近字，当前海鼎素材无 DDL 文件）
```

Outputs: `slides.jsonl` (per-image OCR + bbox), `tables.jsonl` (table names + SQL calibration), `all-ocr.md` (human-readable), `manifest.json`.

SQL DDL files provide ground-truth table/field names for OCR calibration (corrects形近字 like `DtI`→`Dtl`).

## Architecture Notes

### PPT: Two Compiler Paths
- **`templates/proposal-pptx/compile.py`** (python-pptx) — unified template, 3 modes (proposal/intro/tender). Modifies a 62-slide reference PPT. This is the primary path.
- **`templates/proposal-template/compile.js`** (PptxGenJS) — used only for 立项报告 (project proposals). Separate from the unified template.

PPT 3-master convention: 首尾页 → layout 0 (标题幻灯片), 目录页 → layout 1 (节标题), 内容页 → layout 2 (标题和内容).

### Word: Template-Aware Renderer
`word-master/src/renderer.py` loads a `.docx` base template, calls `_clear_template_body()` to remove placeholder content, then builds cover → TOC → chapters. Template map:
- `bidding-technical` / `bidding-commercial` → dedicated base templates
- `proposal` / `report` / `intro` / `bidding-standard` / `bidding-compilation` → all alias to `bidding-technical-base.docx`

### Bid-Doc-Master: Two-Step CLI
1. `extract` — parse tender file → structured JSON
2. `generate` — JSON → content packages (technical bid .word-content.md + optionally .slide-content.md)

### Pricing Compiler YAML Schema
Expects `categories` (list of `{name, items}`), NOT nested `items.software`. Each item needs `id`, `name`, `description`, `first_unit_price`, `first_qty`, `new_unit_price`, `new_qty`.

### Doc-Generator: Runtime-First SPA Manual Generator
`skills/docs/doc-generator/` produces图文并茂 operation manuals for any SPA (Vue3/React/Next/Nuxt) by:
1. P1 runtime probing via builtin `playwright` skill (loads mid-execution via `skill(name="playwright")`)
2. P2 plan generation using text/role/placeholder locators (NEVER CSS selectors)
3. P3 screenshot execution with per-page failure tolerance
4. P4 pure-function rendering via `scripts/render_manual.py` (no browser/network/LLM)

Outputs 3 files to `$USERGUIDE_BASE/{software_name}/`:
- `操作手册.md` — human-readable manual
- `chunks.jsonl` — LangChain `Document`-format chunks with rich metadata for RAG
- `llms.txt` — llmstxt.org-compliant summary

Input/Output separation: `$USERGUIDE_BASE/_input/{name}/` (references, config.yaml, .auth.json) ↔ `$USERGUIDE_BASE/{name}/` (outputs). First run auto-creates the input dir.

Renderer is a pure function — all "intelligence" lives in P1-P3 (agent-driven). The renderer's contract is `references/analysis-schema.md` + `references/screenshot-plan-schema.md` + `references/style-fingerprint.md`.

## LSP Warning

LSP reports many false errors in this repo:
- `docx` and `openpyxl` type stubs cause "not a known attribute" errors throughout `renderer.py` and `pricing_compiler.py` — these are **not real errors**.
- Stale diagnostics for `test_reader.py` / `test_generator.py` in bid-doc-master — these files don't exist. LSP cache artifact.

**Do not attempt to "fix" these.** Run the actual tool (`uv run ...`) to verify real behavior.

## Conventions

- **Conventional commits**: `feat(scope): ...`, `fix(scope): ...`, `docs: ...`, `refactor: ...`
- **No CI, no linting, no formatter** — repo is markdown + Python scripts
- **Generated artifacts gitignore 约定**（跨 skill）：skill 仓库的 `.gitignore` 覆盖三类生成产物：(1) **统一 `output/` 目录** — 各 skill 的 `skills/<path>/<skill>/output/`；(2) **运行时状态** — `.playwright-mcp/`（Playwright 日志）、`.omo/`（OpenCode 会话）；(3) **lock 文件** — `*.lock`（匹配 `uv.lock`）和 `package-lock.json`（`*.lock` **不匹配** `package-lock.json`，因为扩展名是 `.json` 不是 `.lock`，Node skill 必须显式加这条）。新建 skill 后检查是否有未 gitignore 的生成产物（如一次性 PPT 生成脚本 `slides/compile.js`）。
- **DocSpec 文档质量基线**（跨文档 skill）：所有生成 PRD、方案、投标、报价、Word、PPT、操作手册、部署维护手册、知识库文档，或修改 `SKILL.md` / `references/` 的任务，都必须遵守 `references/docspec/`。跨 2 个以上文档类 skill 的质量规则写入 DocSpec；只影响单个 skill 的限制或坑写入该 skill 的 `SKILL.md` 或 `references/troubleshooting.md`。
- **文档输出路径统一在公司基座下**（跨 skill）：所有 skill 的文档输出基目录都必须解析到公司基座（`COMPANY_BASE` ∥ `LANLNK_BASE`，COMPANIES.md §3，无静默默认）下。`$USERGUIDE_BASE = <base>/materials/03-products/user-guides`（从基座派生；旧默认 `/opt/code/docs/lanlnk/UserGuide` 已废弃）。新 skill 的默认路径不要写成独立的 `/opt/code/docs/xxx/`，必须挂到公司基座子目录。
- **Gitignored 文件中的旧路径不需要手动修正**（跨 skill）：全局路径迁移时，`openspec/changes/archive/`（历史快照，只读）和 `*/parsed/`（生成产物）中的旧路径不需要手动改——前者是不可变历史，后者下次运行自动刷新。只修 git tracked 的源文件。
- **素材投影契约**（跨 skill）：`$COMPANY_BASE/incoming` 原件是唯一权威源，raw/materials 均为派生投影（可能丢结构，如 pptx 合并表格投影错位），派生产物必须携带 provenance（source 路径 + sha256：convert_excel 的 `_manifest.json`/MD 文首注释块/materials frontmatter `source:`）。消费方引用素材必须带源锚点（sheet/幻灯片/单元格），不能只给 md 行号。详见 material-importer SKILL.md「原件为源契约（P0 政策）」。
- **Domain tags** in `material-importer/references/domain-tags.md` are read by material-importer (owner), product-prd-generator, and compound-learning — update the owner and notify readers when changing tags. (Historical note: company-intro-generator was originally planned as a reader but doesn't currently reference the file; if it starts consuming domain tags, update the §「Shared files」 table below.)
- **winshang-crawler** is self-contained (own `src/`, `pyproject.toml`, separate git history)
- **YAML OrderedDict 陷阱**（跨 skill）：Python 代码中 **永远不要把 `OrderedDict` 直接 `yaml.dump` 到文件**。`yaml.dump(OrderedDict(...))` 会写入 `!!python/object/apply:collections.OrderedDict` tag，导致 `yaml.safe_load` 报 `ConstructorError`。Python 3.7+ 普通 `dict` 已保序，直接用 `dict`。如需恢复已被污染的文件，用 `yaml.unsafe_load` 读取→转 `dict`→重写。详见 product-prd-generator `references/troubleshooting.md`。
- **YAML 双引号嵌套陷阱**（跨 skill）：YAML 双引号字符串内含英文双引号会断解析。例如 `- "| 铺位状态 | 解约后铺位状态变为「空置」 | 悦商 |"` 如果写成 `"空置"`（英文双引号）会导致 YAML parser 在 `"空置"` 处认为字符串结束。**修复**：YAML 列表项内的 markdown 表格行如果含引号含义的中文词，用 `「」` 替代英文 `""`。
- **YAML 部分重写截断陷阱**（跨 skill，product-prd-generator）：**永远不要用 `yaml.safe_dump` 部分重写大 YAML 文件中的某个模块**。用正则 `\n[a-zA-Z]` 查找下一个模块边界时无法匹配中文字符（如 `\n合同管理:` 的 `合` 不是 ASCII 字母），导致 `end` 错误地指向文件末尾，后续所有模块被截断删除。**正确做法**：(1) 用纯文本操作 `str.index("模块名:")` 精确匹配中文字符串做边界定位；(2) 或对整个文件 `safe_load → safe_dump` 全量重写（接受格式变化）。已在事故中丢失 6 个模块约 5000 行。
- **多来源文档合并优先级**（product-prd-generator）：当多个客户/竞品描述同一套系统时，按"系统家族"而非"来源目录"分优先级。例如海鼎/华侨城/锦和同属海鼎系统家族，合并时海鼎骨架优先，其他只补证据。家族检测靠扫描路径段（不限 `/02-competitors/`），因为家族成员会出现在 `01-customer-requirements/` 里。变体标题通过 `_FAMILY_CLAUSE_ALIASES` 归一到标准条款名（如"正式合同"→"新合同申请"）。
- **竞品控件语义实测纪律**（product-prd-generator / competitor-product-analyzer）：竞品矩阵中"控件可见"只支持 observed-可见级证据；含动宾歧义的功能名禁止从名字推断语义——2026-11-08 lnkreport 实证：「导出报表配置」按名字猜成"导出行为设置"渲染 unsupported-with-reason，实测（网络请求 + 下载 JSON 产物）是"导出(报表配置)"且 LnkReport exportJson 已覆盖，误判项被判 existing。语义级判定须实测取证（点击→网络请求/下载产物/弹窗内容），未实测项 evidence_state 保持可见级并显式标"行为未验证"。
- **xlsx/markitdown 噪音模式**（product-prd-generator）：markitdown 转换 xlsx 时会产生 `Unnamed: N` 列名和 `NaN` 空值，这些会污染 nearby_text。`_extract_nearby_text` 已内置清洗（strip NaN/Unnamed）。纯日期条目（"2026年11月"）和枚举块（"业态代码"下的 200 个行业分类码）需要显式过滤——前者加到 `_NOISE_TEXT_PATTERNS`，后者加到 `_SKIP_SCENARIOS`。
- **OCR 引擎选择**（跨 skill，图片型资料抽取）：本地 RTX 5060 Ti 是 Blackwell 架构（sm_120），**PaddleOCR 不可用**（paddlepaddle-gpu 2.6.2 只编译到 sm_90，inference 时 segfault；3.x GPU wheel 装不上）。**DeepSeek-OCR-2 是首选**（VLM，3B BF16，8GB VRAM，直接输出 markdown+bbox，中文精度业界顶级）。EasyOCR（torch+Blackwell CUDA）可用但只输出纯文本行，无法还原表格结构。Tesseract 不用（需 apt 装系统包破坏 uv 隔离，纯 CPU 慢）。脚本走 PEP 723 inline deps，不影响 material-importer 主依赖。OCR 形近字（`DtI`→`Dtl`）用 SQL DDL schema 做后校准。
- **OCR 增量 checkpoint**（material-importer）：`ocr_extract.py` 每张图 OCR 完立即 append 到 `slides.jsonl`（`flush()` 后再继续）。`--skip-existing` 从已有 `slides.jsonl` 读取已处理图片路径，跳过不重跑。聚合输出（`tables.jsonl`/`all-ocr.md`/`manifest.json`）只在最后从 `slides.jsonl` 重建。这样即使超时被 kill，已处理的结果不丢，下次 `--skip-existing` 续跑。
- **Markdown 矩阵表格列名陷阱**（跨 skill，product-prd-generator/bid-doc-master/word-master）：YAML `markdown` 字段里的 markdown 表格列名**不能含特殊字符**（`→`/`←`/`*`/`#` 等）。分隔符行 `| → |` 不是合法对齐说明符（合法的是 `---`/`:---`/`---:`/`:---:`），会导致 markdown 解析器无法识别表格结构，整张表格渲染为纯文本。**修复**：把特殊字符合并到相邻列（如 `| 源模块 | → | 目标模块 |` → `| 联动路径（源→目标） |`）。影响范围：所有用 markdown 矩阵渲染的 skill（product-prd-generator `render.py` 的 `markdown` 字段、bid-doc-master 表格、word-master 表格）。
- **ontology 与 field-specs 全局同步**（product-prd-generator）：`business-ontology.yaml` 的 `sub_functions` 如果有旧名称而 `module-field-specs.yaml` 没有对应实体，渲染器会**静默产生空 `####` 标题**（有标题无内容，不报错）。每次大改后必须做全局同步检查：`for mod in specs: assert ont_subs[mod] == set(specs[mod].keys())`。常见原因：重命名实体后只改了 field-specs 忘了改 ontology，或删除实体后只删了 field-specs 忘了删 ontology。
- **PRD→实施交接边界**（跨系统规划）：做商管/CRM/供应链等产品 PRD 后，默认只输出“目标蓝图 + PRD-vs-代码差异 + 分期 + 验收链路”交接文档，不在 PRD skill 会话里直接修改业务系统代码。业务系统（如 `/opt/code/lnkcre`）自己基于交接文档拆 OpenSpec change、迁移、接口、前端和测试。避免 PRD 生成上下文漂移成实现上下文。
- **冷启动交接三件套**（跨 skill，证据链→PRD→实施包全链，2026-11-01 海鼎合同域弧线实证）：为跨会话/跨仓消费固化「canonical 输入清单（≤5 文件）+ 逐文件 SHA-256 锚定（取最终提交字节，见 openspec-practice implementation-package 硬规则 4）+ 启动提示词」三件套——新会话零先验上下文即可产出增量 PRD 并被目标仓只读核验消费（实证：5 输入 SHA 零漂移，docs_anchoring 锚定回执闭环全链可审计）；配套纪律：哈希不凭记忆书写/拼接，PRD 前进后 released 包锚点按规则刷新（v1.1 模式，决策/授权边界不动）。
- **分期按业务闭环而非模块名**（跨系统规划）：P0 必须是可上线运营的最小端到端闭环，不是“每个核心模块做一点”。商管例：资源→招商→合同→财务→营运/物业→退出→资源释放；CRM 例：线索→客户→商机→报价/合同→回款/服务→续约。P1 放交付可用性与管控增强（移动端、报表、流程增强、关键分析/对账），P2 放数据决策/集团管控/深度集成，P3 放非主闭环拓展能力。
- **资源/对象 taxonomy 要先统一再分期**（跨系统规划）：不要用窄词误导阶段范围。商管“铺位/位置/资源”包含铺位、单元、场地、广告位、车位、多经点位；CRM“客户”可能包含线索、联系人、企业客户、门店、渠道伙伴、会员等。先定义统一对象模型和别名，再做差异与实施阶段。
- **AI 产品族术语口径**（跨 skill，product-prd-generator/strategy-brief-generator/company-intro-generator 都会碰到）：蓝联 AI 产品族有 3 个产品，代号演变历史必须记住：(1) **LnkChatBI** = CREAISkill 文档里的 `mysqlbot` = 更早的 `SQLBot`，三者同一产品（rebrand-migration spec 实证，代码 header 仍保留 `X-SQLBOT-ASK-TOKEN`）。(2) **langchat** 是第三方开源 fork（git remote: `Gujiaweiguo/langchat`），蓝联零源码改造；蓝联在它之上构建岗位 AI Skill 工作流产品。(3) **mymaxkb 产品已被 langchat 取代**——OrchestratorAgent 代码里 `system: maxkb` / `MaxKBApiExecutor` 是 legacy 标识符，产品实际为 langchat。写 PRD/方案/汇报时统一用现名（LnkChatBI / langchat），代码引用保留 legacy 名并加注。术语权威来源：`$LANLNK_BASE/out/prd/AI产品族架构.md` §9 术语对照表。
- **deep task 大产出拆分策略**（跨 skill，delegation 经验）：一个 deep task 一次性生成 8 个大文件（每个 200-8000 行）会卡住——实测 LnkChatBI PRD task 跑 31 分钟后 0 文件产出，被迫取消手工重写。**正确做法**：(1) 8 文件套件拆成 2-3 个 task（每个 3-4 文件）；(2) 或先 fire task 做简单文件（功能清单/需求清单/差距分析），再手工写核心文件（产品PRD）；(3) 给 task 明确的 per-file 行数上限（如"每个文件不超过 500 行"），避免模型在单文件上耗尽 token。
- **Skill 生态审计**（跨 skill，治理动作）：每次批量新增/重命名 skill 后，必须跑一次生态一致性扫描：每个 `skills/<*>/<*>/SKILL.md` 都要有对应 `.opencode/skills/<name>` 软链、每个软链都解析到存在的目录、根 `.gitignore` 覆盖 `skills/**/output/` 等 glob、AGENTS.md 「Dependency graph」同步更新。**最新审计报告**：`references/skill-审计-2026-07.md`（含 P0/P1/P2 分级、修复批次、可复现命令）。**根治"一直 deferred"**：审计报告必须是磁盘上可被 grep 的文件，不能只存在于某个会话的 TODO 里——本次（2026-07-19）审计就是从一条长期 deferred 的关注点落地的，根因之一就是历史上没有这份文件。
- **skill 目录双拼布局**（跨 skill，勿"修复"）：word/ppt/pdf 系 skill 的**单数 `reference/`**（内容规范：word-content-package-spec / design-system / workflow / ocr-pipeline 等，带跨 skill 载入链）与**复数 `references/`**（troubleshooting / 治理文件）并存是既定布局，不是命名漂移——不要做"统一目录名"式重构（会断 7+ 处跨 skill 链接）。多目录对账用 `git ls-files` / `find -type f`，不要靠 `ls` 输出拼接判断（易误读，见审计报告 P2-3 2026-11-01 复核注记）。
- **新 skill 上线 checklist**（跨 skill，治理动作）：在 `skills/<category>/<name>/` 写完 SKILL.md 后，依次：(1) `ln -s ../../skills/<category>/<name> .opencode/skills/<name>`（相对路径）；(2) 在新 OpenCode 会话里确认出现在 `available_skills` 列表；(3) 更新 AGENTS.md 「Dependency graph」一节；(4) 若是 Python skill，`cd` 进去跑 `uv sync`；(5) 复杂 skill（多模块包）必写 `references/troubleshooting.md`；(6) **跑 `references/scripts/check_skill_ecosystem.sh`** 自动验证 P0（软链完整、SKILL.md 可解析）+ P1（复杂 skill 治理、依赖图同步、YAML 合法）+ P2（description 长度、frontmatter 风格）。脚本 0 退出码 = 全绿，1 = 必修问题。**P0 教训**：2026-07-05 上线 pricing-generator 和后续上线 requirement-evaluator 都漏了第 1 步，导致两个 skill 在 OpenCode 运行时长期不可见（详见 `references/skill-审计-2026-07.md` P0-1/P0-2）。
- **Fresh-clone 部署**（跨 skill，治理动作）：`.opencode/` 在根 `.gitignore` 第 14 行（运行时状态，不入版本控制），所以 `git clone` 后所有 skill 软链都缺失，`check_skill_ecosystem.sh` 会出 21 条 P0 FAIL。**首次部署 workaround**：跑一次 `references/scripts/setup_skill_symlinks.sh`，幂等创建所有 21 个软链（已存在的正确软链 SKIP，错链 REPLACE，断链留给人工检查）。然后跑 `check_skill_ecosystem.sh` 验证全绿。
- **Pre-commit hook**（跨 skill，治理动作）：`references/scripts/pre-commit.sh` 是 tracked 脚本，在 commit 触及 `skills/**/SKILL.md` / `.opencode/skills/` / `AGENTS.md` / `.gitignore` 时自动跑 `check_skill_ecosystem.sh --ci`，失败则阻止 commit。`.git/hooks/` 不入版本控制，需要每人本地安装一次：`ln -sf ../../references/scripts/pre-commit.sh .git/hooks/pre-commit`。可用 `--no-verify` 临时绕过（不推荐）。**审计是全仓视角**（2026-10-26 实证）：其他会话重构遗留的 P0/P1（symlink 缺失、依赖图未同步）会阻塞当前无关提交——处置是机械修复（本机 symlink + AGENTS.md 依赖图条目，`.opencode/` gitignored 但审计查文件系统），不要 `--no-verify`；提交前可先手动跑一次审计预判。
- **跨 skill 共享文件一致性检查**（跨 skill，治理动作）：`references/scripts/check_docs_consistency.sh` 验证 AGENTS.md §「Shared files」表声明的"哪些 skill 读哪些共享文件"与实际 grep 结果是否一致，捕获两类 drift：(1) **Over-claim**（AGENTS.md 说 X 读 Y，但 X 的 SKILL.md / references/ 实际不引用 Y）；(2) **Under-claim**（X 实际引用 Y，但 AGENTS.md 没把 X 列入读者）。脚本里的 `SHARED_FILES` 数组与 AGENTS.md 共享文件表是双 source of truth，**改一边必须同步另一边**。同时验证 `$LANLNK_BASE/{incoming,raw,materials,out/proposals,out/bidding,config/ontology}` 等关键目录存在，以及 **Check 4 产品目录注册对账**（`30-products/<pid>/` 有目录而 company.yaml products 无条目 → WARN，防 docs onboarding 后 skill 侧漏登记导致 ontology 静默回落商管；对账面原为 product-registry.yaml，2026-10-04 B2 迁移；该表已于 2026-10-04 D1 退役删除，产品与路径事实 = company.yaml + shared.product_context resolver）。**适用边界（2026-07-19 用户决策）**：本脚本只治理 skill 仓库自身和 `/opt/code/docs` 共享基础设施，不审 mi / langchat 等独立软件仓库。**重构当天闸门（2026-09-26 复利）**：`/opt/code/docs` 等外部仓目录重构完成的当天，必须在 skill 仓跑本脚本——2026-09 三层重构后 mi-cre 共享文件消失的 FAIL 拖了两天才被发现，期间存在 agent 按旧路径写入的风险。
- **外部仓路径引用审计双 grep 法**（跨 skill，治理动作，2026-09-26 复利）：审计外部仓（如 `/opt/code/docs`）目录重构对 skill 仓的影响时，必须**同时** grep ① 字面量绝对路径（`/opt/code/docs`）和 ② 变量相对路径（`$LANLNK_BASE` / `$COMPANY_BASE` + 相对路径段，如 `30-products/mi-cre`、`bidding/`）。实证：只 grep 字面量命中 43 处，补 grep 变量相对路径后又命中 8 处引用（pricing-generator、requirement-evaluator、openspec-practice、troubleshooting 等），单轮漏检约 1/6。
- **os.walk 静默跳过陷阱**（跨 skill，走树/清单类脚本，2026-10-02 复利）：Python `os.walk` 遇到不可读目录时默认**静默跳过**（`onerror=None`），遍历结果会"无声缺失"而不是报错。任何走树出清单/索引/对账的脚本（skill 仓 scan/check 脚本、material-importer 索引重建同款风险）必须显式传 `onerror` 记录失败路径，并把失败清单放进输出；下游不得把"没发现"当"不存在"。实证：openspec-practice 扫描器省略 `onerror` 时，baseline diff 会把权限不可读子树里的 scope 虚构成 `scopes_removed`（gate review blocker，参考实现 `scan_openspec.py` 的 `discovery_errors`）。
- **报告型脚本的发现 ≠ 判断原则**（跨 skill，redirect-audit / seo-audit / site-health-operations 等报告 skill 与清单脚本，2026-10-02 复利）：脚本只输出证据与原始状态（`not-run` / `not-discovered` / `inaccessible` / `uncomparable`），禁止从失败的观察或证据缺失推导出"已解决/已移除/已通过"。趋势或 diff 结论只允许来自双侧 `complete` 观察的对比，不完整的 scope 单独进 uncomparable 列表。实证：openspec-practice 扫描器两轮 gate review 的全部 blocker（inaccessible 虚报 gap 已解决、遍历失败虚报 removed）都是违反这条原则造成的；`verification.execution` 恒为 `not-run` 是"发现命令 ≠ 验证通过"的同款边界。
- **引用完整性按 git 视角校验**（跨 skill，治理动作与 check 脚本，2026-10-02 复利）：提交"引用其他路径"的内容（文档指向契约目录、脚本声明共享文件）前，必须确认被引用路径已被 git track（`git ls-files` 可见）——磁盘上存在 ≠ fresh clone 后存在。实证：openspec-practice 推送的提交引用 `product-prd-generator/references/product-governance/`，该目录当时 untracked，origin fresh clone 上全部悬空；check_skill_ecosystem.sh / check_docs_consistency.sh 按磁盘视角校验（全绿）未能拦截，事后靠人工分流发现并以止血提交闭合（`6c5c5b3`）。已于 2026-10-02 落地自动拦截：check_docs_consistency.sh Check 5（SHARED_FILES 双仓 tracked 校验）+ check_skill_ecosystem.sh P1-7（troubleshooting.md 与 AGENTS.md 引用的 references/scripts/*.sh tracked 校验），合成故障 QA 在 fresh clone 上验证 rc 1 触发。
- **目录排除按路径段判断**（跨 skill，走树/清单类脚本，2026-10-02 复利）：Python 走树脚本里排除目录（如 raw/、media/）必须按完整路径段判断（`"raw" in root.split(os.sep)` 或 `Path(root).parts`），禁止对 root 做子串匹配（`"raw" in root` / `"/raw" in root`）——子串会把 `rawdata/`、`raw-notes/`、`mediadata/` 等前缀撞车目录一并排除，被误伤的文件从报告/索引里**无声缺失**，不报错（与 os.walk 静默跳过同属"缺失不可见"型 bug）。实证：material-importer 单 skill 内 5 个脚本中招（check_cert / validate_material / add_frontmatter / fix_frontmatter / link_images），2026-10-02 全部修复并配 8 个 segment-exclusion 回归测试（`tests/test_check_cert.py` 等）。
- **shell 判空必须交叉验证**（跨 skill，文件系统观察类操作，2026-10-30 复利）：`ls <字面路径>` 报 `No such file or directory` **不等于**目录不存在或为空——命令中的路径字符串与真实文件名字节可能不一致（空格变体/不可见字符），glob 与 Python 能正常访问同一目录。且 `ls … | wc -l` 后 `$?` 取的是**管道最后一个命令**的退出码，`ls` 的失败被掩盖。规则：**判"目录为空/不存在"必须用 glob（`ls -d <parent/*/`）或 Python `iterdir()` 交叉验证**，字面路径访问失败只算单侧信号。实证（2026-10-30 海鼎试点 G1 误诊）：shell 误读 media 目录"为空"并写入试点报告 GAPS，排查发现该目录实有 177 文件、Python `iterdir()` 完全正常，被迫走"误诊撤销+canonical 修正"流程；教训同时说明错误结论写进 canonical 前应有一次独立通道复核。**核对脚本的否定结果同理**（2026-11-27 复利）：比对脚本报“不一致/多出/缺失”时先拿已知正确的样本自检——比对前确认两侧文件都存在（样本已被清理时 cmp/diff 的非零退出不代表内容不同），批量比对的否定结果先用应当全部匹配的样本跑一遍。实证：同日两次误报均出自核对脚本自身（被清理的彩排目录；把空格分隔的清单当成单个正则模式）。
- **openspec archive 五坑**（跨 skill，OpenSpec 归档动作；2026-10-02 复利立三坑，2026-10-23 lnkreport editor-ux-parity 批次实证增补两坑）：跑 `openspec archive` 前后必须处理五个机械化副作用：(1) **归档前**检查 change 目录内是否有 git tracked 交付物（如 follow-up 清单）——`archive/` 是 gitignored 本地历史，tracked 文件随目录移动会从 fresh clone 消失，先移到 tracked 位置（如 skill `references/`）再归档；(2) **归档后**新建 spec 的 Purpose 是 `TBD - created by archiving...` 占位，必须立即回填；(3) 主规格（`openspec/specs/`）不得残留 delta 头（`## ADDED/MODIFIED Requirements`）——归档同步只追加/替换 requirement，不清理历史泄漏，发现即剥除并补 `## Purpose`/`## Requirements` 结构；(4) **MODIFIED 承接逐字校验**：delta 标 MODIFIED 的 requirement 头与场景名必须与现行 spec **逐字一致**——主规格无同名 requirement 头、或头/场景名不逐字，archive 均中止（无文件残留）；修正 delta 分类或文本后重跑即可（实证：wave3/wave5 各因场景名不逐字承接触发一次，修正后归档成功）；(5) **归档移动的删除侧不入链**：archive CLI 移动 change 目录后，旧路径的删除不随 `git add <新路径>` 自动暂存（add 目录不覆盖删除），必须显式 `git add -u`（或对旧路径 add）同批入链，否则留下未暂存删除需下个提交补正（实证：wave1 首次遗漏 `d0be7aa04c`，`470c278ff6` 补正后固化为原子入链做法，后续波次零复发）。实证（三坑期）：product-three-layer-governance-sync 归档时 external-owner-follow-up.md 被吞（`2f2c416` 止血）、两个新 spec Purpose TBD（`0e71e4e` 回填）、content-operations-skill 残留 delta 头（`0977359` 剥除）。

- **capability 钉线同批**（跨 skill）：任何 `skills/*/references/adapter-capabilities.yaml` 的 status 值变更，必须同批更新 `shared/product_context/tests/test_adapter_capabilities_schema.py`（EXPECTED_MATRIX 格 + EXPECTED_DISTRIBUTION 计数）及消费方本地全景钉（如 pricing-generator `tests/test_lnkreport_data.py` 的八产品钉）；执行报告给前后值。evidence/notes 措辞更新不动 status 时钉线零改动即绿即证。
- **capability implemented 红线**（跨 skill）：授权 ≠ 运行证据——owner 批准解锁或结构在位只支持 partial/onboarding；升 implemented 需该 skill 对该产品的真实运行先例（各条目 notes 为准，2026-10-05 治理弧线口径）。
- **门禁类建议先查现有守卫**（跨 skill，治理动作，2026-11-27 复利）：提“加一条门禁/测试”前，先确认现有守卫在该场景下是否已经会失败；已会失败则缺的是流程——把步骤和必跑的验证命令写进操作规程，再加测试是冗余的。实证：product-prd-generator 的台账测试在 lnkretail、lnkmember 两次漏登记治理契约层时都已变红，缺的是接入步骤里的治理层登记（现为该 skill SKILL.md「Step 7：治理层登记」）。

## Knowledge Persistence

AI agents don't have cross-session memory. All "memory" lives in files that are read at session start. Convention: **persist non-obvious behavior into files so future sessions don't re-derive or re-break**.

### What to record

- A behavior that reading the code alone wouldn't explain **why** (not what)
- A bug fix that was non-obvious (regex flag, path resolution, venv mismatch)
- A design decision with a rejected alternative that looks tempting

### What NOT to record

- Standard library/framework usage
- Self-explanatory code
- One-off issues unlikely to recur

### Tiered requirements by skill complexity

| Complexity | Examples | SKILL.md sections | `references/troubleshooting.md` |
|---|---|---|---|
| **Complex** (multi-module package) | product-prd-generator, bid-doc-master, doc-generator | 「已知限制」+「设计决策」+「维护规则」 | Required |
| **Medium** (single script / template engine) | material-importer, word-master, ppt-master, company-intro-generator | 「已知限制」 | Optional |
| **Simple** (thin wrapper) | winshang-crawler | — | — |

### Layering — where knowledge goes

| Layer | Location | Read when | Examples |
|---|---|---|---|
| **Cross-cutting** (applies to all skills) | This file (`AGENTS.md`) | Every session start | uv mandatory, word-master calling pattern |
| **Document quality** (applies to document skills and skill writing) | `references/docspec/` | Before generating formal docs or editing skills | PRD evidence chain, bid response matrix, skill writing quality |
| **Skill-specific** (only relevant to one skill) | Skill's `SKILL.md` + `references/` | Skill triggered | doc_map regex choices, reconcile stale cleanup |
| **Shared files** (used by multiple skills) | Each skill keeps a copy + note here | Either skill triggered | domain-tags, term-aliases |

**Promote up, don't duplicate.** If a lesson applies to 2+ skills, move it to `AGENTS.md`. If it only matters to one skill, keep it local.

**纯提示词 skill 的契约分层**（跨 skill 通用）：复杂纯提示词 skill（如 compound-learning）应把 schema / 枚举 / 门槛 / 算法契约放到独立 `references/` 文件作为**唯一权威源**，`SKILL.md` 只保留入口行为、触发场景与链接，不复制 schema/枚举/门槛正文。变更只改 reference 一处，避免两处复制导致漂移。分层原则：入口文件回答"何时用、怎么路由"，reference 回答"具体字段、状态机、算法"。

### 「复利工程」触发词

当用户在完成 OpenCode/skill/OpenSpec 工作后说「复利工程」「沉淀这次经验」「把这次 OpenCode/PRD/投标/方案经验沉淀一下」时，**优先加载 `compound-learning` skill**。

`compound-learning` 是纯提示词 meta-skill，负责开发、调试、部署、文档、方案、PRD、投标、手册、交接包工作的经验复盘与分流写入。它不生成业务文档或代码本身，而是在工作完成后判断哪些经验值得沉淀、写到哪里、哪些不应写入。采用事件驱动的 `capture`（登记 hypothesis/candidate 到临时收件箱）/ `consolidate`（过门槛写入唯一权威位置）双模式，默认先 capture 后 consolidate；不内置 daemon/scheduler。OpenCode 会话分散且无原生定时器，因此用 watermark 增量扫描而非定时循环。详细生命周期契约（三状态、回执 schema、晋升门槛、扫描算法、度量）见 `skills/meta/compound-learning/references/event-driven-lifecycle.md`。

兜底分流规则：

1. 项目内复利（只影响当前项目）→ 写入目标项目 `AGENTS.md` / docs / OpenSpec。
2. 公共 OpenCode 使用复利（影响多个项目或人如何操作 OpenCode）→ 写入 `/opt/code/docs/opencode` 对应手册并更新更新日志。
3. Skill 自身复利（影响某个 skill 或跨 skill 规则）→ 写入本仓库 `AGENTS.md`、对应 `SKILL.md` 或 `references/troubleshooting.md`。
4. 项目/产品域知识 → 写入 `$LANLNK_BASE/out/prd/<项目>/域知识.md`（skill 工作知识，生成区）；已注册产品的 canonical 本体在 `$LANLNK_BASE/30-products/<产品>/ontology/`（2026-09-26 方案 B 迁移后，经晋升并入，双源不并存）。
5. 交接模式/跨系统验收 → 写入对应 `交接包/README.md` 或模板文件。
6. 改了共享文件（如 `domain-tags.md` / `term-aliases.yaml`）→ 检查同步另一边。
7. 用户要求提交时，建议 commit：`docs: persist lessons via 复利工程`。

## Skill Dependencies & Integration Patterns

### Dependency graph

```
═══════════════════════════════════════════════════════════════════
基础设施层（被多个 business / docs skill 复用）
═══════════════════════════════════════════════════════════════════

material-importer ─┬─← product-prd-generator       (doc→md, image extraction)
                   ├─← company-intro-generator     (case retrieval, cert check)
                   ├─← competitor-product-analyzer (markitdown + 图片提取 + OCR)
                   ├─← strategy-brief-generator    (markitdown + 图片提取)
                   ├─← project-proposal-generator  (素材库匹配)
                   └─← requirement-evaluator       (需求材料转换)

word-master ───────┬─← product-prd-generator       (.docx export)
                   ├─← company-intro-generator     (.docx export)
                   ├─← bid-doc-master              (technical/commercial bid .docx)
                   ├─← project-proposal-generator  (立项建议书 .docx)
                   └─← strategy-brief-generator    (战略简报 .docx)

ppt-master ────────┬─← company-intro-generator     (proposal/intro PPT)
/proposal-pptx     ├─← bid-doc-master              (mode=tender 述标 PPT)
                   └─← project-proposal-generator  (立项 PPT)

═══════════════════════════════════════════════════════════════════
独立工具层（不依赖其它自定义 skill）
═══════════════════════════════════════════════════════════════════

doc-generator ─────← playwright skill (builtin)    (runtime screenshots)
                      └ 产出被下游 RAG 系统消费（chunks.jsonl + llms.txt）

pdf-toc-master ───── 独立（pypdf + easyocr，自带 PEP 723 依赖）
mckinsey-pptx ────── 独立（PptxGenJS），与 ppt-master 平级（不同视觉规范）
frontend-slides ──── 独立（PptxGenJS），技术分享场景，与 ppt-master 平级
psql-access ──────── 独立（纯提示词，WSL2 主机 PostgreSQL 访问约定，主机级环境事实非项目代码）
winshang-crawler ─── 独立（自含 src/ + pyproject.toml，独立 git history）
content-operations ─ 独立（lnkwebsite 内容研究→生成→校验→CMS 草稿导入）
content-distribution ─ 消费 content-operations 产出的已发布 article（多渠道适配分发：掘金/GitHub Docs/知乎，adapter pattern，2026-10 由 juejin-publish 重构更名）

ops-manual-generator  独立（纯模板，读项目 IaC 文件输出 Markdown 部署/维护手册）

═══════════════════════════════════════════════════════════════════
website-operations 层（lnkwebsite 站点运营，scope=lnkwebsite；contract skeleton）
═══════════════════════════════════════════════════════════════════

case-operations ───── 复用 content-operations helper（case_payload/validate_case）
product-operations ── 复用 content-operations helper（product_payload/validate_product）
comment-moderation ── 独立（读 comments 表，生成 triage report，不写）
lead-operations ───── 独立（读 leads 表，生成 triage report，不写）
geo-operations ────── 独立（读 geo MCP，生成 GEO drift report，不写）
redirect-audit ────── 独立（对比 redirects 表/nginx/线上，生成 drift report）
seo-audit ─────────── 独立（sitemap/canonical/structured data/meta 审计，不修复）
site-health-operations  独立（systemd/endpoint/DB/磁盘 基线报告，不修复）

注：均为 contract skeleton（只读 + 报告，不自动修改站点；status ready，comment-moderation 为 planned）

═══════════════════════════════════════════════════════════════════
业务决策层（business skill 之间的衔接）
═══════════════════════════════════════════════════════════════════

requirement-evaluator ──→ pricing-generator        (二开清单流转到报价单)
                         (pricing-generator P0.3 检测前置 requirement-evaluator 输出，
                          缺失则自动先跑 requirement-evaluator)

competitor-product-analyzer ─→ product-prd-generator  (改进建议交给 PRD 落地)
                              (复用 doc-generator 的运行时探测/locator 规范，不直接调用)

strategy-brief-generator ─→ product-prd-generator / company-intro-generator / bid-doc-master
                            (战略结论指导下游产品规划/客户方案/投标，但不直接调用)

product-prd-generator ─→ word-master + material-importer + config/ontology/business-ontology.yaml
                         (运行时依赖；不反向被 ontology 调用)

═══════════════════════════════════════════════════════════════════
共享配置层
═══════════════════════════════════════════════════════════════════

config/ontology ────────← product-prd-generator            (business-ontology.yaml: 8 modules, 482 terms)
                         ← competitor-product-analyzer      (read-only 消费 ontology)

$LANLNK_BASE/materials/ ← material-importer                (写入)
                         ← 所有 business skill              (读取)

═══════════════════════════════════════════════════════════════════
元治理层（不产生业务文档，治理 skill 生态本身）
═══════════════════════════════════════════════════════════════════

compound-learning ──→ AGENTS.md / SKILL.md / references/troubleshooting.md
                      (经验回灌到任意 skill 或 /opt/code/docs/opencode 手册)
openspec-practice ──→ 项目 OpenSpec (mi / langchat 等目标项目)
                      (短口令路由到目标项目的 OpenSpec change 工作流)
implementation-package-execution ─→ 项目仓侧消费 released 实施包的标准执行入口
                       (被 openspec-practice 出包流程衔接；校验/preflight/权限宣告/波次执行/return 回执)
docs-archive-manager  独立 (rsync/sha256sum 操作 /opt/code/docs 备份策略)
```

### word-master calling pattern (5 consumers)

```python
# MUST run in word-master dir with uv — NOT python3 (venv mismatch)
subprocess.run(
    ["uv", "run", "python", "-m", "src.main", str(content_path.resolve()), "--output", str(output)],
    cwd=str(word_master_dir),  # skills/word/word-master
)
# content_path MUST be absolute — subprocess cwd changes, relative paths break
# Content package format: .word-content.md (see word-master/src/parser.py)
```

### material-importer reuse (2 consumers)

- **doc→md conversion**: markitdown + LibreOffice (.doc/.xls pre-conversion) → `raw/*.md` + `raw/*_media/` image dirs
- **Case retrieval**: `scripts/case_matcher.py` — scoring weights: industry ×3.0, scenario ×2.5, keyword ×1.5, scale ×1.0, completeness ×0.5
- **Cert check**: `scripts/check_cert.py` — expiry date extraction

### Shared files (update both sides when changing)

| File | Skills sharing it |
|---|---|
| `material-importer/references/domain-tags.md` | material-importer (owner), product-prd-generator, compound-learning |
| `material-importer/references/provenance-evidence-boundary.md` | material-importer (owner), competitor-product-analyzer |
| `material-importer/references/material-classification.md` | material-importer (owner), competitor-product-analyzer, product-prd-generator |
| `product-prd-generator/references/term-aliases.yaml` | product-prd-generator (owner), competitor-product-analyzer |
| `product-prd-generator/references/product-governance/source-reference.schema.json` | product-prd-generator (owner), material-importer, competitor-product-analyzer |
| `product-prd-generator/references/product-governance/layer-reference.schema.json` | product-prd-generator (owner), openspec-practice |
| `product-prd-generator/references/product-governance/ontology-change-set.schema.json` | product-prd-generator (owner), competitor-product-analyzer, openspec-practice |
| `product-prd-generator/references/product-governance/reconciliation-record.schema.json` | product-prd-generator (owner), openspec-practice |
| `product-prd-generator/references/product-governance/implementation-return.schema.json` | product-prd-generator (owner), openspec-practice |
| `product-prd-generator/product_prd_generator/implementation_return_compat.py` | product-prd-generator (owner), openspec-practice, implementation-package-execution（两者**间接**依赖：流程强制运行的 `implementation_return_report.py` 导入并调用本文件；改动 API 或路径前先看这两处流程。另有**文档级同步义务**（2026-12-12）：executor 协议 `implementation-package-execution/references/execution-protocol.md` 文首声明的 `executor_protocol_version` 支持集合必须等于本文件 `SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS`，改任一侧须同步另一侧——由 openspec-practice `tests/test_execution_protocol_contract.py` 跨文件对账） |
| `meta/openspec-practice/references/implementation-package.md` | openspec-practice (owner), implementation-package-execution, product-prd-generator |
| `$LANLNK_BASE/30-products/lnkcre/ontology/domain-knowledge.md` | product-prd-generator (商管 project only; 域知识跟着项目走，不放 skill 目录), competitor-product-analyzer |
| `$LANLNK_BASE/config/ontology/business-ontology.yaml` | product-prd-generator (runtime dependency), competitor-product-analyzer |

> 此表与 `references/scripts/check_docs_consistency.sh` 的 `SHARED_FILES` 数组是**双 source of truth**——改一边必须同步另一边，跑 `check_docs_consistency.sh` 验证。Aspirational readers（"将来应该读但还没接"）不要写进此表，写到 skill 自身的 roadmap/TODO 里，避免 agent 读了做错误假设。

## OpenSpec Workflow

CLI v2.1.0 on PATH. Each change = `openspec/changes/<name>/`.

Workflow entry points are the `openspec-*` skills in `.agents/skills/`（`openspec-propose` / `openspec-new-change` / `openspec-ff-change` / `openspec-apply-change` / `openspec-verify-change` / `openspec-archive-change` 等，全量 12 个见下表）。旧 `.opencode/command/opsx-*.md` slash 命令已随 1.14.1 upstream sync 移除；2.1.0 sync 起实体目录驻 `.agents/skills/`。skill 触发短语仍兼容 `opsx apply` / `openspec apply` 等说法。

| Skill | Action |
|-------|--------|
| `openspec-explore` | Think through problems before/during work (no implementation) |
| `openspec-propose` | Propose a new change with all artifacts in one step |
| `openspec-new-change` | Start new change |
| `openspec-ff-change` | Generate all artifacts at once |
| `openspec-continue-change` | Continue a change by creating the next artifact |
| `openspec-update-change` | Revise a change's artifacts, keep them coherent |
| `openspec-apply-change` | Implement tasks from tasks.md |
| `openspec-verify-change` | Validate implementation |
| `openspec-sync-specs` | Sync delta specs to main specs without archiving |
| `openspec-archive-change` | Finalize |
| `openspec-bulk-archive-change` | Archive multiple completed changes at once |
| `openspec-onboard` | Guided onboarding walkthrough |

Transient artifacts (`proposal.md`, `design.md`, `tasks.md`, `specs/`) are gitignored. Archives go to `openspec/changes/archive/`.

## Adding a New Custom Skill

```bash
# 1. Create skill directory
mkdir -p skills/<category>/<name>

# 2. Write SKILL.md
cat > skills/<category>/<name>/SKILL.md << 'EOF'
---
name: <name>
description: <trigger description>
compatibility: <runtime requirements>
---
<instructions>
EOF

# 3. Add pyproject.toml if Python
# 4. Create symlink
ln -s ../../skills/<category>/<name> .opencode/skills/<name>

# 5. uv sync if Python, npm install if Node
```
