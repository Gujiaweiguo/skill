# Troubleshooting

诊断流程索引。按症状查找，按根因修复。

---

## doc_map：表格行没有提取到

**症状**：`parsed/current-doc-map.json` 中 feature 数量偏少，某些 xlsx 来源文档的表格行丢失。

**诊断步骤**：

1. **检查 `_TABLE_ROW` 正则是否带 `re.MULTILINE`**
   - 历史根因：缺少 `re.MULTILINE` 导致 `^$` 锚点不匹配跨行，整份文档一行都提取不到。
   - 修复：`re.compile(r"^\|\s*(.+?)\s*\|\s*(.+?)\s*\|", re.MULTILINE)`

2. **检查表格 cell 是否被 markitdown 转成 int**
   - markitdown 可能将 "1" 转成 int 1，导致正则匹配失败。
   - 修复：`_TABLE_ROW` 的 group 总是返回 str，但如果上游 cell 是 int，需要 `_stringify_table` 统一转 str。

3. **检查 `_is_noise_heading` 是否误判**
   - `_NOISE_HEADING` 会过滤纯数字行（`\d+\.?\d*$`）、编号行（`[（(][一二三四五六七八九十\d]+[)）]`）。
   - 如果功能名恰好是纯数字或以编号开头，会被误杀。

---

## doc_map：图片证据全部挂到同一个标题

**症状**：某个标题下挂了 50+ 张图片，其他标题没有图片。

**诊断步骤**：

1. **检查 `_nearby_image_refs` 的 `span_end` 计算**
   - `span_end = text.find("\n#", heading_pos + 1)` 找下一个 `#` 标题。
   - 如果文档纯用 `**bold**` 当标题（如万达文档），`text.find("\n#")` 返回 -1，`span_end` 到文件末尾 → 所有图片都挂在第一个 bold 标题下。

2. **检查 `_collect_image_refs` 的 `seen` 去重**
   - `seen` set 用 `"image:{ref_str}"` 做 key，同一图片不应该重复出现。
   - 如果同一图片在不同 feature 里重复，检查 ref_str 是否因 resolve 路径不同而绕过去重。

---

## doc_map：`_media/` 目录的图片找不到

**症状**：`raw/foo_media/` 目录存在且有图片，但 doc_map 没提取到任何图片证据。

**诊断步骤**：

1. **检查 stem 匹配**
   - `foo.docx.md` → `md_path.stem` = `"foo.docx"` → media_dir = `"foo.docx_media"`
   - 但实际目录名可能是 `"foo_media"`（markitdown 去掉了 .docx 后缀）
   - 修复：双候选 `[md_path.stem, md_path.stem.rsplit(".", 1)[0]]` → `["foo.docx", "foo"]`

2. **检查 docs_root resolve**
    - `resolved.relative_to(docs_root)` 如果 docs_root 没 resolve 会抛 ValueError
    - 修复：函数开头 `docs_root = docs_root.resolve()`

---

## doc_map：合同条款分类把普通标题也吸进来了

**症状**：`需求清单.md` 里大量出现 `合同条款组` / `合同字段`，但实际只是“合同模板管理”“结算周期名称”这类派生标题。

**根因**：`_classify_requirement_kind()` 以前按“标题包含合同相关词”做宽松匹配，导致只要正文提到“合同”就会被误判成条款组。

**修复**：

1. **只对精确章节标题启用条款组**
   - 例如：`结算周期`、`账款条款`、`进场条款`、`免租条款`、`预存款条款`、`自定义条款`、`合同模板`、`合同保存草稿`。

2. **派生标题保持原样**
   - 例如：`合同模板管理`、`结算周期名称`、`合同编号`、`合同附件`（若不是独立章节）不要再被提升成条款组。

3. **必要时先看正文上下文**
   - 只有标题本身就是条款章节，且附近正文在描述条款字段/配置项时，才补充 `clause-path`。

---

## doc_map：多来源合同资料合并后海鼎没有压住其他来源

**症状**：合同模块里相同条款/字段在不同来源都出现，但输出里看起来像是平均融合，海鼎的章节骨架不够稳定。

**根因**：合并阶段如果仍按“深度更大就覆盖”处理，其他来源会把海鼎的结构冲掉。

**修复**：

1. **来源优先级固定**
   - 海鼎（`02-competitors/海鼎`）最高。
   - 当前产品基线次之。
   - 客户需求和其他竞品只做补充。

2. **去重时保留更强结构**
   - 同名条款冲突时保留海鼎条目，并把其他来源的证据合并进去。

3. **不要把合并理解成平均值**
   - 合同模块以海鼎骨架为模板，其他来源是补丁，不是同权输入。

4. **华侨城、锦和属于海鼎家族变体**
   - 这两类资料虽然会出现在客户目录里，但合同/蓝图结构仍和海鼎同源（锦和蓝图由"上海海鼎信息科技有限公司"编写）。
   - 处理时按"海鼎家族"优先，不要把它们当成全新模板族。
   - 代码中 `_source_family()` 扫描整个路径段（不限于 `/02-competitors/`），所以 `01-customer-requirements/上海锦和/` 和 `01-customer-requirements/深圳华侨城/` 也能命中家族优先级。

5. **家族变体标题归一**
   - 三家文档风格不同：海鼎用"结算周期""账款条款"，锦和用"固定租金计算方式""进场管理业务说明"，华侨城用表格行"正式合同""结算管理"。
   - `_FAMILY_CLAUSE_ALIASES` 把变体标题精确映射到海鼎标准条款名，使三家在合并时自然对齐到同一骨架。

---

## reconcile：所有 capability 都带 "spec has no doc evidence yet" gap

**症状**：明明 doc_map 有匹配的 feature，但 reconcile 结果里每个 capability 都有这个 gap。

**诊断步骤**：

1. **检查 `normalized_term` 是否和 spec ID 一致**
   - term-aliases.yaml 必须把中文 heading 映射到**英文 spec ID**（如 `CONTRACT_MANAGEMENT`）。
   - 如果映射缺失，doc feature 的 `normalized_term` 是中文（如"合同管理"），spec ID 是英文（`CONTRACT_MANAGEMENT`），`by_id[term]` 匹配失败。
   - 修复：在 term-aliases.yaml 补充映射。

2. **检查 `stale_markers` 是否包含过时 gap 文本**
   ```python
   stale_markers = ("spec has no doc evidence yet", "doc gap: code has it but doc does not mention it")
   ```
   - 如果改了初始 gap 文本，这里也要同步更新。

---

