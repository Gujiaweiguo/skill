# 一次性实施交接包（implementation-package，全公司契约）

> 定位：docs → 目标代码仓的**可执行授权形态**。当一次批次交接需要「Owner 决策前置 + 范围内受限自主执行 + 完成后统一回写」时使用。
>
> 上游字段契约：[`cross-repo-handoff.md`](./cross-repo-handoff.md)（L2/L3 交接字段与收尾报告）。本文件是其中「授权边界」维度的展开：把会话级实施提示词固化为正式包（Markdown）+ 机器可读回执（JSON）。
>
> 适用：全部公司（经 `COMPANY_BASE` / resolver 解析，当前 lanlnk、lianyou）与全部产品。产品差异只出现在包体配置（路径、门禁、S6/台账键），不出现在协议结构。
>
> 溯源：LnkCRE《MI-CRE-一次性实施交接总包》R1-R5 实证 + LnkCRM W1 C2/C3/C4 首次正式执行（2026-10-09：三 change 实施→门禁→归档，回执含 docs 只读抽查与偏差登记）。

## 何时使用

- 批次含 2+ change 或跨 scope（L2），或交付后需要回写/正式对账（L3）；
- Owner 业务决策已在 docs 侧收敛，实施会话需要「一次授权、范围内自主」的执行权限；
- 单个 change 的常规交接仍走 `cross-repo-handoff.md` 字段即可，不必升级为本包。

## 包体大小分级（与 L0-L3 正交）

S/M/L 只控制交接信息的密度和执行材料的详细程度，不改变 L0-L3 的治理要求。涉及正式回写、canonical 晋升或可审计交付的任务，即使 change 数量少，也仍按 L3 要求提供完整证据。

| 级别 | 适用 | 包体与回执策略 |
|---|---|---|
| S | 单 change、单 scope、无独占边界、无正式回写 | 优先使用 `cross-repo-handoff.md`；若仍需本包，只渲染目标、范围、非目标、验收和回执字段，不复制背景正文 |
| M | 2-5 个 change、存在依赖排序或需要批次回执 | 使用标准实施包；共享一次批次 preflight，逐 change 复核可变状态 |
| L | 5 个以上 change、跨 scope、数据库/权限/路由/共享组件、正式对账或高风险并发环境 | 使用完整实施包、逐 change evidence、verification-report、三元组和 docs-side audit |

会话在生成包时先给出 `package_size: S | M | L` 及判定理由。包体大小不能降低已有 L0-L3、Owner 决策、权限、证据或回写门禁。

## 批次执行效率规则

1. **批次 preflight 只做一次**：同一批次共享 AGENTS.md、OpenSpec scope、目标 revision、active/archive 概况和验证入口等稳定事实；项目仓仍需在每个 change 前复核工作区、依赖、独占边界和可归因证据等可变事实。
2. **依赖波次用于调度**：先按依赖和独占边界编排 Wave；无依赖的切片可以继续准备或验证，被阻塞的切片不得拖停其他独立切片。
3. **apply 保持一次一个**：波次不是并发 apply 授权。涉及相同 tracked 文件、数据库、权限、路由或共享组件的 change 必须串行；每次 apply 前后都记录实际 revision。
4. **提示词只渲染执行面**：实施提示词携带目标、范围、非目标、Owner 决策、依赖波次、验证命令、权限和停止条件；完整 PRD、历史背景和全部 follow-up 只通过输入锚点引用，不复制进提示词。
5. **证据要求不因提速省略**：JSON 回执、verification-report、evidence 和最终 SHA 绑定仍按 L0-L3 与包体大小要求执行；人读摘要只补充 JSON 没有表达的事实，不重复复制回执内容。
6. **Preflight 事实断言必须全量实读（P5 教训，2026-10-18 实证）**：包内 preflight 表的每条事实断言（尤其**否定性断言**如「Makefile 无 X 目标」「仓内无 Y」）必须来自完整输出——禁止 grep/head/tail 截断后下结论（实证：`grep '^[a-z-]+:' Makefile | head -20` 截断漏看 L91-95 的 smoke 目标，误判写进包 P5，被实施方 preflight 纠正，偏差登记于回执）。否定性断言须以完整清单或反向枚举复核；实施方 preflight 对包事实的修正按偏差如实登记并回执，不静默改写。
7. **released 包 preflight 可变事实刷新（2026-10-21 实证）**：包生成到执行之间目标仓推进时，允许且建议对 released 包做**仅限 preflight 可变事实**的版本刷新（执行区间/active changes/工作区禁触清单/测试门禁提示），Owner 决策表与授权边界一字不动；刷新后版本行递增并重新同条输出摘要+路径+启动段。实证：asof 包 v1.0（10-18）→ v1.1（10-21，目标仓 2934e881→ed8a981a 期间 40+ 提交：active changes 4→2、他会话脏文件全部提交、测试基建合入），刷新消解三处过时断言，执行侧零回呼。
8. **docs 侧回执吸收 SOP（2026-10-21 实证）**：`proposed_updates` 必须**先核验再吸收**——逐条对照归档 verification-report/feature SHA/提交区间实证后才写 PRD；回执生命周期 reviewed→absorbed 需补齐：`docs_side_audit`（verified + 未独立复跑项 + discrepancies 如实保留）、PRD SHA 双锚定（输入版/回写版）、包状态推进 reconciled + 版本行。禁止把「门禁零新增失败」表述为「全绿」（known_failed/flaky 台账事实保留）。
9. **吸收收尾义务与时序（2026-10-21 pilot 实证，lnkcre tax-export + masterdata-fullwidth 双例）**：吸收会话完成 PRD/状态板/包体回写后，**必须同批把回执 `review_status` 推进到 `absorbed` 并补 absorption 处置记录**（dispositions 逐项 done-verified + 证据锚点 + not_independently_verified 如实保留）——双例均出现「包体已标 reconciled 而回执停留 reviewed」的滞后，吸收闭环以回执 absorbed 为准。附带惯例三条：①released 包发布时预创建的空桩回执（全 pending、`package_consumed=false`）= 执行中占位，属合法形态；②docs 侧吸收写入应**尽快提交**（或先在状态板/包体留 in-flight 标记），避免与并行 docs 会话在同一 reconciliation 目录碰撞（2026-10-21 lnkreport 实证：在途未提交吸收 + 第二会话险些重复写入）；③**接手判断（2026-10-21/22 lnkreport 双实证）**：接手 reviewed 停驻回执的 absorbed 收尾前，必须先核对其吸收证据（ledger / pending-decisions / 包体回填）是 **HEAD 已提交态还是工作区在途态**——在途态属活跃会话半成品（其 proposed_updates 常自述「absorbed this return file」），不得接管，避免同文件双写；只有证据已在提交历史中才可安全接手收尾。**生命周期推进责任（v2.1）**：执行侧只产出完整回执并报告已执行事实，不改 docs 包体；docs 侧核验回执后才把包体推进 `executed`；回执 `reviewed → absorbed` 以事实与 `proposed_updates` 逐项处置完成为准，**不因停驻天数自动吸收**——包体 `executed/reconciled` 与回执 `pending/reviewed/absorbed` 是两组独立状态，互不推断；接手停驻件前先排除他会话在途（按本规则惯例③执行，不在此复制）。
10. **产品特有的门禁副作用约定必须显式进包（2026-12-27 lnkcard h5-store-issue-create 事故 5 实证）**：出包前除读目标仓 `AGENTS.md`、`Makefile` 与验证 README 外，还须检索目标仓归档 change 的 design / verification-report 与既往回执，找出**反复出现但仍只写在批次文档里的门禁副作用约定**（输出重定向、禁触路径、隔离资源、受保护未跟踪证据），把仍有效者逐条写入包 §5「验证与隔离」，并要求 preflight 对包声明的受保护未跟踪证据做哈希快照、执行前后比对；包内不得只列标准命令。实证：lnkcard 全量门禁须以 `LNKCARD_W2_CAPACITY_OUT` 把容量计量输出重定向到批次证据目录——该约定只写在 10 份归档 design 里，`AGENTS.md`、验证 README 与 `Makefile` 均未提及；签发包 §5 直接列出 `make integration` / `make e2e`，执行后覆写两份未跟踪计量工件，且 preflight 未做快照，实际覆写的代次只能靠别批备份推断。目标仓侧的常驻化（写入其 `AGENTS.md` 或由 runner 默认输出到临时目录）属目标仓 change，须另行授权；在其落地前，lnkcard 出包一律在 §5 写明该重定向。包内一切环境变量型输出重定向与输出路径一律写**绝对路径**，并要求执行方以绝对路径导出：测试进程的工作目录通常是各自的包目录，相对路径会落到 `tests/<layer>/artifacts/` 之下（2026-12-28 lnkcard `lnkcard-store-candidate-display-name-20261227` INC-SCN-3 实证：重定向本身生效、受保护目录未被改写，但证据落点错位，需事后归位）。
11. **包内清单类注文必须由脚本实算（2026-12-27 lnkmember push-cleanup 实证）**：包体里凡是对数据的概括性计数（「N 个相同、M 个不同」「共 N 项」「恰 N 条」等）一律由生成脚本从数据实算，并在生成日志里打印核对结果；不得凭预期或被截断的命令输出手写（规则 6 的截断禁令在注文上的延伸）。签发前自检逐项覆盖注文中的每个计数。实证：推送清理包 §5 注文写「5 副本 + 7 边车」，实测 6 + 6——签发前的比对输出被截断，注文按预期写成；哈希表本身正确，由执行方 preflight 发现偏差。
12. **已入库取证清单必须在提交前自检（2026-12-29 lnkcard store-delivery-outbound 实证，复利工程 user-approved）**：执行方凡随提交入库清单类证据（`SHA256SUMS`、`*.sha256` 等），必须在全部证据文件定稿后、`git commit` 之前于清单所在目录执行 `sha256sum --strict -c <清单>`，全部 OK 才可提交；清单生成后如再修改或续写任何已列入文件、或新增证据文件，须重生成清单并重跑自检。归档 `verification-report.md` 引用的证据哈希一律取实算值（`sha256sum <文件>`），不得从清单抄录。实证：连续两批 `browser/SHA256SUMS` 陈旧——`lnkcard-store-display-name-closeout-20261228` 1 项与入库字节不符，`lnkcard-store-delivery-outbound-20261228` 3 项不符且 10 个文件未列入，后者归档报告照抄了一处陈旧值；两批回执 `artifact_hashes` 均正确，缺陷只在清单生成时点，均由 Docs 事后 `sha256sum -c` 发现。Docs 侧吸收回执时对已入库清单执行同一命令并按结果定性。