## reconcile：unmatched 需求全是噪音

**症状**：`_add_unmatched_customer_requirements` 产出的 missing capabilities 里出现编号、元数据、公司名等垃圾。

**诊断步骤**：

1. **检查 noise 正则**
   - `_add_unmatched_customer_requirements` 里的 noise 正则过滤纯数字、编号（`FW01`、`GC01`）、公司名（`.*公司`）、通用描述（`.*管理$`）等。
   - 新出现的噪音模式需要加到正则里。

2. **检查 depth 过滤**
   - `depth > 3` 的 feature 被跳过。如果客户文档层级很深，调高阈值。
   - 但调高阈值会引入更多噪音，需要平衡。

3. **常见噪音示例**（已过滤）
   - 纯编号：`FW01`、`L02-01`、`GC-003`
   - 元数据：`文档编号`、`版本`、`密级`、`修改原因`
   - 公司名：`某某科技`、`某某集团`
   - 通用章节：`前言`、`目录`、`附录`、`审核`

---

## reconcile：unmatched 需求超过 80 条被截断

**症状**：客户实际提了 100+ 个不同功能点，但 missing 只显示 80 条。

**诊断步骤**：

1. **封顶逻辑在 `sorted_terms[:80]`**
   - 排序：深度优先（depth 1-2 优先）+ 客户数倒序。
   - 如果想看全部，临时改成 `sorted_terms` 或调大阈值。
   - 但超过 80 条会导致 PRD 过长且充满噪音，80 是经验值。

---

## word_export：`ModuleNotFoundError: docx`

**症状**：word_export 调用 word-master 时报 `ModuleNotFoundError: No module named 'docx'`。

**诊断步骤**：

1. **不要直接用 `python3` 调用 word-master**
   - word-master 有自己的 `.venv`，直接调用会用错误的 venv。
   - 正确调用：
     ```python
     subprocess.run(
         ["uv", "run", "python", "-m", "src.main", content_path, "--output", output],
         cwd=word_master_dir,
     )
     ```

2. **检查 word-master 目录是否 `uv sync` 过**
   - `cd skills/word/word-master && uv sync`

---

## word_export：内容包路径找不到

**症状**：word-master subprocess 报 `FileNotFoundError: xxx.word-content.md`。

**诊断步骤**：

1. **内容包路径必须是绝对路径**
   - `render_docx` 用 `content_path.resolve()` 转绝对路径再传给 subprocess。
   - 原因：subprocess 的 `cwd` 切换到 word-master 目录后，相对路径失效。

---

## word_export：`int` object has no attribute `startswith`

**症状**：构建 `.word-content.md` 时报 int 相关 AttributeError。

**诊断步骤**：

1. **检查表格 cell 类型**
   - markitdown 可能将数字 cell 转成 int。
   - 修复：`_stringify_table` 函数统一把所有 cell 转成 str。

---

## 全局：`pip install` 安装包失败或被纠正

**症状**：用 `pip install xxx` 安装包，被用户纠正。

**根因**：本项目强制使用 `uv`，不允许 `pip` 或直接 `python3`。

**正确做法**：
```bash
cd skills/business/product-prd-generator && uv sync
cd skills/word/word-master && uv sync
```

添加新依赖：`uv add xxx`（不要 `pip install`）。

---

## 需求提取：总需求数突然暴增或暴跌

**症状**：重跑后需求数从 ~5000 变成 ~50 或从 ~50 变成 ~5000。

**诊断步骤**：

1. **检查 dedup key**：`extract()` 中 requirements 的 dedup key 必须是 `(normalized_term, source_file)`，**不是 `normalized_term` 单独**。宽泛 alias 会把不同 heading 归一化到同一 term，单 key dedup 会坍缩到只剩 ~1 条/能力。

2. **检查 alias 长度排序**：`_normalize_term` 必须按 alias 长度降序匹配。不排序会导致 "合同"（2字）抢匹配 "合同模板"（4字）。

---

## 需求提取：噪音太多（图片路径、table 残留、JSON 块）

**症状**：需求清单里出现 `| ---`、`![image](data:image/png;base64,...)`、`{"data": {...}}` 等。

**诊断步骤**：

1. **检查 `_is_noise_text`**：这个函数过滤 table artifacts（`^\|`）、image paths（`!\[`）、JSON blocks（`^\{`）、sentence-like text（含 `。！？`）。如果遗漏新噪音类型，在这里加 pattern。

---

## Word 导出：`ValueError: All strings must be XML compatible`

**症状**：word-master 报 control character 错误。

**根因**：`nearby_text` 从 markdown 提取，可能含 `\x00-\x1f` 控制字符。

**修复**：`word_export.py` 的 `_sanitize` 函数用 `re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)` 清除。所有写入 docx 的文本都必须过 `_sanitize`。

---

## 匹配率：两阶段匹配没有提升

**症状**：实现两阶段匹配后，匹配率持平或微降。

**这是正常的。** 两阶段匹配提升**精确度**（匹配到正确业务域），不提升**召回率**。召回率瓶颈在 ontology 术语覆盖率（当前 482 术语）。提升匹配率的唯一路径是扩 ontology 术语。

---

## Ontology 文件缺失：匹配率从 17% 降到 12%

**症状**：匹配率突然从 17% 降到 ~12%。

**根因**：`$LANLNK_BASE/config/ontology/business-ontology.yaml` 文件缺失或路径错误。

**诊断步骤**：
1. 检查环境变量：`echo $LANLNK_BASE`
2. 检查文件存在：`ls $LANLNK_BASE/config/ontology/business-ontology.yaml`
3. doc_map 的 `_load_aliases` 会优雅退化到纯 term-aliases 匹配（不报错），但匹配率降低。

---

## YAML OrderedDict 序列化导致 yaml.safe_load 报错

**症状**：`yaml.safe_load()` 报 `ConstructorError: could not determine a constructor for the tag 'tag:yaml.org,2002:python/object/apply:collections.OrderedDict'`。

**根因**：Python 代码中用 `OrderedDict` 构建数据结构，然后 `yaml.dump()` 写入文件时序列化为 `!!python/object/apply:collections.OrderedDict` tag。`yaml.safe_load()` 不认识这个 Python 特有 tag。

**修复（写入侧——预防）**：

**永远不要把 OrderedDict 直接 yaml.dump 到文件**。先转普通 dict：