## 一步触发（默认入口）

出包请求**一步触发**，不要求先单独跑 PRD 生成或前置确认。最简触发语：**「出实施包」**——会话从上下文推断产品与批次（不明确时问一次），完整形态如下：

```text
"按 implementation-package 契约为 <批次> 出实施包。
需求基线够就直接生成 released 正式包，同一条回复里给我交接包摘要、包绝对路径和项目仓启动段；不够就把缺口连同 OQ 待裁决表和建议一起列出来，我一次确认。"
```

会话据此二选一返回（v1.7 默认规则）：

- **基线已就绪，且无真正阻塞的未决 Owner 决策或授权边界问题** → **直接生成 `package_status=released` 的正式交接包**，不再要求先单独出草案/单独 release；**同一条回复同时输出**「交接包摘要 + 交接包绝对路径 + 项目仓启动段」，不等待、不要求用户回复「同意」——同意不是必需步骤，用户可直接对摘要提出修改意见。注意（v2.0）：canonical ontology/PRD 尚未晋升、目标仓 change 尚未创建，**都不是** released 的阻塞项——前者走输入锚定如实记录 authority 状态，后者用 `execution_mode: plan-and-apply` + `change_policy: create-or-consume` + `allowed_change_ids` 显式授权目标仓创建；
- **存在范围内未决业务决策（未按 not_applicable_this_batch 豁免排除）、授权边界未定，或用户明确说「先出草案/先讨论」** → 生成 `draft` 包 + OQ 待裁决表（每项：现有约束、可选方案、**推荐方案及理由**、影响的行/验收门禁）——Owner 一次裁决后回填再 release；确需新需求域时才转入 PRD 生成流程。

Owner 对交接包摘要提出修改意见时：修改后重新生成/更新 released 包，并**再次同条输出摘要 + 路径 + 启动段**，不降级回 draft 流程（除非出现新的未决业务决策）。

两条红线不变：release 时点 `owner_decisions` 禁 `pending`；**推荐不是裁决**，不得默认采纳。

### 签发路径检查

在首次交付或刷新 `released` 包前执行本节。可以在临时 worktree 编写和核验。交接入口与 docs 输入锚点统一使用 docs 主工作区根目录下的绝对路径，项目仓输入锚点使用实际目标仓路径。以 `git worktree list --porcelain` 的首条 `worktree` 记录确定主工作区根目录，结合 resolver 确认公司和产品。交接包与配套回执约定落在 `<docs 主工作区>/<公司>/30-products/<产品>/reconciliation/`。已有回执空桩时，与包一起核对。只约定后续回执路径时，核对路径即可。

将 `docs_root`（主工作区绝对路径）、`company_id`、`product_id`、`batch`、`release_commit`（签发提交）、`package_rel` 和可选的 `reservation_rel` 代入以下检查。相对路径从 docs 主工作区根目录起算，`reservation_rel` 只在有预创建回执时填写。逐个核对正式路径上可读取的文件与签发提交字节。仅有 Git 对象而本地绝对路径缺文件或字节不同，仍视为交接入口未就绪。

```bash
set -euo pipefail
main_record=$(git -C "$docs_root" worktree list --porcelain | sed -n '1p')
test "$main_record" = "worktree $docs_root"
for component in "$company_id" "$product_id" "$batch"; do
  [[ "$component" =~ ^[[:alnum:]][[:alnum:]_.-]*$ ]]
done
reconciliation="$company_id/30-products/$product_id/reconciliation"
test "$package_rel" = "$reconciliation/implementation-package-$batch.md"
check_delivery_file() {
  local rel=$1 path="$docs_root/$1"
  test -f "$path"
  test "$(realpath -e -- "$path")" = "$path"
  git -C "$docs_root" show "$release_commit:$rel" | cmp - "$path"
}
check_delivery_file "$package_rel"
if [[ -n ${reservation_rel:-} ]]; then
  test "$reservation_rel" = "$reconciliation/implementation-return-$batch.json"
  check_delivery_file "$reservation_rel"
fi
```

按硬规则 4，把所有签发输入（含本批引用的裁定台账）写入同一张 Markdown 表。必需列名为 `输入绝对路径`、`提交`、`SHA-256`，可保留用途等附加列。每行填完整 Git 提交 ID，引用历史提交时保留该版本，不取现行磁盘字节替代。阶段性工作区输入可在草稿登记，达到 `released` 前需固化为 Git 提交。已签发历史包沿用当时格式。

上面的交付文件检查通过后，从 `openspec-practice` skill 根目录运行下列只读命令。`target_root` 取 resolver 确认的目标仓根目录。检查器读取签发提交中的表，验证每行的绝对路径、所属仓库及该提交的文件 SHA-256。有预留回执时，还校验其 `package_ref`、`package_sha256` 与本次签发包相符。检查器只能核对表内行，交付方仍需核对实际输入与表完整对应。

```bash
anchor_args=("$docs_root" "$target_root" "$release_commit" "$package_rel")
if [[ -n ${reservation_rel:-} ]]; then
  anchor_args+=("$reservation_rel")
fi
uv run --no-sync scripts/check_release_anchors.py "${anchor_args[@]}"
```

发现入口缺失、路径偏离、签发文件字节不同或输入锚点不匹配时，列出具体路径和失败原因，暂停交付及输出执行命令。发布和同步按 docs 仓既有授权办理。本检查适用于新交付和刷新，历史实际消费记录按下文勘误模式处理。controlled-verification 与 authorized-dev-db-verification 包另有 executor 版本兼容的**签发与发布门禁**（分别见「受控核验包」小节第 5 条、「授权开发库核验包」小节第 6 条），仅对该两类包型适用。

### 默认交付物（released 时）