```python
# WRONG
from collections import OrderedDict
data = OrderedDict([("a", 1), ("b", 2)])
yaml.dump(data, f)  # 写入 !!python/object/apply:collections.OrderedDict

# CORRECT
data = {"a": 1, "b": 2}  # Python 3.7+ dict 保序
yaml.dump(data, f)
```

如果必须用 OrderedDict 构建逻辑，dump 前递归转换：

```python
def to_plain(obj):
    if hasattr(obj, 'items'):
        return {k: to_plain(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [to_plain(i) for i in obj]
    return obj

yaml.dump(to_plain(data), f)
```

**修复（读取侧——恢复）**：

如果文件已经被污染，用 `yaml.unsafe_load()` 读取，转 dict 后重写：

```python
data = yaml.unsafe_load(open(path, encoding='utf-8'))
data = to_plain(data)  # 递归转普通 dict
yaml.dump(data, open(path, 'w', encoding='utf-8'), ...)
```

---

## YAML 重命名后正文残留旧名称

**症状**：YAML 中 entity key 已改（如 `租赁条件 → 条件报批`），但 PRD 正文里多处仍显示旧名称。

**根因**：`dict[new_key] = dict.pop(old_key)` 只改了 key，**不改 value 中的字符串引用**。旧名称出现在：document name、field desc、constraints、sources、scenario、workflow 等 string 字段中。

**修复**：

重命名时必须递归替换所有 string value：

```python
def replace_in_dict(d, old, new):
    if isinstance(d, dict):
        return {k.replace(old, new) if isinstance(k, str) else k: replace_in_dict(v, old, new)
                for k, v in d.items()}
    elif isinstance(d, list):
        return [replace_in_dict(i, old, new) for i in d]
    elif isinstance(d, str):
        return d.replace(old, new)
    return d

mfs = replace_in_dict(mfs, "租赁条件", "条件报批")
```

**验证**：替换后全文搜索确认零残留（排除 codebase-features.json，那是代码扫描结果反映实际代码用词）。

---

## field-specs YAML 丢失实体

**症状**：PRD 渲染后某些 entity 变成空壳（只有 `- ✅ capability` 一行），之前有完整字段定义。

**根因**：
1. OrderedDict 序列化失败（见上条）导致 yaml.safe_load 无法读取文件→部分数据丢失
2. Python 脚本中 `mfs["招商管理"] = dict(new_zs)` 覆盖时遗漏了某些 key

**诊断步骤**：

```python
import yaml
mfs = yaml.safe_load(open('module-field-specs.yaml', encoding='utf-8'))
for mod in mfs:
    for k, v in mfs[mod].items():
        docs = v.get('documents', {}) if isinstance(v, dict) else {}
        if not docs:
            print(f"  ❌ {mod}/{k}: 空")
```

**预防**：每次大改 YAML 后运行此检查。entity 有 sub_function 但无 documents = 空 = 误导用户。

---

## OCR 数据模型：PRD 中表数量远少于 OCR 提取数量

**症状**：`ocr_to_features.py` 报告 214 张表，但 PRD "3A. 合同数据模型" 章节只显示 98 张。

**根因**：OCR 表名标题（如 `数据结构 m3newcontractrequest（新合同申请）`）经过 `_normalize_term()` 后全部归一到同一业务术语（如 `lease-contract-management`）。`_parse_requirements()` 用 `normalized` 做 dict key 去重，同 key 的后续条目被丢弃。

**诊断**：
```bash
cd skills/business/product-prd-generator
uv run python -c "
from pathlib import Path
from product_prd_generator.doc_map import _parse_requirements, _load_aliases
aliases, ontology = _load_aliases(Path('.'))
md = Path('<docs_root>/02-competitors/海鼎/业务逻辑/_extracted/haiding-data-model.md')
reqs = _parse_requirements(md, Path('<docs_root>'), aliases, ontology)
print(f'reqs: {len(reqs)} (expected 214)')
# Check if specific tables survived
for kw in ['m3newcontract', 'm3modifycontract']:
    print(f'  {kw}: {sum(1 for r in reqs if kw in str(r.function))}')
"
```

**修复**：`_parse_requirements()` 中，以 `数据结构` 开头的标题用 heading 原文做 dedup key（而非 normalized term）。已修复。

---

## OCR 数据模型：bold-heading 不被 `_BOLD_HEADING` 正则匹配

**症状**：`ocr_to_features.py` 输出的 `haiding-data-model.md` 中 bold 标题没有被 `_parse_markdown()` / `_collect_heading_candidates()` 提取。

**根因**：`_BOLD_HEADING = re.compile(r"^\*\*(.+?)\*\*\s*$")` 要求 bold 文本后只有空白和行尾。如果字段信息跟在 `**` 同一行（如 `**数据结构 table（名）** 20字段 ✅ ...`），正则不匹配。

**修复**：字段信息放在 bold 标题的**下一行**：
```markdown
**数据结构 m3contract（合同表）**

20字段 ✅ uuid, fversion, ...
```

---

## OCR 噪音：`all-ocr.md` 被当作需求源

**症状**：PRD 需求清单中出现 `OCR 提取结果汇总` 作为 source_file，heading 为 `image42.png` 等图片文件名。

**根因**：`ocr_extract.py` 生成的人类可读汇总 `all-ocr.md` 是合法 markdown，被 `_iter_markdown_files()` 自动发现并解析。

**修复**：PRD 生成前删除 `_extracted/all-ocr.md`。只保留 `haiding-data-model.md`（结构化转换结果）。

---

## 实施分期：P0 被切成"每模块一点"而非闭环

**症状**：PRD 生成交接文档后，业务系统按模块孤立实现，P0 验收时发现端到端链路跑不通（如"招商-合同-出账"做完了，但合同终止/清算/保证金退还缺失，无法退出）。

**根因**：分期时按模块名（资源/招商/合同/财务）切片，而非按业务闭环切片。每个模块"做一点"看似 P0 完成，但跨模块链路断裂。

**诊断步骤**：

1. **检查 P0 验收标准是否是端到端场景**
   - 错误：P0 = 资源 CRUD + 招商 CRUD + 合同 CRUD + 财务 CRUD
   - 正确：P0 = 资源建档→招商成交→合同生效→应收出账→收款核销→变更/终止→清算→保证金/预存款结清→资源释放

2. **检查财务 P0 是否包含退出能力**
   - 常见遗漏：只做到"出账/收款/核销"，缺少合同变更、终止、清算、保证金冲抵/退还、预存款余额管理。
   - 判断：如果不能从"合同生效"走到"合同退出+资源释放"，P0 不是闭环。

3. **检查对象 taxonomy 是否先统一**
   - 商管"铺位"被窄化为只有商铺，遗漏了单元/场地/广告位/车位/多经点位。
   - CRM"客户"被窄化为只有企业客户，遗漏了线索/联系人/门店/渠道伙伴/会员。

**修复**：

- P0 必须按业务闭环定义验收主链路（一段文本流，从入口到退出）。
- 分期表里每项必须标注"必须包含"清单，而非只写模块名。
- PRD 生成侧只输出交接文档（差异+分期+验收链路），不直接改业务系统代码。

---

## PRD→代码：术语映射缺失导致差异分析变成猜测

**症状**：交接文档中"能力域对照"表只列了中文业务名或只列了英文 OpenSpec ID，无法判断代码已有能力是否对应 PRD 业务单据。

**根因**：PRD 是中文业务单据与流程，代码是英文工程能力 ID，两者之间没有显式映射表。

**诊断步骤**：

1. **检查对照表是否双列**
   - 必须同时列出：PRD 业务名 | 代码 OpenSpec 能力 ID | 状态(existing/partial/missing/defer)

2. **检查同名不同义的情况**
   - 案例：PRD"预存款" vs 代码 `surplus` / `advance charge`——语义可能不完全一致，需要独立账户模型。
   - 案例：PRD"铺位" vs 代码 `shop` / `unit` / `resource`——可能是多种资源类型的统称。

3. **检查状态标注是否有证据**
   - `existing` 必须有端到端可验收证据，不能只因为"有这个 API"。
   - `partial` 要写清楚缺什么（模型/API/页面/闭环之一）。

**修复**：交接文档的对照表必须双列+状态+差距说明。不确定的项标为"待确认"，不要猜。

---

## PRD→实施：上下文漂移成代码实现

**症状**：PRD skill 会话中，agent 开始直接修改业务系统代码（如 `/opt/code/lnkcre/backend`），而不是输出交接文档。

**根因**：PRD 生成上下文和代码实现上下文混在一个会话里，agent 倾向于"顺手改了"。

**预防**：

- PRD skill 的输出边界是文档（产品PRD.md + 交接文档），不是代码。
- 业务系统代码修改应由业务系统自己的会话基于交接文档执行。
- 如果 PRD 会话中需要读代码做差异分析，只读不写。

**修复**：发现漂移时，立即停止代码修改，将已做的代码 todo 标记为 cancelled，回到文档输出。

---

## coverage-validate：匹配率突然跌到 15% 左右

**症状**：`--mode coverage-validate` 输出匹配率明显偏低（15%~20%），但 docs_root 下文档齐全、ontology 文件存在、客户需求清单已生成。

**诊断步骤**：

1. **检查 SKILL.md / 命令行里写的 docs-root 路径是否与磁盘实际路径一致**
   - 历史根因：SKILL.md 写的是 `$LANLNK_BASE/raw/prd-商管系统`，但实际路径是 `$LANLNK_BASE/raw/prd-商管系统`。`doc_map._load_aliases()` 在找不到 ontology 时**静默退化**到纯 term-aliases 匹配（不报错），导致 ontology 从未加载，匹配率从应有水平跌到 ~15%。
   - 自检：
     ```bash
     ls "$LANLNK_BASE/raw/prd-商管系统" 2>/dev/null || echo "❌ docs-root 路径错"
     ls "$LANLNK_BASE/config/ontology/business-ontology.yaml" || echo "❌ ontology 路径错"
     ```
2. **确认 ontology 是否真的被加载**
   - 在 doc_map 里加一行临时日志，或检查 `parsed/current-doc-map.json` 的 alias 数量。ontology 没加载时 alias 数会少 60%~80%。

**修复**：SKILL.md 里凡涉及文件系统路径，必须明确"配置项名 vs 磁盘实际路径"的对应关系。改完路径后立即重跑 coverage-validate 看匹配率是否回到 30%+ 区间。

---

## coverage-validate：matched 卡在天花板，怎么扩 ontology 都不涨

**症状**：扩 ontology terms 后，caps 数量上升、客户需求匹配数也上升，但 `matched` 数量卡死在某个值（如 128）不再增长。

**诊断步骤**：

1. **检查 reconcile 是否包含 `_add_spec_referenced_capabilities`**
   - 历史根因：reconcile 默认只把"代码已实现的 spec"加入矩阵。ontology 定义但代码未实现的 spec（即真正的缺口 spec）不会进矩阵，导致矩阵低估覆盖度上限。
   - 现象：`missing` 列空，但 `code_status=missing` 的 spec 不出现在 capability_map 里。

**修复**：reconcile 增加 `_add_spec_referenced_capabilities()`：扫描 ontology 里所有 spec ID，凡未在 code_map 命中的，作为 `code_status=missing` 的能力加入 capability_map。这样矩阵才能把"客户提了需求 + ontology 有定义 + 代码/spec 缺失"的真缺口暴露出来。本次实战中 matched 从 128 突破到 145。

---

## coverage-validate：明显同义的中文 term 互相不匹配

**症状**：客户需求里有 "合同管理"，doc_map 里 feature heading 是 "合同 管理"，两者明显同义但归到不同 normalized_term，匹配率偏低。

**诊断步骤**：

1. **检查 `_normalize_clause_heading` / `_normalize_term` 是否清理中文间空格**
   - 历史根因：markitdown / 手写 markdown 经常在中文字符之间插入空白（全角空格、制表符、换行），dedup key 因此分裂。
   - 自检：在 normalized term 列表里搜索带空格的 term（如 `合同 管理`），有命中就是这个问题。

**修复**：normalize 阶段加一行中文间空格清理：
```python
import re
clean = re.sub(r'(?<=[\u4e00-\u9fa5])\s+(?=[\u4e00-\u9fa5])', '', clean)
```
注意：只清理"中文↔中文"之间的空白，保留"中文↔英文"或"英文↔英文"之间的正常空格。

---

## reconcile：大量 spec 被判 `code_status=missing`

**症状**：reconcile 输出几十条 `code_status=missing` 的 spec，看上去代码几乎啥都没实现，但 MI 团队反馈这些功能其实都有。

**诊断步骤**：

1. **先确认目标项目 code_map 是不是漏扫了**
   - 历史根因（MI 项目案例）：MI code_map 扫描脚本有 bug，29 个已在 openspec 但代码未引用的 spec 全部被误判为 missing。MI 修复后 code_map 引用从 108 个 spec ID 涨到 137 个。
   - 不要直接判"代码没实现"，先让目标项目团队复核 code_map。