通过[签发路径检查](#签发路径检查)后，released 实施包交付**同一条回复同时输出**：

1. **交接包路径**：包本体（`implementation-package-<batch>.md`）+ 配套回执约定（`implementation-return-<batch>.json`，executed 后由项目侧回填）的绝对路径；
2. **项目仓启动段**：目标项目仓会话启动用的入口内容，按目标仓是否接入标准 skill 二选一——
   - **已接入 `implementation-package-execution`**：一行「执行实施包 <包绝对路径>」；
   - **未接入**：渲染可直接复制的会话级完整实施提示词（按「提示词只渲染执行面」规则裁剪）。

启动段只随包交付在会话中输出，**不归档**（与硬规则 6「会话级实施提示词不归档」一致）；包本体 + `implementation-return` 回执仍是唯一权威记录。不得因目标仓已接入 skill 就省略启动段——「只给包路径、不给启动段」不是合格交付。

## 硬规则

1. **交接单位是切片，不是 PRD**：一个批次一个包。PRD confirmed ≠ 实施授权；PRD draft 中被单独授权的切片同样可用本包。「产品方向已裁决 / canonical ontology·PRD authority 状态 / 实施授权已授予 / change 已创建 / 已实施 / 已归档 / archive 已进提交历史 / 已 push」是相互独立的事实，不得互相冒充。**三重解耦（v2.0）**：①canonical ontology/PRD authority（docs 侧晋升状态）②change 是否已在目标仓创建 ③执行授权（本包批次授权）三者互不推断——**基线/PRD unresolved（如增量 PRD 仍 draft、ontology 变更集未晋升）不自动阻塞 released**；只有存在**真正阻塞的未决 Owner 决策**或**授权边界本身未定**时才降 draft。
2. **决策前置**：包内 `owner_decisions` 不允许 `pending` 阻塞项——存在未决产品问题不得放行该切片（可拆出留后续，并在后续追踪登记）。未决项**唯一的豁免形态**：显式标记为「本批不适用（not_applicable_this_batch）」并在批次范围/非目标中**明确排除**，才不构成阻塞；任何仍落在批次范围内的未决项照旧阻止 release。
3. **权限分层**：范围内技术动作一次授权；归档、S6/台账升级、push、docs canonical 回写、真实外部联调是**独立权限位**，默认不授予。**commit / archive / push 三个权限位永远独立判定**，不得从 `package_status=released`、`execution_mode`（含 autonomous / plan-and-apply）或「自主执行」推断获得——权限表没写就是 denied。
4. **输入锚定**：草稿输入若来自未提交工作区，逐文件记 SHA-256 + 采集时间 + 「工作区版本」属性；禁止只用 docs HEAD 冒充实际消费版本。**锚点哈希必须取最终提交字节**：完成包体与被锚文件的全部编辑（含空白/EOF 规范化）并提交后，再计算或回填锚点；禁止锚定从未提交的瞬态工作区状态（2026-10-26 lnkcre 实证：包锚 `de56d349` 为签发后 EOF 规范化产生的瞬态哈希，不在任何 git 历史版本中，目标仓 preflight 匹配失败，只能内容级兜底并登记 discrepancy）。**锚点刷新必须全输入集重验**（2026-11-01 lnkcre W2 实证 INC-1）：刷新/回填锚点时（如被锚输入前进后的 vN.x 刷新）必须对**全部被锚输入文件**逐一对照最新提交字节，禁止只回填自己编辑过的文件——同一提交可能同时触碰多个被锚文件（实证：P12-NAV-01 裁决登记提交同时改 PRD 与 V7 差异清单两份被锚输入，v1.1 只回填 PRD 漏后者，目标仓 preflight 漂移、owner 打断裁定才放行）；owner 裁决登记属级联更新——PRD 裁决表 + 引用该裁决的全部文档 + released 包锚点刷新判定须一批处理。**包体 version 递增 = §2 全锚点重算**（2026-11-06 lnkreport residual 包第三例实证 INC-residual-01：v0.3 刷新触碰了被锚 PRD/对账内容却沿用 v0.1 §2 哈希，目标仓 preflight 抓出漂移，按「确认工作区版本」分支以同提交 diff 复核零语义漂移后放行——任何 version 递增，无论该次编辑是否自认与锚点无关，都必须重算全部 §2 锚点）。**哈希回填来源纪律**：锚点/版本哈希必须从命令输出复制或命令内嵌 `$(…)` 生成，禁止凭记忆书写或拼接（同批两次自误实证：包内文件名笔误、回执桩 HEAD 哈希凭记忆拼接错误，均靠当场自查侥幸拦截）；签发提交前对全部输入锚点终检一次（`git show HEAD:<path> | sha256sum` 对照包内记录）。**输入锚表一律写绝对路径，签发后按读者视角复核**：锚点表的路径形态须与表头声明一致，签发提交后另以独立只读脚本按项目侧的匹配方式从已提交字节复核。生成脚本的内部断言只覆盖作者设想的风险面（2026-12-02 lnkreport 实证：两份包锚表 16 行写成相对路径，哈希全部正确，签发脚本自检通过；独立复核按绝对路径匹配落空才发现，两包尚未消费，以 v1.1 修正后交付）。
5. **证据绑定**：evidence 绑定包含最终实现的真实 commit SHA；证据 SHA 之后的修复提交须重新生成受影响证据，不得跨 SHA 拼接。
6. **单一权威**：会话级实施提示词不归档；以正式包 + `implementation-return` 回执为唯一权威记录，落在 `<company_base>/30-products/<product>/reconciliation/`（命名 `implementation-package-<batch>.md` / `implementation-return-<batch>.json`）。
7. **公司解析**：生成包前经 resolver 确定 company_base（cwd 推断 → 用户点名 → 询问），绝不静默默认公司。
8. **决策链 supersede 核对（2026-11-08 lnkreport 四区批次实证）**：包体与实施侧引用任何 Owner 决策 ID 或能力边界（「X 受旧决策限制」「Y 闭环未建」类判定）前，必须核对该决策**未被更新决策 supersede**——沿 PRD 裁决表 / pending-decisions / 回写记录按时间序追最新；同理，「能力是否存在」以目标仓 spec/归档/组件挂载点**实测**为准，禁止把前一批 PRD 差异矩阵的 missing/unsupported 快照当作当前能力事实。实证：PD-01（2026-11-04）已 supersede A04 并交付背景图/受控超链接能力，次日四区批次 wave3 仍引用 supersede 前的 A04 边界与「安全闭环未建」措辞，把已有能力渲染为 `unsupported-with-reason`——该误判越过 strict validate、批次门禁与验收三层未被拦截，直到残差批次 Wave 0 判定矩阵（接线 vs 新建）才纠正为接线缺口。波次内凡「引用既有裁决判定能力状态」的 change，其判定/差异矩阵必须附决策链核对记录（引用决策 ID + 是否链上最新）。

## 版本三分与勘误模式（v2.1）

签发版本（released 时点的包字节）、实际消费版本（目标仓执行时实际锚定的包版本）与当前文档版本（此刻包文件的最新版本）是**三个独立事实**，分开记录、互不推断：

1. **三分记录**：包记录与回执必须能区分三者；目标执行了 v1.0 而包文件已前进到 v1.1 时，如实记录「实际消费 v1.0」，保留 v1.0 输入锚点，版本切换作为独立事实待 Owner 处置（lnkcard IC1 模式）。
2. **未消费包 refresh 记版本切换**：对尚未消费的包做 preflight 可变事实刷新时，版本行记录旧版本 → 新版本切换与新版本的适用条件（沿用规则 7：Owner 决策表与授权边界一字不动）。
3. **已消费包不得替换消费事实**：包已被消费后，禁止用新字节覆盖或倒写实际消费事实；后续修正一律走**独立勘误/补充记录**，且必须保留实际消费锚点——原签发输入与哈希、实际消费版本、原始错误记录（lnkcard RA1 勘误模式）。
4. **时间戳证据纪律**：git 时间戳、日志时序、提交先后只证明其自身事件，不能据此补造 preflight 开始时点或事前授权结论——该类结论只能来自显式记录或 Owner 裁决。
5. **字节匹配 ≠ 当前适用**：历史锚点在提交历史中字节复现，不自动表示该输入仍适用于继续执行（包可能已在更新版本重新签发）；继续执行须按执行侧基线漂移判定树的「工作区是否前进」分支复核（见 execution-protocol §1 第 7 项）。
6. **不自动追认偏差**：已发生的范围或顺序偏差不因时间推移或后续配合而自动视为已追认的合规执行；偏差如实登记，追认与否归 Owner 处置。
7. **裁定行的版本号与刷新补记（v2.2）**：台账裁定行若写死版本号（如「签发 v1.0」），未消费包按批次执行效率规则 7 刷新版本后须同批在台账补记切换，更稳妥的做法是裁定行不写版本号。否则项目侧消费守卫会把「裁定行版本 ≠ 实际消费版本」记为待确认项，事后只能以 Owner 追认条目闭合（2026-12-02 lnkreport 实证）。刷新若属 Docs 侧先行修正、未经 Owner 事前确认，须登记为偏差，适用第 6 条不自动追认。

## 执行模式与 change 策略（v2.0）


包体两个字段声明执行形态，二者独立于权限位，**不隐含授予任何 commit/archive/push 权限**：

| 字段 | 取值 | 语义 |
|---|---|---|
| `execution_mode` | `autonomous-batch`（默认，兼容既有 apply-existing 单纯模式） | change 已在目标仓创建完毕，项目侧直接按波次 apply |
| | `plan-and-apply` | 允许项目侧在**明确授权的 change ID 清单内**先创建/补齐 OpenSpec proposal/design/tasks/spec，strict validate 通过后再 apply |
| | `read-only-verification` | 零写面核验授权：允许读取目标仓一切文件并输出核验结论（findings 回执），不创建/不修改任何 change 与代码。用于「docs 侧主张需代码级实证后再定实施」的前置波次（2026-11-01 lnkcre W1 首用：PRD impl_status 代码级核验 + 缺陷实锤 + 下一批切片清单产出） |
| | `controlled-verification` | 受控核验授权：在**隔离、可弃置测试资源**上执行真实运行时验收（可含经显式授权的数据库写/迁移、临时导出产物），**不 apply 任何 change、不改产品代码与测试**。必须配 `change_policy: none` + `allowed_change_ids: []` + 显式 `executor_protocol_version`，并携带封闭的隔离效果清单（见「受控核验包」小节） |
| | `authorized-dev-db-verification` | 授权开发库核验（v2.4，窄范围一次性注册）：仅在 postgres-shared 共享实例上**已登记的 dev 共享应用库**，按**显式当前 Owner 授权**应用**既有 migration**并核验其效果。必须配 `change_policy: none` + `allowed_change_ids: []` + `executor_protocol_version: authorized-dev-db-verification/1` + 精确资源/身份/命令/效果清单；不 apply 任何 change、不改产品代码与测试（见「授权开发库核验包」小节） |
| `change_policy` | `consume-existing`（默认） | 只消费目标仓已存在的 change；发现缺失即回呼，不自行创建 |
| | `create-or-consume` | 存在则消费、缺失则在授权清单内创建/补齐 |
| | `none` | 不消费、不创建任何 change；仅对 `read-only-verification`、`controlled-verification` 与 `authorized-dev-db-verification` 模式合法 |

约束：

1. **`allowed_change_ids` 是硬约束（fail closed）**：`plan-and-apply` / `create-or-consume` 必须附带**封闭的 `allowed_change_ids` 清单**——项目侧只可对该清单内的 change ID 做 OpenSpec 工件创建/补齐；清单缺失、或要创建的 change ID 不在清单内 → 一律拒绝并回呼，不得自行扩权。新建 change 的 scope 必须落在包内波次声明的 scope 集合内。
2. **创建/规划 ≠ 实施**：plan-and-apply 下每个 change 走「创建/补齐工件 → strict validate → apply」三段，strict validate 失败不得 apply；三段结果逐 change 记入回执（见附录 `phase_record`）。
3. **兼容默认**：包体未写这两个字段时，按 `autonomous-batch` + `consume-existing` 解释，行为与 v1.x apply-existing 单纯模式完全一致——既有包零迁移即可继续执行（migration note：新出包建议显式写两字段；旧包不需要改）。
4. **项目侧 fail closed 清单**（命中即停该 change 并按异常回呼格式上报，不得静默变通）：越权（change ID / scope 超出授权清单或波次）、语义待决（实施中发现包内 Owner 决策不足以裁决当前切片的产品语义）、环境边界问题（依赖/权限/共享环境无法隔离）。
5. **核验→实施链式模式**：`read-only-verification` 包的回执（findings + 证据锚点）可作为下一只实施包的**锚定输入**被直接消费——核验回执即证据锚点权威来源（2026-11-01 lnkcre W1→W2 实证：W2 包 §1 锚定 W1 回执，四切片验收口径全部绑定 findings 编号）；链式前后包各自持独立授权边界，前包不隐含后包任何权限。**核验回执不得借发射获得 docs 写面授权**：findings 回执只能经包内既定回执渠道交付，发射行为本身不构成对 docs 仓或任何权威层的写入授权（docs 写入永不可授予，见「权限优先级」）。
6. **mode × policy 语义矩阵（v2.1，唯一权威）**：评估顺序 = 先解析 `execution_mode`（含只读分支短路），再解析 `change_policy`——不存在先于只读分支评估的「创建模式通用条件」；未知/未定义/`null`/畸形的 mode 或 policy 一律拒绝（fail closed），不落到任何默认。

   | execution_mode \ change_policy | 缺省 | `consume-existing` | `create-or-consume` | `none` | 未知/null/畸形 |
   |---|---|---|---|---|---|
   | 缺省 | 兼容默认 autonomous-batch + consume-existing | 正常 | 合法（需封闭 `allowed_change_ids`） | 拒绝（无执行对象） | 拒绝 |
   | `autonomous-batch` | 按 consume-existing 解释 | 正常 | 合法（需封闭 `allowed_change_ids`） | 拒绝（无执行对象） | 拒绝 |
   | `plan-and-apply` | 按 consume-existing 解释（封闭 `allowed_change_ids` 仍必须存在） | 正常（清单仍必须） | 合法（需封闭 `allowed_change_ids`） | 拒绝（无执行对象） | 拒绝 |
   | `read-only-verification` | 按 `none` + `[]` 解释，不授予任何写面 | 仅作**无写权限的旧别名**接受，不据此 apply | **拒绝**（无实现模式默认可覆盖） | 合法；须配 `allowed_change_ids: []`（封闭空集，字段存在不构成拒绝；非空集拒绝） | 拒绝 |
   | `controlled-verification` | **拒绝**（模式必须显式声明，无缺省解释） | **拒绝** | **拒绝** | 合法；须配 `allowed_change_ids: []`（封闭空集；非空集拒绝）+ 显式 `executor_protocol_version` + 封闭隔离效果清单 | 拒绝 |
   | `authorized-dev-db-verification` | **拒绝**（模式必须显式声明，无缺省解释） | **拒绝** | **拒绝** | 合法；须配 `allowed_change_ids: []`（封闭空集；非空集拒绝）+ 显式 `executor_protocol_version: authorized-dev-db-verification/1` + 精确目标库/命令/效果清单（见「授权开发库核验包」小节） | 拒绝 |
   | 未知/null/畸形 | 拒绝 | 拒绝 | 拒绝 | 拒绝 | 拒绝 |

   执行侧 preflight 判定步骤见 `implementation-package-execution/references/execution-protocol.md`（引用本矩阵，不复制）。
7. **findings 型回执的协议条件与 schema 形状校验分离（v2.1）**：`read-only-verification` 包的回执允许 `changes=[]`，最小显式字段 = `execution_mode: "read-only-verification"`、空集原因（`changes_empty_reason`）、核验范围与限度（scope/limitations）、findings（字符串 + 证据锚点：命令/路径/revision）、`schema_version: "1.0"`、初始 `review_status: "pending"`；schema 只做形状校验（`changes=[]` 形状合法），`autonomous-batch` / `plan-and-apply` 回执的空 `changes` 同样过形状——执行模式空 `changes` 属**缺执行证据**，由人工协议验收判缺陷；本仓未实现协议解析器，不得表述为 schema 机械拒绝。回执交付只落包内授权的本地回执路径；该路径在 docs 仓时仅在会话内交付内容、绝不写入——发射/交付不隐含任何 docs 写面授权。

## 一次性真实窗口核验包（v2.2）

`read-only-verification` 包若授权的是对真实共享资源的一次性窗口（一次连接、一次探针、一次日志读取），失败同样消耗授权，重新取证须另行签发。合同须把能离线确定的事实全部写死，并按易变性区分锚点（2026-12-02 lnkreport 共享 PostgreSQL 取证弧线实证：三次真实窗口分别耗于未经离线验证的交互路径、执行器写死的协议版本前缀和过期的启动时间锚，均未取得数据库级证据）。

1. **离线先行**：执行器先在操作系统隔离内经离线回归，真实包的输入锚绑定已封存的执行器字节；只做过编译级检查的执行器不得进真实窗口。
2. **可离线确定的事实写进合同**：协议版本、命令形态和参数来自显式请求或已通过的真实路径，逐字写入包体，不留执行器自定（实证：执行器写死 API 版本前缀，首个真实请求即被守护进程拒绝，HTTP 400）。
3. **锚点按易变性分类**：重启不变的结构性值（容器 ID、日志驱动、服务版本、实例标识、库与身份、只读状态）作硬门；会随重启变化的值（容器启动时间、服务进程启动时间）改为首检观测并记录，尾检须与首检一致，另加窗口内合理性检查（实证：容器启动时间锚过期使窗口在首检中止）。
4. **停止时也留证**：`blocked` 时除阶段、退出码和脱敏类别外，逐字记录已取得的白名单观测值。包内已列为白名单的身份字段可以记录，丢弃它会使下一次签发无从取锚。

第 3、4 条对应的修订包已签发，截至 v2.2 尚待真实窗口实测；实测后在本节补证据。

## 受控核验包（controlled-verification，v2.3）

`controlled-verification` 是与实施模式、只读核验并列的**独立非 apply 执行模式**：真实端到端验收需要向隔离、可弃置的测试数据库与临时导出产物做受限写入，但仍要求零产品代码变更、零 OpenSpec apply。既不允许把 `read-only-verification` 重新解释成「可写」（违背其明确的 DB 写拒绝），也不允许用空 changes 的 `autonomous-batch` 顶替（属协议缺陷且进入 apply 生命周期）——需要真实运行时验收就显式用本模式，**fail closed，无宽容回退**。

1. **模式判定先于一切副作用**：包必须显式写 `execution_mode: controlled-verification` + `change_policy: none` + `allowed_change_ids: []`（封闭空集）+ 显式 `executor_protocol_version`。policy 非 `none`、清单非空、mode 字段缺失/null/畸形，或执行器不支持/缺失声明的协议版本 → 一律在**任何带副作用的命令执行前**拒绝；旧执行器与旧契约不得把该值落回任何默认分支。本模式不进入任何实现/apply 生命周期，也不改变既有三模式及其缺省行为。
2. **封闭隔离效果清单（isolated-effects manifest）**：执行前包必须把整个写面写成封闭、机器可查的清单，逐项绑定到包锚点——**资源**（精确标识 + 可弃置/隔离证明；业务库、既有用户/权限行集、未隔离共享资源、无法证明可弃置的资源一律拒绝，连接前即停）、**命令与身份**（精确命令形态与执行身份，禁通配符/无界目标）、**许可效果集**（对象/操作/数量/时间/进程等定量上限，每个效果可归因到清单内资源与身份）、**保护资源**（显式排除面）、**前后观测**（before/after 取证计划，只记录效果、绝不事后追认授权）、**清理与回读**（按资源排序的清理动作 + 独立清理后回读验证，清理不得抹除证据、不得触碰包外资源）、**停止条件**。缺项、无界、不可核验或运行中出现未申报效果 → 停止受影响活动、保全证据、如实报 blocked/failed，不得静默扩清单。
3. **最小权限逐项独立授予**：本模式不授予任何一般写权限。每类操作（资源准备/迁移/身份与数据设置/运行时写入/只读采样/清理/进程启停）**缺省即拒绝**，须在 released 包中逐项显式授予；权限缺位、目标通配、或无法与保护资源分离 → 在副作用前拒绝。**不可化约的保护项永远拒绝，不可被本模式授予**：产品代码与测试写入、OpenSpec 创建/修改/apply、业务库写入、既有用户/权限行变更、提权绕过、commit/archive/spec sync/push、docs 写入。授权的专用测试资源不构成对全局角色、类生产共享态或清单外设置的授权。既有产品的操作清单不得作为全局权限模板复用。
4. **一次性消费窗口与核验回执**：消费时点 = **首个已申报副作用或运行时启动，孰先**；仅 preflight 阶段被阻断的包 `package_consumed=false`（未消费），此后可修正重签。窗口已开后无论成败或中断，包保持 consumed、不得重跑，回执如实记录部分效果与清理状态。回执使用模式专属的核验形态（与共享回执校验对齐）：`changes=[]`；台账必填 = `result`（`blocked` / `passed` / `failed` / `partial`，与共享 schema 词表逐字一致）、`consumption_point`（`preflight-blocked` / `first-side-effect` / `runtime-start`；preflight-blocked 时 `package_consumed=false` 且 `effects` 为空，另必填 `blocking_stage` 标注阻断阶段与退出/结果证据）、`resources`（每条以 `resource_id` 记录，含 isolated 与 disposable 判定）、`commands`（实际命令与退出码）、`effects`（逐条记 `resource_id` / `operation` / `target`）、`observations`（前后观测）、`cleanup`（清理/回读结果）、`findings`、`evidence_hashes`、`limits`、`protected_surfaces`（保护资源前后对照）；`deviations` 可选——**不得声称** `phase_record`、feature commit、archive、spec sync、push 或实施完成；findings 不向后续包授予任何权限（沿用约束 5：链式前后包授权边界独立）。
5. **签发与发布门禁（executor 版本兼容）**：签发 controlled-verification 包前，出包会话必须**只读核对**目标仓实际使用的执行器已声明支持包内 `executor_protocol_version` 及受控核验分支——读取目标仓接入的 `implementation-package-execution/references/execution-protocol.md` / `SKILL.md` 所载支持集合，并把**证据路径 + 哈希**记入包内输入锚定；无法确认或确认不支持 → **不得 release（保持 draft）**，不得以「执行时会拒绝」代替签发前核对；released 包做 preflight 可变事实刷新时，`executor_protocol_version` **不得静默变更**（变更须重新走发布门禁核对）。该包型在新执行器版本部署并核验前不签发（迁移计划要求）。

### 受控核验包示例

正向清单骨架（占位风格，通用骨架；**不得**把任何具体产品的真实库名、角色名、端口或操作清单填进共享示例——既有产品操作清单不得作为全局权限模板）：

```yaml
isolated_effects:
  resources:
    - resource_id: <disposable-test-db>
      identity: <精确实例/库名标识>
      disposable_proof: <可弃置证明方式：专用测试库/模板克隆，非业务、非共享受保护数据>
      isolation_proof: <隔离证明方式：仅本包可达，无他会话/业务流量>
  identities:
    - principal: <batch-role>          # 专用测试身份，非既有用户/权限行
      command_scope: <精确命令形态与参数前缀，禁通配>
  effects:
    - resource_id: <disposable-test-db>
      operation: <显式枚举的操作>
      target: <精确对象，禁通配/无界目标>
      limits: {rows: <n>, duration: <t>, processes: <n>}   # 定量上限
  protected_surfaces: [<显式排除面：产品代码/测试、OpenSpec、业务库、docs、commit/archive/push>]
  observations:
    before: [<执行前取证计划>]
    after: [<执行后取证计划>]        # 只记录效果，不追认授权
  cleanup:
    - resource_id: <disposable-test-db>
      action: <清理动作>
      readback: <独立清理后回读验证>
  stop_conditions: [<未申报效果/超限/越身份即停并保全证据>]
executor_protocol_version: "<显式版本>"
```

fail-closed 反例（四类，均阻断在副作用前）：

1. target 为通配/无界目标（如 `*.example.com`、`所有表`、无 rows/duration 上限）→ **在任何带副作用的命令执行前拒绝**；
2. 资源是业务库、既有用户/权限行集或无法证明可弃置/隔离的共享资源 → **连接前即停**；
3. 所需操作未在清单显式授予（权限缺位即拒绝，不因「验证需要」推断扩权）→ **在任何带副作用的命令执行前拒绝**；
4. `executor_protocol_version` 缺失，或执行器不支持该版本 → **在任何带副作用的命令执行前拒绝**（含签发侧门禁未过即不 release）。

## 授权开发库核验包（authorized-dev-db-verification，v2.4）

`authorized-dev-db-verification` 是与受控核验并列的**独立非 apply 执行模式**，协议版本固定为 `authorized-dev-db-verification/1`。它针对一个窄范围场景注册：**在 postgres-shared 共享实例上，对已登记的 dev 共享应用库（dev shared app DB）应用既有 migration 并核验其效果**。与 `controlled-verification/1` 的关系：**并存、互不覆盖、互不放宽**——本模式不要求目标库 disposable/隔离证明（dev 共享应用库本就不是可弃置资源），代价是把授权面收得更窄：只接受显式 `change_policy: none` + `allowed_change_ids: []` + `executor_protocol_version` + 逐字登记的库与 migration，任何偏差一律 fail closed。

1. **模式判定先于一切副作用**：包必须显式写 `execution_mode: authorized-dev-db-verification` + `change_policy: none` + `allowed_change_ids: []`（封闭空集）+ 显式 `executor_protocol_version: authorized-dev-db-verification/1`。policy 非 `none`、清单非空、mode 缺失/null/畸形、协议版本不是该值，或执行器不支持该版本 → **在任何带副作用的命令执行前拒绝**；旧执行器与旧契约不得把该值落回任何默认分支。本模式不进入任何实现/apply 生命周期，也不改变既有四模式及其缺省行为。
2. **目标库窄授权**：唯一允许的写面 = postgres-shared 共享实例上**包内逐字登记的 dev 共享应用库**（精确实例/库名标识），且只能因**显式当前 Owner 授权**操作——授权必须来自本包签发时点的 Owner 决策表，不得引用历史授权或从环境推断。目标库不要求 disposable/隔离证明，但**生产库（prod）、其他任何库、未在包内登记的库一律连接前即拒**。本模式不构成对共享库写入的一般授权：任何其他共享库操作须另行签发包并单独裁决。
3. **精确资源/身份/命令/效果清单**：执行前包必须把写面写成封闭、机器可查的清单，逐项绑定到包锚点——**资源**（精确共享实例 + 库名 + 连接身份/端口）、**命令**（精确的 migration 应用命令形态与参数，逐字写入包体，含目标 migration 版本号，禁通配/无界）、**身份**（执行迁移的数据库身份）、**许可效果集**（仅「应用指定既有 migration 的 UP 方向」这一效果，效果可归因到清单内资源与身份）、**前后观测**（migration 前后的 schema 版本/迁移台账取证计划，只记录效果、绝不事后追认授权）、**停止条件**。缺项、无界或运行中出现未申报效果 → 停止受影响活动、保全证据、如实报 blocked/failed，不得静默扩清单。
4. **硬禁止清单（fail closed，副作用前拒绝）**：DDL（清单外任何结构变更）、migration DOWN/回滚、清库/TRUNCATE/重置、删除或重置现有测试数据（保留既有测试数据是本模式前提；migration 自身的数据效果除外，逐项登记）、清单外任何额外 SQL、产品代码与测试写入、OpenSpec 创建/修改/apply、commit/archive/spec sync/push、docs 写入、prod 与其他库。清单未显式授予的操作缺省即拒绝，不因「验证需要」推断扩权。
5. **一次性消费与核验回执（消费时点自 v2.6 统一）**：消费时点 = **首个申报的 DB 命令开始，包括只读 preflight 连接**（本模式不沿用受控核验包第 4 条的「首个已申报副作用或运行时启动」口径）；仅**连接前**（静态 envelope 检查）被阻断的包 `package_consumed=false`。回执使用该模式专属核验形态（与 controlled-verification 核验回执对齐）：`changes=[]`；台账在受控核验回执字段基础上另必填 `target_db`（实际连接的实例/库标识）、`applied_migrations`（实际应用的 migration 版本与命令退出码）、migration 前后 schema 版本观测；**不得声称** `phase_record`、feature commit、archive、spec sync、push 或实施完成。回执按消费点与停止阶段分别登记，分支如下：
    - **未消费（连接前阻断）**：`consumption_point: preflight-blocked` + `package_consumed=false` + `result: blocked` + `blocking_stage`，`applied_migrations` 与 `effects` 为空。
    - **已消费、迁移未启动（v2.6）**：首个申报的 DB 命令（含只读 preflight 连接）已开始，迁移命令从未启动而停止——`consumption_point: first-db-command` + `package_consumed=true` + `stop_stage`（停止阶段，封闭为 `db-identity-check` / `migration-version-precondition` / `before-snapshot`）+ `result` 仅 `blocked` / `failed`，且 `applied_migrations=[]`、`effects=[]`、无 `after` 取证；在 `commands` 保留客户端原始 `exit_code`。客户端退出 0 但版本、身份、结果解析或其他核验断言失败时，在同一命令登记 `verification_result: failed` 和非空 `failure_reason`。客户端非零退出仍可作为失败记录。失败单元须带 `unit`，并登记同一 `unit` 的 `evidence_hashes`（算法与非空哈希值）。`before` 取证不要求完整：失败发生在取得完整 before 快照之前时，如实保留实际取得的证据。已启动的迁移、迁移效果、`after` 取证或 `passed` 结果**不得**放入该分支。
    - **已消费、迁移已启动**：新回执 `consumption_point: first-db-command` 且不登记 `stop_stage`，按原口径登记实际应用的 migration、效果与 before/after 取证；旧词表 `first-side-effect` / `runtime-start` 仅为既有回执保留，判定不变。
6. **签发与发布门禁**：沿用受控核验包第 5 条 executor 版本兼容门禁——签发前必须只读核对目标仓执行器已声明支持 `authorized-dev-db-verification/1` 及该分支，证据路径 + 哈希记入输入锚定；无法确认或确认不支持 → 不得 release（保持 draft）；preflight 可变事实刷新时协议版本不得静默变更。
7. **不泛化声明**：本模式是**窄范围一次性注册**，只覆盖「dev 共享应用库上应用既有 migration 的核验」这一场景，**不是可复用的共享库写入模板**——后续任何共享库写需求（含同库不同操作、不同库同操作）都须重新签发包并经 Owner 单独裁决；`controlled-verification/1` 的可弃置/隔离要求未被本模式放宽，两者判据各自独立。
8. **只读 SQL 逐语句 fail-closed（v2.5）**：身份核验、版本读取、before/after 快照、效果断言与 sequence 关联/取值查询等每个只读核验单元，任一 SQL statement 错误、输出解析失败或断言失败 → 该单元 failed/blocked，核验命令整体以非零状态结束，**立即停止后续核验单元与全部写动作**（含唯一迁移）；包已进入消费点后不得重跑，无自动回滚或补偿。执行必须同时满足：
   - **客户端错误闭锁**：`psql` 形态启用 `ON_ERROR_STOP` 等效设置——任一 statement 出错，客户端立即以非零退出，不继续执行后续 statement；不得依赖「报错后继续」的默认行为。
   - **管道失败传播**：输出经 shell pipeline（如 `tee`、重定向）捕获时启用 `pipefail` 等效设置并保留原始客户端退出码；`tee`、重定向或管道末端命令的成功不得覆盖 SQL 客户端的非零退出。
   - **不推断成功**：不得仅凭末条语句状态、空输出、无报错或外层 shell 的成功状态判定单元成功。
   - **证据绑定与保全**：命令、stdout、stderr、exit code 按核验单元一一绑定；每个单元写独立证据文件并记录路径与哈希；失败输出保存为独立不可覆盖文件，不得由修正后重跑覆盖——工具无法保留时须在回执 incidents 如实说明缺失。
   - **边界**：可在连接前做离线语法检查，但它不替代目标身份核验、只读前置条件与运行时客户端错误闭锁；本条不扩大查询范围，不新增 DB 权限、连接目标或写 SQL 授权。
   - **包体声明**：包体的前后观测计划按只读核验单元逐项登记 SQL、客户端错误闭锁与 pipeline 失败传播设置、证据文件布局；声明缺失或与闭锁属性相悖 → 静态 envelope 检查拒绝（零连接）。
9. **sequence 下限检查条件式（v2.5）**：任何 sequence 下限要求以关联关系为前置条件（包体写明下限时须同时写明该前置）：先以只读查询判定目标列是否关联 sequence，再按三态处置：
   - **存在关联**：按包内明确条件核验下限并保留查询结果；取值低于下限 → failed 并立即停止。
   - **不存在关联**：在证据中记录 `not-applicable` 与查询值/依据；不运行 `setval`、建序列、DDL 或任何修复 SQL。
   - **关联未知**（查询失败、权限不足、关系无法判定或输出解析异常）：按 failed/blocked 停止；不得按不存在处理，不得推断通过。

   `not-applicable` 仅在关联查询成功且明确无关联时成立；三态结果及其依据（查询输出、客户端退出码、证据路径与哈希）记入回执。

## 权限优先级与项目侧执行入口（v1.4）


目标项目仓的默认规则（如 AGENTS.md「不提交 Git，除非用户明确要求」类条款）与本包的批次授权在项目侧执行会话中并存，按以下**权威优先级（高→低）**裁决：

1. **用户在当前会话的新指令**——最高权威，可覆盖以下一切；
2. **released 实施包的批次授权**——仅限包内 scope 与权限表列明的动作；
3. **目标仓默认规则**——含 AGENTS.md「默认不提交 Git」类条款；
4. **无授权默认**——只读。

由此推论：

- released 包权限表**明确授予**的 commit / archive / push，在该批次范围内覆盖目标仓「默认不提交」规则——项目侧会话不得再以仓默认规则为由逐步索要步骤级提示或确认；
- **push 仅当权限表显式授予**，不得由「自主执行」推断获得；默认不授予（`push_policy: explicit`）；
- **docs 写入、产品语义 / S6 判据 / Owner 决策变更永远不因批次授权获得**——它们不在批次授权的可授予集合内，任何包都授不了。

**一次性消费守卫**：项目侧执行前必须校验 `package_status = released`，并检查同 `package_id` 的 `implementation-return`。released 包预创建的 pending 空桩是合法 reservation，不构成已消费，不得因此阻断首次执行；该空桩必须同时保持 `package_consumed=false` 且不含 feature commit、verification SHA 或 archive commit/path 等执行完成证据。**空桩 ≠ 未实施证明（v2.1，lnkcard RA1 实证）**：docs 空桩 `package_consumed=false` 仅是签发侧占位事实，不能单独证明目标仓未实施该批次；守卫不得只看回执文件——执行前必须按目标侧证据渠道（同 package_id 既有回执、目标仓 active changes、feature commits）交叉核对目标执行事实，发现目标侧已实施迹象时停止并回呼 Owner 裁决，不得在空桩单独背书下重跑。**空桩的未执行字段禁止用 `null`**——共享 schema 对 string 型字段（`open_spec_change_id` / `verification_sha` / `archive_commit`）不接受 null，`gates` 需对象（`{"status":"not-run"}`）、`phase_record` 需至少一相（`{"created":{"summary":"not-started"}}`）；哨兵约定 `not-started` / `not-run` / `not-archived`（2026-11-03 lnkcard GIFT1 空桩四轮 schema 报错实证）。若回执已标记 `package_consumed=true`、已进入 `reviewed`/`absorbed` 等终态，或已包含执行完成证据，则拒绝重跑并要求重新出包授权。首次执行完成后必须回填同一回执并设置 `package_consumed=true`，此后同一包不得重复执行。

**标准项目侧入口**：项目仓会话收到 released 包后，一行触发「**执行实施包 <绝对路径>**」，由 `implementation-package-execution` skill（项目仓侧标准执行入口）驱动全流程（四要素校验 → preflight → 权限宣告 → 波次执行 → return 回执）。历史上的「启动用长提示词」模式**降级为可选回退**：仅在目标仓未接入标准 skill 时使用；推荐迁移路径 = 目标仓接入 `implementation-package-execution` 软链后，一律改用一行触发。**出包会话的默认义务**：released 交付时必须同时输出交接包路径与项目仓启动段（已接入 skill 用一行触发，未接入用完整回退提示词），不得只交付包本体。

## 会话级推送授权提示词（v2.10，不归档）

适用：目标仓有已提交未推送的内容，或需要先提交回执再推送，而本次动作只有 commit 与 push（无代码、spec、数据库变更）时，不出正式实施包，由 Docs 会话在会话内渲染本提示词，交目标仓发布会话执行。启动段不归档（与硬规则 6 一致）；权威记录是目标仓提交本身加仓外证据根的 `RESULT.json`。实证：`lnkretail-receipt-commit-and-push-20261227`（项目会话 8 步执行、零停止条件；Docs 只读验收 20 项通过）。

必备字段：

1. **批次标识与证据根**：`<产品>-<动作>-<日期>`；证据根写明仓外持久目录 `/opt/code/logs/<批次标识>/`。
2. **Owner 决策与授权（权限位）**：提交授权（限定文件清单）；推送授权（仅 `origin` 的 `refs/heads/main`，以执行时 HEAD 完整 SHA 为上界、显式 SHA 作 refspec）；不授予清单（force、rebase、amend、改写历史、tag、archive、spec sync、代码/数据库/进程、在仓内新增清单外文件，含 post-push note 与 `push_evidence` 回填）；生效条件（Owner 转发即生效，目标仓仍按其权限位逐项 ask）。
3. **基线锚点（只读采集，执行前逐项复核）**：HEAD、upstream SHA、behind/ahead、已跟踪文件状态、hooks、未推送提交的全 SHA 清单（自旧到新）、待提交文件的全路径与 SHA-256、Docs 侧镜像提交（仅供交叉核对）。
4. **执行步骤与闸门**：建证据根 → `git fetch` 后断言 HEAD、upstream、ahead 与未推送提交集合逐行相同 → `sha256sum --strict -c` 核对待提交字节 → 逐文件 `git add`、暂存集恰为清单、普通 `git commit`、断言提交只含清单文件且 blob 字节等于清单 → 推送前再次 `fetch`，behind 为 0，待推集合恰为「基线提交 + 本次新提交」 → `git push origin <H>:refs/heads/main` → 推送后 `ls-remote` 等于 `H`、`git rev-list --count @{u}..HEAD` 为 0、逐提交 `git merge-base --is-ancestor` → 写 `RESULT.json`、`README.md`、`SHA256SUMS`。
5. **停止条件**：提交集合与快照不符、任一文件哈希不符、已跟踪文件有改动、自查发现敏感值、fetch 或 push 的认证与网络失败、non-fast-forward、hooks 失败。一律不修改、不绕过、不重试（不得改用 force），保留现场并回报 Owner 裁定推送范围。
6. **回执要求**：`RESULT.json`（`head_before`/`head_after`、`origin_main_before`/`origin_main_after`、`pushed_commits`、回执提交与文件清单、各闸门退出码、`status: PUSHED|STOPPED`、`stop_reason`；未执行的字段不得用 `null`，填 `not-run` 或 `not-reached`）加一段回复摘要；证据不得含秘密。

与上文 `push_evidence` 行一致：按实际仓态核验，不按授权快照盲推；执行会话单独提交回执，使「实际 ahead = 授权清单 + 本次新提交数」属预期形态。

## 包体骨架（复制后填写）

```markdown
# <产品> <批次标识> 一次性实施交接包

| 项 | 值 |
|---|---|
| package_id | <product>-<batch>-<yyyymmdd> |
| package_size | S / M / L |
| 产品 / 类型 / 状态 | <product_id> / 跨仓一次性实施交接包 / draft → released → executed → reconciled |
| 配套回执 | ./implementation-return-<batch>.json |
| 目标仓 | <resolver 给出的 code_root 绝对路径> |
| 执行区间 | <origin 指针> → <本地 HEAD>；push 状态与授权按回执和权限表填写 |
| execution_mode / execution_owner | autonomous-batch（默认）或 plan-and-apply / target-repository |
| change_policy / allowed_change_ids | consume-existing（默认）或 create-or-consume + 封闭 change ID 清单（plan-and-apply/create-or-consume 必填）|
| controlled-verification 专用行（该模式必填） | change_policy: none + allowed_change_ids: []（封闭空集）+ executor_protocol_version: <执行器支持的显式协议版本> + 隔离效果清单（见「受控核验包」小节，含资源/命令/身份/效果/上限/保护面/前后观测/清理/停止条件）|
| commit_policy / archive_policy | autonomous（包授权范围内）/ autonomous（过门禁后，若权限表授予）|
| push_policy | explicit（默认不授予）|
| checkpoint_policy | track-close-or-N-s6-rows / per-batch（回执频率）|

## 1. 输入锚定
<公共产品上下文（公司、产品、三层 authority、解析状态）与输入采集时间>

| 输入绝对路径 | 提交 | SHA-256 | 用途 |
|---|---|---|---|
| `<仓库根目录>/<输入文件>` | `<完整提交 ID>` | `<完整 SHA-256>` | <实际消费范围> |

## 2. Owner 决策（执行前确认，非建议）
| 决策 ID | 裁定 | 影响 |
<只写已确认项；沿用既有裁决的注明出处不重新提问；未决项不得出现在放行切片——唯一豁免：显式标 not_applicable_this_batch 且已从范围/非目标排除>

## 3. 批次授权（一次性授予）
- 补齐 OpenSpec artifacts 并 strict validation；
- 按依赖顺序 apply（一次一个 change）；
- <plan-and-apply / create-or-consume 时额外一行：在 allowed_change_ids 清单内创建/补齐 OpenSpec proposal/design/tasks/spec 并 strict validate，validate 不过不得 apply；清单外 change 一律回呼>
- 范围内代码与测试；先写可失败测试再实现；
- 本批直接导致失败的配套测试维护（保持断言强度，禁删/跳/弱化）；
- 精确 pathspec 普通 commit（禁 add -A / 裸 commit -a / amend / 历史重写）；
- 干净可归因工作区上生成 SHA 绑定 evidence 与 verification-report；
- 过门禁后，如权限表明确授予，才可归档并同步 delta specs（保留未受影响 requirement/scenario）。

## 4. 明确不授予
<标准五项 + 产品特有禁止：S6/台账升级、push、docs 写入、范围外业务、他会话文件与共享环境（含杀他会话进程/删共享库）>

## 5. 异常回呼条件（仅此回呼，其余自主推进）
1. 需更改已确认产品语义 / S6 行映射 / 验收目标；
2. 出现未覆盖的 Owner 业务规则；
3. 突破批准边界或触碰禁止路径；
4. 依赖、外部环境或权限不满足；
5. 共享环境无法隔离、提交或证据不能可靠归因，或验证不能证明原定目标；
6. 门禁失败无法在授权内安全修复，或 spec 同步会损失既有内容。
<回呼格式：事实 + 受影响 change + 最小决策请求 + 可独立继续切片；不得因无关切片阻塞停掉已授权且依赖独立的工作>

## 6. 执行结果摘要（executed 后填写）
<一句话 + 指向 return JSON；draft/released 阶段保留为空>

## 7. 执行披露
<实施会话主动报告的越界/事故与补救；docs 标注哪些未独立复核>

**生成物全量再生的披露纪律**（2026-10-29 lnkcre Change C 实证）：包授权更新生成物路径（如 swagger/docs.go）时，全量再生会把**既有欠账**一并带入——Change C 一次补入 21 个既有路由 operation 并全局改 `$ref` 命名。处置三原则：①不阻断（路由/handler 已存在、零代码语义变化、模块钉定版本生成零错误即放行）；②必须作为回执 `docs_side_audit.discrepancies` 显式披露，不得描述成仅本 change 的 diff，也不得隐瞒规模；③不构成后续包扩大范围的先例（下一个包仍按自己的授权边界重新判定）。docs 吸收时核对生成物 diff 的路径/操作级增量（对比新旧 JSON path-method 集合），不采信「只是重新生成」的笼统说法。

## 8. 后续追踪
<S6 正式验收、deferred 补证、部署风险、docs 回写归属——均不由本包自动完成>

## 9. 版本
<package schema/version、修订日期、修订说明>
```

## 生命周期

```text
包：draft（仅范围内未决业务决策（未豁免排除）、授权边界未定或明确草案请求时）→ released（默认直接到达：基线充分且无真正阻塞项时一步生成，摘要+路径+启动段同条输出，不设 Owner 同意中间状态）→ executed（目标仓发射完整回执；**docs 侧核验回执后由 docs 写入包体**，执行侧不改包体）→ reconciled（docs 回写完成）
回执：review_status pending → reviewed → absorbed（proposed_updates 逐项处置）
```

## 附录：implementation-return JSON 字段

| 字段 | 说明 |
|---|---|
| `schema_version` / `return_id` / `product_id` | `1.0`；`<product>-<batch>-<yyyymmdd>` |
| `origin_flow` | `implementation-package-execution`（区别于 `code-evidence-reverse`） |
| `package_ref` | 指向本包 MD 的绝对路径 |
| `trace_ids` | wave/change/REQ/F/GAP 追溯键 |
| `source_revision` / `head_revision` / `commits_ahead_of_origin_main` / `pushed` | 目标仓执行区间事实 |
| `owner_decisions_executed` | 实际执行的决策记录 |
| `changes[]` | 每 change：`s6_rows`（含状态注记）、`feature_commits`、`verification_sha`、`archive_commit`、`archive_path`、`gates`、`notes` |
| `changes[].phase_record` | v2.0 新增，plan-and-apply/create-or-consume 时必填、apply-existing 可省略：逐 change 记录 `created`（工件创建/补齐，含新建 change ID 与工件清单）、`planned`（proposal/design/tasks 定稿）、`validated`（strict validate 结果与命令）、`implemented`（apply 与 feature commits）四阶段事实；某阶段未发生则如实标 skipped + 原因，不得留空冒充已发生 |
| `push_evidence` | 发布证据对象：推送区间、逐 commit、ancestry 结论、diffstat 与域检查、工作区状态、受保护工件哈希。由目标仓**发布会话**在 push 核验后回填（ls-remote 真远端查询 + merge-base --is-ancestor 逐 commit），W5 起多轮固化；`pushed=false` 的原始事实保留在回执历史，闭合由本对象承载。**推送授权提示词必须按实际仓态核验而非按授权快照盲推**：执行会话按惯例在业务终态后单独提交回执 JSON，实际 ahead 比授权 commit 清单 +1 属预期形态（INV-1 `7f17b3a` + GIFT1 `20559c9` 双实证）；快照与实际不符时停止回报，由 Owner 裁决推送范围（如仅推恰 N 业务 commits），回执件随下一次授权推送 |
| `delta_spec_merge` | 各 capability 合并计数与既有保留情况 |
| `s6_ledger_untouched` / `docs_anchoring` / `protected_workspace_preserved` | 三项硬边界核验 |

**形状红线（高频违规，发射前严格校验）**——两处目标会话反复写成纯字符串导致 schema 违规（2026-10-26 lnkcre 两会话三批次实证，其中一次自称"schema 自检通过"实际未过；2026-11-06 lnkreport 弧线再添三例同型：schema_version `"1.1"` ×2 + `phase_record` 阶段纯字符串 ×1，三例回执均自称「schema 自检 OK」而严格校验全失败，**全部由 docs 吸收侧复跑严格校验抓出，无一被执行侧自检拦截**）：

- `phase_record.<阶段>` 必须是**对象**（自由键值 + `summary`），不得写纯字符串；
- `protected_workspace_preserved` 必须是 boolean / 对象 / 数组 / null，不得写纯字符串——需叙述时用对象包裹键值；
- 回执发射前的自检必须用共享 `implementation-return.schema.json` 做**严格** jsonschema 校验，不得以宽松自检脚本替代。
- **docs 吸收侧前置复跑（三例实证后固化为吸收 SOP 步骤）**：docs 会话吸收任何 implementation-return 前，必须先对回执原文复跑 Draft202012 严格校验（入口见 prd-writeback.md 报告模块 `strict_validation_report`）；源件未过时**不改写源件**——以 compat 规范化视图独立处理，吸收记录引用三段结果（原文错误数 / 规范化动作与 warnings / 规范化后剩余错误）；确需持久修正走独立勘误/补充记录并保留原件锚点（版本三分与勘误模式第 3 条）；不得补造 review_owner / verification_refs / change 标识等事实，也不得把规范化后通过表述为源件严格通过，不得因执行侧「自检 OK」声明跳过。
- **路径字段必须可直接解析（2026-12-27 lnkmember push-cleanup 回执实证）**：回执里所有路径类字段（`evidence_hashes[].path`、`external_originals.hashes_after[].path` 等）须为存在的绝对路径或相对证据根的路径；由 `sha256sum` 清单行派生路径时按**首个双空格**切分、取其后的相对路径再拼接目录，禁止对整行做固定偏移切片（实证：生成脚本对清单行 `l[6:]` 后拼接目录名，47/47 路径畸形而 `value` 全对；Draft202012 严格校验 0 errors 未拦截，由 docs 吸收侧逐条存在性核对抓出）。严格校验不查路径可解析性：执行侧发射前自检与 docs 吸收前复核都须对每个 `path` 做存在性与哈希核对。计数、字节数等数值字段登记为 JSON 数值，不写成字符串。

最小合规示例：

```json
"phase_record": {
  "created":     {"summary": "工件四件套创建", "change_id": "…"},
  "implemented": {"summary": "…", "feature_commit": "…"}
},
"protected_workspace_preserved": {
  "design_docs_unchanged": "sha256 前后一致",
  "workspace_clean": true
}
```
| `incidents[]` | 越界/事故披露 + 补救 |
| `follow_ups[]` | 后续追踪清单 |
| `docs_side_audit` | docs 只读抽查：verified / discrepancies / not_independently_verified |
| `review_status` / `proposed_updates[]` | 按共享 schema 的状态词表记录；destination owner 审核后逐项处置，全部吸收后才能标记包 `reconciled` |
| `package_consumed` | 布尔；released 阶段预创建的 pending 空桩固定为 `false`，仅作 reservation；首次执行完成并发射完整回执时设为 `true`，之后重复执行需重新出包授权 |

> 收尾报告如同时适用 `cross-repo-handoff.md` 的标准模板，以本回执 JSON 为机器可读层、标准收尾报告为人读层，两者字段不得矛盾。

## 版本

| 版本 | 日期 | 说明 |
|---|---|---|
| v1.0 | 2026-10-09 | 首版：从 LnkCRE 总包先例（R1-R5）+ LnkCRM W1 C2/C3/C4 首次正式执行提炼；由 lanlnk 产品域模板晋升为全公司契约 |
| v1.1 | 2026-10-09 | 新增「一步触发」默认入口：出包请求自动二分（包草案 / 缺口+OQ 待裁决表+建议），不要求先跑 PRD 生成 |
| v1.2 | 2026-10-10 | 修正包体骨架状态：交接包不预填“已执行记录”，执行事实由 implementation-return 回执记录 |
| v1.3 | 2026-10-10 | 增加与 L0-L3 正交的 S/M/L 包体分级、批次 preflight 复用、依赖波次调度和执行提示词信息裁剪规则 |
| v1.4 | 2026-10-14 | 新增权限优先级与项目侧标准执行入口（implementation-package-execution skill）、执行策略字段、一次性消费守卫；启动提示词降级为未接入 skill 时的回退形态 |
| v1.5 | 2026-10-16 | 新增「默认交付物」：released 交付默认同时输出交接包路径 + 项目仓启动段（已接入 skill 用一行，未接入用完整回退提示词）；启动段仍只在会话中输出、不归档 |
| v1.6 | 2026-10-16 | 「出实施包」默认直接生成 released 正式包（基线充分、Owner 决策已明确、无阻塞未决项时），先输出交接包摘要供 Owner 审阅，Owner「同意」后输出项目仓启动段——「同意」是执行确认而非第二次 release；draft 仅用于缺口/未决业务决策或用户明确要求草案 |
| v1.7 | 2026-10-16 | 取消「同意」中间步骤：released 包的摘要、绝对路径与项目仓启动段**同一条回复输出**，同意不是必需步骤；Owner 有异议时直接提修改意见，更新 released 包后再次同条输出；生命周期改为基线充分时 draft→released→executed，不设 Owner 同意中间状态 |
| v1.8 | 2026-10-21 | 新增批次执行效率规则 7/8（asof 批实证）：released 包 preflight 可变事实刷新模式（决策/授权边界不动、版本行递增）；docs 侧回执吸收 SOP（先核验再吸收、SHA 双锚定、discrepancies 保留、「零新增失败≠全绿」表述纪律） |
| v1.9 | 2026-10-21 | 新增规则 9（吸收收尾义务与时序，rule-8 SOP pilot 双例实证）：吸收以回执 absorbed 为准、空桩回执=执行中占位、docs 吸收尽快提交防并行碰撞。pilot 同步发现：回执 JSON 形状跨产品三套并存（changes[] 键名/feature_commits 单复数/proposed_updates 自由文本 vs 结构体）、review_status 存在野值、共享 schema `implementation-return.schema.json` enum（incomplete/pending/accepted/rejected）与本契约生命周期词表（pending→reviewed→absorbed）不一致——schema 归属 product-prd-generator 治理域，待 owner 对齐 |
| v1.9.1 | 2026-10-22 | 规则 9 补惯例③接手判断：接手 reviewed 停驻回执收尾前先核对吸收证据是 HEAD 提交态还是工作区在途态，在途态属活跃会话半成品不得接管（2026-10-21/22 lnkreport 双实证：VTI 证据已提交可安全接手，chart-read/family-remediation ledger 在途属他会话） |
| v2.0 | 2026-10-26 | 授权模型解耦与 plan-and-apply：①三重解耦——canonical ontology/PRD authority、change 是否已创建、执行授权互不推断，基线/PRD unresolved 不自动阻塞 released，仅真正阻塞的 Owner 决策或授权边界问题才 draft；②硬规则 2 豁免形态：未决项显式标 not_applicable_this_batch 并从范围排除后才不阻塞；③新增「执行模式与 change 策略」：`execution_mode: plan-and-apply` / `change_policy: create-or-consume` + 封闭 `allowed_change_ids`（fail closed），允许目标仓先创建/补齐 OpenSpec 工件、strict validate 再 apply；④commit/archive/push 独立权限位，不得从 released/autonomous/plan-and-apply 推断；⑤项目侧 fail closed 清单（越权/语义待决/环境边界回呼）；⑥回执 `changes[].phase_record` 记录 created/planned/validated/implemented；⑦兼容默认：未写两字段按 autonomous-batch + consume-existing 解释，v1.x apply-existing 既有包零迁移（LnkCRM released 包实际使用驱动，未照搬产品语义） |
| v2.0.1 | 2026-10-26 | 两条实证红线 + 一个字段：①硬规则 4 补「锚点哈希取最终提交字节」（lnkcre de56d349 瞬态哈希实证）；②附录补回执形状红线与最小示例（phase_record 对象 / protected_workspace_preserved 非字符串 / 严格 jsonschema 自检）；③附录补 `push_evidence` 字段行。v2.0 plan-and-apply 首跑实证：lnkcre GAP-PC-04 P2 封闭清单零越权、phase_record 三段齐全 |
| v2.0.2 | 2026-11-04 | 空桩与推送授权两条实证补注：①一次性消费守卫补空桩哨兵约定——未执行字段禁 `null`（schema 对 string 字段不接受），用 `not-started`/`not-run`/`not-archived`，`gates` 需对象、`phase_record` 至少一相（2026-11-03 lnkcard GIFT1 空桩四轮 schema 报错实证）；②`push_evidence` 字段行补推送授权核验口径——按实际仓态核验而非按授权快照盲推，执行会话业务终态后单独提交回执 JSON 使 ahead+1 属预期形态（INV-1 `7f17b3a` + GIFT1 `20559c9` 双实证），快照不符停止回报待 Owner 裁决推送范围 |
| v2.0.3 | 2026-11-04 | 硬规则 4 两补 + read-only-verification 模式（海鼎合同域弧线复盘）：①锚点刷新必须全输入集重验——同一提交可触碰多个被锚文件，只回填自己编辑过的文件会致 preflight 漂移（W2 INC-1 实证：v1.1 漏 V7 清单）+ 裁决登记=级联更新；②哈希回填来源纪律（命令输出复制/签发前终检，禁凭记忆拼接——两次自误实证）；③执行模式表新增 `read-only-verification`（零写面核验授权，W1 首用）+ 约束 5「核验→实施链式模式」（核验回执作下一包锚定输入，W1→W2 实证） |
| v2.0.4 | 2026-11-06 | lnkreport 编辑器属性对齐弧线复盘两补（复利工程 user-approved）：①形状红线补第三例族（schema_version "1.1"×2 + phase_record 纯字符串×1，均自称自检 OK）+ 新增「docs 吸收侧前置复跑」吸收 SOP 步骤——三例全由吸收侧复跑抓出；②硬规则 4 补「包体 version 递增 = §2 全锚点重算」（INC-residual-01 第三例：v0.3 触碰被锚输入沿用旧哈希被 preflight 抓出） |
| v2.1 | 2026-11-13 | align-governance-handoff-contracts 落地（OQ-2 裁决口径：只读模式有副作用命令默认拒绝，仅包内显式列举且事前明确授权时在批准边界内可执行；DB 写入/迁移永远 denied；DB 只读查询须范围 + 连接授权，与 DB 写入分属不同权限面；前后状态核对只是证据，不替代授权）：①执行侧 read-only-verification 分支闭合——mode × policy 语义矩阵收为契约唯一权威（含 `none` 枚举、只读缺省 none/[] 解释与分支短路、未知/null/畸形 mode·policy 拒绝，无创建模式通用条件先于只读分支评估）、findings 型回执最小显式字段与 changes=[] 的协议条件/schema 形状校验分离（无协议解析器，不宣称机械拒绝）、约束 5 补「核验回执不得借发射获得 docs 写面授权」；②新增「版本三分与勘误模式」小节（签发/实际消费/当前版本三分、未消费 refresh 记版本切换与适用条件、已消费勘误保留消费锚点、时间戳只证明自身事件、字节匹配≠当前适用、不自动追认偏差）；③消费守卫补「空桩 ≠ 未实施证明」，执行前按目标侧证据渠道（既有回执/active changes/feature commits）交叉核对；④规则 9 补生命周期推进责任（执行侧只产完整回执不改 docs 包体，docs 核验后 executed，逐项处置后 absorbed/reconciled，不因停驻天数自动吸收）。执行侧细则展开见 implementation-package-execution/references/execution-protocol.md |
| v2.2 | 2026-12-03 | 一次性真实窗口核验包（lnkreport 共享 PostgreSQL 取证弧线复盘，复利工程 user-approved）：新增同名小节四条（离线先行、可离线事实写进合同、锚点按易变性分类、停止时留证）；硬规则 4 补输入锚表绝对路径与签发后读者视角复核；版本三分补第 7 条（裁定行版本号与刷新补记） |
| v2.3 | 2026-12-12 | add-controlled-isolated-verification-mode 落地：①执行模式表新增 `controlled-verification`（独立非 apply 受控核验模式，须 `change_policy: none` + `allowed_change_ids: []` + 显式 `executor_protocol_version`）；②mode × policy 矩阵增补该行（除 `none` 列合法外全部拒绝，无缺省解释，未知组合照旧 fail closed），`change_policy: none` 合法模式扩为 read-only-verification 与 controlled-verification，既有三模式及缺省行为零改动；③新增「受控核验包」小节四条：封闭隔离效果清单（精确资源/命令/身份/效果集/定量上限/保护资源/前后观测/清理回读/停止条件，业务库与共享资源连接前即拒、未申报效果停手保全证据）、最小权限逐项独立授予（保护项永拒不可授予：代码/测试、OpenSpec、业务库、既有权限行、提权、commit/archive/sync/push、docs 写入）、一次性消费窗口（首个已申报副作用或运行时启动孰先；仅 preflight 阻断保持未消费）、模式专属核验回执（findings + 效果台账，不得声称实施/归档/推送）；④包体骨架补 controlled-verification 专用行；⑤新增「受控核验包示例」小节（正向占位骨架 + 四类 fail-closed 反例）与第 5 条「签发与发布门禁」（executor 版本兼容只读核对、不过门禁不 release、刷新不得静默变更协议版本），签发路径检查末尾加指向句；执行侧细则见 implementation-package-execution/references/execution-protocol.md（引用本矩阵，不复制） |
| v2.4 | 2026-12-25 | add-authorized-dev-db-verification-mode 落地（Owner 已裁决：允许先补协议，后续在 postgres-shared 共享应用库 lnkcre_dev 应用既有 migration 000352；生产排除；现有测试数据保留，不清库、不重置）：①执行模式表新增 `authorized-dev-db-verification`（独立非 apply 授权开发库核验模式，协议版本 `authorized-dev-db-verification/1`，不放宽 controlled-verification/1）；②mode × policy 矩阵增补该行（只接受显式 `change_policy: none` + `allowed_change_ids: []` + `executor_protocol_version`，其余列全拒绝），`change_policy: none` 合法模式扩为三种；③新增「授权开发库核验包」小节七条：目标库不要求 disposable 但只能因显式当前 Owner 授权操作已登记的 dev shared app DB（prod/其他库/未登记库连接前即拒）、精确资源/身份/命令/效果清单与前后观测、硬禁止清单（DDL/DOWN/清库/重置/额外 SQL/代码测试/OpenSpec/commit/archive/spec sync/push/docs fail closed）、一次性消费窗口与专属核验回执（target_db + applied_migrations + schema 版本观测）、沿用 executor 版本兼容签发门禁、窄范围注册不泛化成共享库写入通用模板；④签发路径检查末尾指向句同步扩为两类包型；既有四模式及缺省行为零改动；执行侧细则见 implementation-package-execution/references/execution-protocol.md |
| v2.5 | 2026-12-25 | skill-authorized-dev-db-sql-fail-closed 落地（Owner OQ-1 / OQ-2 批准；证据：LnkCRE B2 共享 dev 收尾审核记录 DEV-1、INC-1 / INC-2）：「授权开发库核验包」小节增补第 8、9 两条——第 8 条只读 SQL 逐语句 fail-closed（客户端 `ON_ERROR_STOP` 等效闭锁、pipeline `pipefail` 等效传播且 `tee` 成功不得覆盖客户端退出码、命令 / stdout / stderr / exit code 按单元绑定、失败证据独立不可覆盖、任一失败即停且消费后不重跑不回滚、离线语法检查不替代运行时闭锁、不扩大查询范围 / DB 权限 / 连接目标 / 写 SQL 授权）；第 9 条 sequence 下限检查条件式（存在关联则核验下限、不存在记 `not-applicable` 且不运行 `setval` / DDL / 修复 SQL、关联未知按 failed/blocked 停止且不归并为不存在）。仅作用于 authorized-dev-db-verification，其余模式及缺省行为零改动；执行侧细则、判定表与参考命令形态见 implementation-package-execution/references/execution-protocol.md；离线替身验收见 openspec-practice `tests/test_execution_protocol_contract.py`，真实 PostgreSQL 行为未实测 |
| v2.6 | 2026-12-25 | support-authorized-dev-db-pre-migration-stop-return 落地（Owner 本轮授权；依据 skill-authorized-dev-db-sql-fail-closed 回执 callback 与 F-6）：①「授权开发库核验包」第 5 条消费时点统一为**首个申报的 DB 命令开始，包括只读 preflight 连接**（不再沿用受控核验包的「首个副作用」口径；连接前静态阻断仍为未消费），回执 `consumption_point` 词表增 `first-db-command`，`first-side-effect` / `runtime-start` 仅为既有回执保留且判定不变；②新增「已消费、迁移未启动」回执分支：`stop_stage`（`db-identity-check` / `migration-version-precondition` / `before-snapshot`）与消费点分别登记，仅在 `package_consumed=true`、`result` 为 `blocked` / `failed`、失败单元及其证据哈希齐全、`applied_migrations=[]`、`effects=[]`、无 `after` 取证时成立，`before` 取证允许不完整；已启动的迁移、迁移效果、`after` 取证或 `passed` 结果不得放入该分支，迁移启动后的既有检查与旧回执判定不变。仅作用于 authorized-dev-db-verification；执行侧细则见 implementation-package-execution/references/execution-protocol.md，离线验收见 product-prd-generator `tests/test_authorized_dev_db_verification_return_contracts.py` |
| v2.7 | 2026-12-27 | 批次执行效率规则新增第 10 条（产品特有门禁副作用约定显式进包 + 受保护未跟踪证据哈希快照）：依据 lnkcard `lnkcard-h5-store-issue-create-20261227` 实施回执 HIC-INC-5 与 Docs 回执核验的根因分析（容量计量重定向约定未进包，两份未跟踪计量工件被覆写）；只新增出包要求，不改变既有执行模式、语义矩阵与权限语义 |
| v2.8 | 2026-12-27 | 形状红线新增「路径字段必须可直接解析」（复利工程 user-approved；依据 lnkmember `lnkmember-revoked-approval-denied-audit-push-cleanup-20261227` 回执及 Docs 审核记录）：生成脚本对 sha256sum 清单行固定偏移切片致 47/47 路径畸形、`value` 全对、严格校验未拦截；补按首个双空格切分的派生规则、执行侧与 docs 吸收侧逐条存在性核对、数值字段登记为 JSON 数值 |
| v2.9 | 2026-12-27 | 批次执行效率规则新增第 11 条（包内清单类注文必须由脚本实算；复利工程 user-approved）：依据 lnkmember `lnkmember-revoked-approval-denied-audit-push-cleanup-20261227` 包 §5 注文「5 副本 + 7 边车」与实测 6 + 6 的偏差——签发前比对输出被截断、注文按预期写成；哈希表正确，由执行方 preflight 发现 |
| v2.10 | 2026-12-27 | 新增「会话级推送授权提示词（不归档）」小节（复利工程 user-approved；依据 `lnkretail-receipt-commit-and-push-20261227`：项目会话按提示词 8 步执行、零停止条件，Docs 只读验收 20 项通过）：只含 commit 与 push 的会话级交接不出正式包；提示词须含批次标识与仓外证据根、权限位与不授予清单、只读基线锚点、逐步闸门（提交集合相等、字节清单、显式 SHA refspec、推送后归零）、停止条件与 `RESULT.json` 回执要求 |
| v2.11 | 2026-12-28 | 批次执行效率规则第 10 条补充绝对路径要求（Owner 2026-12-28 经 DEC-LNKCARD-145 ⑤ 批准）：依据 lnkcard `lnkcard-store-candidate-display-name-20261227` 实施回执 INC-SCN-3（包 §5 的相对路径使容量输出落到测试包目录）；只补充出包要求，不改变既有执行模式、语义矩阵与权限语义 |
| v2.12 | 2026-12-29 | 批次执行效率规则新增第 12 条（已入库取证清单提交前自检；复利工程 user-approved，Owner 2026-12-29 批准晋升）：依据 lnkcard `lnkcard-store-display-name-closeout-20261228` 与 `lnkcard-store-delivery-outbound-20261228` 两批 Docs 回执核验的 DOC-FINDING-1（`browser/SHA256SUMS` 连续两批陈旧）；只新增执行方自检要求，不改变既有执行模式、语义矩阵与权限语义 |