2. **诊断命令**（在目标项目根目录）：
   ```bash
   openspec list --json | jq '.[].id' | wc -l        # openspec 已有 spec 数
   grep -rc "spec:" openspec/specs/ 2>/dev/null      # 代码侧引用计数
   ```

**修复**：reconcile 输出 `missing` 时，把"目标项目 code_map 漏扫"列为首要排查方向，再判定代码真的没实现。本次实战中 MI 修复 code_map 后，29 个误判 missing 全部消除。

---

## reconcile：明明 spec 存在却报 missing

**症状**：openspec/specs/ 目录下确实有 `<spec-id>` 目录，但 reconcile 把它判为 `code_status=missing` 或 `gap: spec-not-found`。

**诊断步骤**：

1. **检查 ontology 里写的 spec ID 与 openspec 实际目录名是否完全一致**
   - 历史根因：ontology 写 `inventory-management`，但 openspec 目录是 `material-inventory-documents`，spec ID 字符串不匹配，reconcile 找不到对应 spec。
   - 类似案例：`budget-planning` vs `asset-budget-planning`、`report-center` vs `report-manager`、`business-dashboard` vs `workbench-dashboard`、`footfall-collection` vs `footfall-reporting`。

2. **诊断命令**：
   ```bash
   # 列出 ontology 引用的所有 spec ID
   grep -E '^\s+spec:\s' "$LANLNK_BASE/config/ontology/business-ontology.yaml" | sort -u
   # 列出 openspec 实际目录
   ls openspec/specs/
   # 对比差异
   ```

**修复**：扩 ontology 时新增的 spec ID 必须 `ls openspec/specs/` 校验。已存在但命名不一致的，**优先改 ontology 对齐 openspec**（不要反向改 openspec 目录名，会破坏 change 引用）。

## 如何为新项目设计 ontology

当一个新产品（CRM / 会员系统 / 财务系统等）首次接入本 skill 时，需要为它写一份 `ontology.yaml`。本章节给出设计原则与反例。

### 设计原则

1. **按功能聚合切模块，不按架构层切**

   错的：按 v2-strategy 风格的「Business Domain / Supply Chain / Runtime / Operations」4 层切。PRD 读者不熟悉这种架构层划分。

   对的：按业务功能切 7-8 个模块，对齐商管 8 模块规模。例：
   - langchat 8 模块：数字员工与契约 / 能力治理与发布 / 工作流与蓝图 / 构建管道 / 运行时执行 / 部署与流量治理 / 知识治理 / 策略与评估
   - LnkChatBI 8 模块：数据源管理 / 问数会话 / 术语库 / SQL 训练数据 / 自定义提示词 / 分析记录 / 向量化校准 / OpenClaw 集成

2. **模块数控制在 7-8 个**

   太少（< 5）：模块太大，PRD 单章节过长，读者疲劳。
   太多（> 12）：模块太碎，PRD 章节切换频繁，缺乏整体感。
   商管 12 个已是上限，新产品建议 7-8 个起步，后续按需扩。

3. **每个 sub_function 必填 4 字段**

   ```yaml
   <sub_function_name>:
     capabilities: [<spec-id-1>, <spec-id-2>]   # 英文 kebab-case
     role: <负责角色>                              # 中文，如「平台架构 / 产品」
     scenarios:
     - name: <场景名>
       description: <场景描述，含状态机/边界/与v1差异>
       source: <权威来源，如 v2-strategy/02 §6.1 BD-01>
     terms: [<CN 术语 1>, <CN 术语 2>, ...]      # 用于术语归一
   ```

4. **capability ID 用英文 kebab-case**

   - 对的：`digital-employee-definition` / `application-contract` / `text-to-sql`
   - 错的：`DigitalEmployeeDefinition` / `数字员工定义` / `digitalEmployeeDefinition`

   英文 kebab-case 与 OpenSpec spec 目录命名一致，便于交叉引用。

5. **状态混排可以接受**

   新产品 ontology 通常同时包含「当前事实」和「v2 目标态」。例如 langchat 「工作流与蓝图」模块下：
   - `WorkflowSpec`（当前事实，ADR-001 文档事实）
   - `BlueprintCandidate` / `BlueprintVersion`（v2 目标态）

   不要试图只放 v2 目标态（PRD 会与现实脱节）或只放当前事实（PRD 无法呈现路线图）。

### 反例警告

**反例 1**：langchat ontology 含商管模块

```yaml
# ❌ 错的：langchat 不涉及招商/合同/财务
modules:
  数字员工与契约: ...
  招商管理: ...        # ← 删除！langchat 完全不涉及
  合同管理: ...        # ← 删除！
```

后果：跑 `--project langchat` 时，PRD 章节会出现空的「招商管理」「合同管理」（因为 langchat 客户需求里没人提招商/合同，但 ontology 强制渲染章节）。

**反例 2**：LnkChatBI ontology 含 langchat 概念

```yaml
# ❌ 错的：LnkChatBI 不做工作流
modules:
  数据源管理: ...
  工作流定义: ...      # ← 删除！这是 langchat 的概念
  SkillRelease: ...   # ← 删除！
```

后果：跑 `--project LnkChatBI` 时，术语归一会把 langchat 域关键词（如「工作流」）误归到 LnkChatBI 模块。

**反例 3**：用架构层名作模块名

```yaml
# ❌ 错的：「Supply Chain」对 PRD 读者不友好
modules:
  Business Domain Layer: ...
  Supply Chain Layer: ...
  Runtime Layer: ...
```

PRD 是给业务方/产品经理看的，不是给架构师看的。模块名应该是业务名词。

### 验证方式

写完 ontology 后，用以下命令验证：

```bash
cd <skill>
uv run python -c "
from product_prd_generator._paths import ontology_path_for_project
import yaml
p = ontology_path_for_project('<project>')
print(f'ontology path: {p}')
print(f'exists: {p.is_file()}')
data = yaml.safe_load(p.read_text(encoding='utf-8'))
modules = list(data.get('modules', {}).keys())
print(f'modules ({len(modules)}): {modules}')
# 检查不应含的模块（针对新产品定义）
forbidden = ['资源管理', '招商管理']  # 按需调整
for mod in forbidden:
    assert mod not in modules, f'forbidden module present: {mod}'
print('ontology OK')
"
```

进一步跑端到端 generate 验证（参考 SKILL.md「添加新产品的步骤」Step 6）。

### 持续维护

- **加新对象**：v2 战略迭代出新对象（如 langchat v2 加了 BuildRun），在对应模块的 sub_functions 加一项
- **改 capability ID**：必须同步改 term-aliases.yaml 的 key（否则术语归一失效）
- **删 sub_function**：检查是否被 term-aliases 引用，被引用的不能直接删（先清掉引用）
- **跨产品复用**：如果一个 capability 在多个产品出现（如 `api-key-auth` 在 langchat 和 LnkChatBI 都有），各产品的 ontology 独立列即可，不需要建跨产品 ontology

### 样板参考

| 产品 | 路径 | 模块数 | 行数 | 权威源 |
|---|---|---|---|---|
| 商管（基线） | `$LANLNK_BASE/config/ontology/business-ontology.yaml` | 12 | 1572 | materials + 历史 PRD |
| LnkChat | `$LANLNK_BASE/30-products/lnkchat/ontology.yaml` | 8 | ~270 | v2-strategy/02（Frozen 2026-07-19） |
| LnkChatBI | `$LANLNK_BASE/30-products/lnkchatbi/ontology/ontology.yaml`（2026-09-26 自 `out/prd/LnkChatBI/output/ontology.yaml` 迁入） | 8 | ~200 | 域知识.md + AI产品族架构.md |

读这些样板时，注意每个的 `source:` 字段标注了权威源，是设计判断的依据。

## product-governance：implementation-return schema 词表与 implementation-package 契约不一致

**现象**（2026-10-21 回执吸收 pilot 实证）：`references/product-governance/implementation-return.schema.json` 的 `review_status` enum 是 `["incomplete","pending","accepted","rejected"]`，而 openspec-practice 契约 `skills/meta/openspec-practice/references/implementation-package.md`（v1.8+）与全部实际回执使用的生命周期是 `pending → reviewed → absorbed`。两侧词表不同源；schema 校验按现状会把真实回执判为非法。

**处置**：schema 归本 skill（product-prd-generator）治理域。对齐方向建议以契约为准（enum 改 `pending/reviewed/absorbed` + 保留 `rejected`），同时对 `changes[]` 键名（`id`/`change_id`/`change` 三套并存）与 `proposed_updates`（自由文本 vs 结构体）做一次收口；改前先盘点 docs 仓全部存量回执的实际形状（30+ 件），避免 schema 收紧把历史回执打成非法。owner 裁决前，回执校验以契约为准、schema 仅作结构参考。

**2026-10-21 已收口（enum 对齐契约词表 + 兼容字段），遗留：野值映射表待 owner 裁决。**

**Owner 口径（2026-10-21 裁决，A+B+C）**：11 件存量野值/缺失 review_status 全部裁 `absorbed`（执行计划见 docs 仓 lnkcrm reconciliation `review-status-migration-plan-20261021.md`，等在途会话落地后一批执行）。三条判定口径随裁决生效：①回执字段与台账矛盾时以 ledger decision_log 为准，迁移时同步修正回执陈旧字段；②push 由后续整链完成时 absorbed 不被 `pushed:false` 阻塞，迁移时回填 true 并注记证据来源；③**verification-only 批次的吸收证据形态 = waves 收口文本 + S6 台账快照（无 ledger change 实体），接受为有效 absorbed 证据**——后续同类回执（如 s6-d1b 形态）判定沿用此模板。

## implementation-return 报告：已吸收（`absorbed`）的镜像回执在归一化视图里报 `review_owner` 缺失

**症状**（2026-12 lnkretail 两批实证）：`implementation_return_report` 对一份 `review_status=absorbed` 的 Docs 镜像回执给出三段结果——原文严格校验 0 错误，归一化视图却报 1 项 `'review_owner' is a required property`，同时动作清单里有一条 `{"field": "review_owner", "action": "projected-out"}`。项目侧原始回执（`pending`）在原文与视图下都通过。

**根因**：归一化视图按设计只保留契约键，`review_owner` 被投影丢弃并如实记为 `projected-out`；共享 schema 规定 `absorbed` 时 `review_owner` 必填，这条条件校验在视图里必然失败。是视图投影的结果，不是源件缺陷。

**处置**：三段结果如实登记——原文通过、视图报错并注明原因；不要为了让视图通过去改源件或镜像，也不要把它表述为源件严格校验失败。CLI 退出码以原文结果为准（原文通过即 0）。日后若要让视图自洽，需在本模块或 compat 归一里保留 `review_owner`，属代码变更，另走 change。

**验证**：对同一批的 `pending` 原件与 `absorbed` 镜像各跑一次 `uv run --extra dev python -m product_prd_generator.implementation_return_report <file>`，比对 `source`、`normalized` 与 `normalization.actions` 三处。

## 活状态测试：产品代码仓推进后 lnk<X> fixture 族集体失败

**现象**（2026-10-26 lnkcard 实证）：产品代码仓归档 change / 产生提交后，断言**真实仓库当前状态**的测试族集体失败（本轮 4 个：`test_product_governance_contracts` 的 authority 语义、`test_paths` 的 resolve_code_root 门禁、`test_code_map_rules` 的真实仓提取、`test_empty_baseline_reconcile` 的合成用例污染）。这不是回归，而是**基线漂移**：fixture 快照停留在 onboarding 时的空仓状态（零提交、openspec/specs 空）。

**处置**：按当前已核实基线推进断言，而不是回退产品仓或加 skip。本轮推进实例（empty → populated，lnkcard `b82863d` → `c18f34d`）：

1. `authority["code"]`：`present-unconfirmed` → `complete`（由真实归档 change 驱动；complete 只表示"代码基线已建立"，不代表能力全量完成）；
2. `resolve_code_root`：authority complete 后信任 company.yaml 登记的 code_root，不再要求显式 `--code-root`；
3. 真实仓提取：empty-baseline limitation 消失、commit_sha 为真实 HEAD、spec capabilities = 实际 scope 集合；断言 scope 集合而非逐字符 SHA（SHA 每次提交都变）；
4. 合成用例隔离：凡构造合成 code_map 的用例，`source_path` 必须指向 tmp_path——reconcile 会读 `<source_path>/openspec/changes/archive/` 归档证据，指向真实仓会被新归档污染（本轮 4→8 capability 污染实例）。

**预防触发器**：产品每次归档 change（或首次产生提交）后，同步检查该产品在 `tests/` 的 fixture 族；活状态断言只锚定「结构性不变量」（scope 集合、authority 状态机、语义门禁），不锚定易变值（SHA、条数快照）。

**关联设计决策**：reconcile 的基线三态语义（empty → present-unconfirmed 播种；populated → 不播种走 spec 驱动；populated + 产品级 `ontology_roadmap_seeding` 开关 → 本体目标能力以 missing roadmap 项播种）见 `code-map-rules-lnkcard.yaml` 与 reconcile `_add_ontology_declared_capabilities`。

## 生成区：裁决追写后 PRD 即过时 / 重生成覆盖手写 manifest

**症状一**：PRD 内容缺最新 Owner 裁决（能力数/场景数与 ontology 实际不符，或某条补充裁决整块缺失）。

**根因**：生成区产物在裁决追写入 ontology 之后即过时——生成（git 提交 A）早于最后一笔裁决入库（提交 B），时序差几分钟即产生缺口（实证：lnkretail 2026-11-22，v0.1 生成 21:23 早于 D-015 补充裁决入库 21:36 共 13 分钟，缺 22 角色全集与审批矩阵；另：principle 层有而 scenario 层无的裁决不会渲染进 PRD——渲染只吃 scenario）。

**处置**：收口会话在**最后一笔台账/ontology 提交之后立即重跑生成**；审阅生成区时先比对 manifest 的 capability/scenario 计数与 ontology 实际计数，再抽关键词；裁决文本落 ontology 时**必须建 scenario**（仅写 principle/statement 不会进 PRD）。

**症状二**：重生成后手写在 `generation-manifest.md` 里的晋升清单/重生成记录丢失。

**根因**：manifest 是渲染模板产物，每次重生成整体覆盖（实证：同会话两次覆盖）。

**处置**：持久记录（晋升清单、重生成记录、审阅报告）放产品 `30-products/<产品>/reconciliation/` 与 `prd/README.md`，manifest 只作当次导出视图；重生成后按 reconciliation 记录重建 manifest 增补段。

## 能力状态：业务 scope 归档后能力清单塌缩为 scope ID（archive-evidence-driven 口径）

**症状**：产品代码仓首批业务 change 归档后重跑生成，本体目标能力全部消失，能力清单只剩 OpenSpec scope ID 且全记 `existing`（2026-11-25 lnkretail 实证：48 项 present-unconfirmed → 11 项 scope `existing`，蓝图每条目标能力盖“✅ existing”）。

**根因**：空基线播种（`_add_ontology_declared_capabilities`）只在 specs 扫描零产物时触发；业务 scope 出现后基线不再为空，播种停摆，而 scope ID 经 specs 扫描直接进入 `by_id`。归档提案的能力声明是表格或缺省，也不是 `archive_evidence` 能识别的 `### New Capabilities` 列表。

**处置**：新增 `product_prd_generator/archive_status.py`（按产品 opt-in）。规则文件写 `archive_evidence_driven.enabled: true` 后，`reconcile()` 末尾把 `by_id` 重建为本体能力清单：未被归档覆盖的记 `present-unconfirmed`（已是目标能力种子的条目原样保留，空基线场景输出不变）；只有“显式能力映射 + 归档目录（proposal/tasks/verification-report 齐全、tasks 全勾）+ 映射里的 40 位 `verification_sha` 是 HEAD 祖先且被 verification-report 引用（全文或不短于 7 位的缩写）”全部成立才记 `existing`（任一覆盖为 `coverage: partial` 则记 `partial`），任一不成立即不晋升并打印原因。同一能力可被多个 change 覆盖，证据逐个保留。映射是产品数据，放 `$COMPANY_BASE/30-products/<pid>/ontology/archive-capability-map.yaml`，`changes` 为空时不晋升任何能力。未写该键的产品不进入此分支。

**验证**：`uv run --extra dev pytest tests/test_archive_status.py -v`；隔离重跑启用产品，确认本体能力数、scope ID 条目为 0。

**等价证据路径（Owner 2026-12-12）**：lnkretail POS 现金首片三个归档 change 缺归档内 `verification-report.md`，但项目仓已提交并推送了与验证 SHA 绑定的回执 JSON，Docs 侧门禁因此把已交付能力挡在 present-unconfirmed；Owner 裁定接受等价证据、不回补归档目录。规则：仅当归档目录确实缺 `verification-report.md` 且映射条目在 `gate_evidence.equivalent_report` 显式声明（`path` + `sha256`）时才走该路径；回执须是代码仓 HEAD 已提交（`git show HEAD:<path>`）的字节、sha256 钉死一致、内容为 JSON 对象、其 `changes` 里该 change 记录引用了 `verification_sha` 且 `archive_path` / `archive_commit` 与映射一致——任一不成立即 fail closed 并打印精确原因。其余条件（tasks 全勾、40 位 SHA 是 HEAD 祖先）不放宽；归档内已有 `verification-report.md` 时仍走原路径并忽略该声明，两者不并用；晋升证据 note 带 `evidence=equivalent-report` 以示来源。

**注意**：写入映射时 `verification_sha` 必须填 40 位全值，且是归档 verification-report 实际引用的提交（报告可以只写缩写；lnkretail Wave 2、3 的报告写的是缩写，Wave 2 引用的也不是它的 feature 提交）。渲染文案“present-unconfirmed（目标能力，代码基线未建立）”是共用字符串，未改；`review.py` / `review_format.py` 中按“lnkretail 全部 present-unconfirmed”触发的分支在有晋升后不再触发，首次回写晋升时需一并处理。

**SHA 标记匹配与归档后任务豁免（Owner 2026-12-13）**：W2 有 10 个已归档并推送的 change 登记不了能力映射，卡在两条。①两个回执的 `verification_sha` 字段是夹着多个 SHA 的说明文字，整串相等对不上——规则改为：除整串相等外，接受 40 位全值作为独立标记出现在回执 SHA 字段值中（边界 `(?<![0-9a-zA-Z])…(?![0-9a-zA-Z])`；缩写、夹在更长十六进制串里的不算）。②八个 tasks.md 留有归档后才能完成的 Push / Receipt commit 任务，在归档目录里永远无法勾选——条目可在 `gate_evidence.unchecked_tasks_waiver`（`approved_by` 非空）声明豁免：未勾选行去掉章节编号后须以 Push / Receipt commit / 推送 / 回执提交 开头，且 git 核验加入 tasks.md 的归档提交已是 `refs/remotes/origin/main` 祖先；三项全过才视为满足，note 追加 `tasks-waived={n}`。任一不成立即 fail closed；未声明豁免的条目行为不变。

## 基线：技术骨架仓的业务基线被当成“已有实现”，本体能力整体掉出对账矩阵

**症状**（2026-11-23 lnkretail 实证）：产品代码仓只有技术骨架（有提交、有技术 OpenSpec scope），业务模块未实现。此时 specs 扫描的 `artifact_count` 不再是 0，空基线播种停摆，48 项本体目标能力整体掉出对账矩阵（播种开关打开的产品则被播种成 missing）。

**根因**：生成器此前只有两条播种路径——specs 扫描零产物 → present-unconfirmed 播种；基线已有内容 → 走 spec 驱动（开关打开时播种 missing）。技术 scope 让基线“非空”，但它们不是业务能力。

**处置**：在产品规则文件写 `specs.exclude`，把不属于业务能力的技术 scope 列进去（lnkretail：`client-app-shell` / `database-isolation` / `service-health`）。效果：

1. 被排除的 scope 不进业务基线，`scan_coverage.scanners.specs.limitations` 留下 technical-only 说明；
2. 全部 scope 都被排除 → 业务基线为空（`artifact_count=0` + empty-baseline 语义 + technical-only 标记），本体能力按 present-unconfirmed 播种，差距文案写“技术骨架”而不是“无提交/无测试”；
3. 归档证据路径同样跳过被排除的 scope，它们不会以 missing 回到对账结果；
4. 未配置 `specs.exclude` 的产品行为不变。

**适用边界**：本机制只在“没有任何业务 scope”时成立。业务 change 归档后业务基线不再为空，未实现的能力不会自动播种——届时改用 `archive_evidence_driven`（见「能力状态：业务 scope 归档后能力清单塌缩为 scope ID」）。

**验证**：`uv run --extra dev pytest tests/test_technical_only_baseline.py tests/test_empty_baseline_reconcile.py -v`。

## 规划型产品：代码基线不可用时的措辞，与产品级待确认项的来源

**症状**（2026-11-21 lnkretail 首版、2026-11-27 lnkmember 首版）：代码基线不可用（空仓或技术骨架），docs 输入又只有历史参考资料时，能力全部是 present-unconfirmed。按常规路径渲染会把“未确认”写成确定性的差距/需求结论；lnkretail 还出现过 review/pending-items.md 各优先级均无项、而高优先级清单的兜底文案却指向它的不一致。

**判定**：`render._is_planning_mode`——能力全部 present-unconfirmed（没有任何 existing / partial / missing），且 doc_map 里没有 `source_type` 为 `customer-requirements` 或 `owner-decisions` 的条目。`generation-manifest.md` 的 `baseline_status` 写 `baseline-unavailable`。 规划型判定只有这一个来源；`review_format.render_review_brief` 的 `planning` 标志由调用方（render / word_export）传入。

**处置**：规划型下差距分析、需求清单、客户摘要、交接包改用规划型措辞；建议 change 的状态为 `baseline-unavailable`，原因分两类——零提交骨架仓与 technical-only（后者措辞见上条）。`changes` 为空不等于无需实施。

**产品级待确认项只指不抄（2026-11-27 泛化）**：2026-11-21 曾把 lnkretail 的四条产品待确认项硬编码进 `review.py`，review 简报的规划型判定也只认 lnkretail。两个后果：lnkmember 首版生成的「高优先级需求 review 清单」原样带出了 LnkRetail 的条目（R-03/R-04/R-08/R-11、POS↔lnkcard 等），而这几项在 lnkretail 自己的台账里早已全部裁定——副本一落地就过时；lnkmember 的 review 简报也拿不到规划型说明。现行做法：

1. 规划型判定只有一个来源 `render._is_planning_mode`；review 简报的 `planning` 标志由调用方传入，不再按产品名自行判定。
2. 「高优先级需求 review 清单」的规划型兜底与产品无关：能力级待确认项指向 `review/pending-items.md`；产品级待确认项只指向产品自己的 `30-products/<pid>/reconciliation/` 台账（`_paths.reconciliation_pointer_for_project`，目录解析不到就不写）。
3. `review.build_report` 对任何产品（能力全为 present-unconfirmed 时）都只追加一条指向该台账的待确认项，不列举具体条目。

**不要**把产品待决策项写回 skill（代码常量，或 docs 侧再建一份结构化 YAML 逐条渲染）——那会再造一份会过时的台账副本。规划型下逐能力的“代码基线未建立”待确认项（lnkmember 首版为 55 条）目前保留原样，是否折叠另行决定。

**docs 输入为空时的措辞（2026-11-27）**：规划型模板曾默认“docs 输入均为历史参考资料”。lnkmember 首版的 docs-root 只有 `parsed/`，doc-map 的 features 为空，PRD 却写“当前输入为历史系统参考资料”（docs 侧重生成回执发现）。现在由 `render._docs_input_empty`（doc_map 没有 feature，且 docs-root 下没有 md）区分两种情况：输入为空时写“当前 docs 输入为空（无客户需求、无参考资料）”，2A 标题改为“需求与决策输入”；输入非空（lnkretail 一类）的文案逐字不变。拿不准（docs-root 未给出或无法读取）时按非空处理。

**验证**：`uv run --extra dev pytest tests/test_review_planning_pending.py tests/test_technical_only_baseline.py -v`。

## 文档扫描：历史客户资料混入需求来源（--exclude-dir / --exclude-source）

**症状**（2026-11 lnkretail 实证）：docs-root 下混有历史客户/竞品资料（`congou/SCM`、`myshop/BMS060616`，以及平铺的 `document-batch-*/<客户名>*.md`），需求清单 / 需求证据表把别家客户的需求当成本产品的需求来源。

**根因**：`_iter_markdown_files` 默认遍历 docs-root 下全部 md。产品别名目录段过滤只对多产品共享根生效；当 docs-root 本身是产品专属根（目录名为 `prd-<别名>` 或 `<别名>`）时跳过段过滤——该根下所有文件被默认视为属于本产品，历史资料一并进入 doc_map。

**处置**：generate 时显式传排除参数，均可重复：

- `--exclude-dir <目录前缀|裸目录名>`：单段 = 任意层命中同名目录段即排除其子树；多段 = 匹配相对 docs_root 的目录前缀。按 `Path.parts` 逐段精确比对，不做子串匹配。
- `--exclude-source <glob>`：按相对 docs_root 的 glob 排除平铺文件（目录排除命中不了的 docs-root 直下文件）。

两项默认不传则不排除任何内容。实际生效值写入 `generation-manifest.md` 的 `exclude_dir` / `exclude_source`，审阅生成区时先核对这两行。

**验证**：`uv run --extra dev pytest tests/test_doc_map_product_filter.py -v`。
