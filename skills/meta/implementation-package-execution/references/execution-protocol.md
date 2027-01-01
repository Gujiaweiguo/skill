# 执行协议（implementation-package-execution）

> 契约权威：`skills/meta/openspec-practice/references/implementation-package.md`（v1.4+；执行模式与 change 策略按 v2.0，read-only-verification 分支、mode×policy 矩阵与版本三分按 v2.1，controlled-verification 受控核验分支按 v2.3「受控核验包」，授权开发库只读 SQL 逐语句 fail-closed 与 sequence 条件式核验按 v2.5，授权开发库消费点统一与「已消费、迁移未启动」回执分支按 v2.6）。本文件是项目仓侧执行协议的展开，不复制契约正文；两者矛盾时以契约为准。
>
> **本执行器支持的 `executor_protocol_version` 集合**：`controlled-verification/1`、`authorized-dev-db-verification/1`、`lnkreport-r2-fuse-verification/1`、`lnkreport-r2-fuse-verification/2`。集合与 `implementation_return_compat.SUPPORTED_EXECUTOR_PROTOCOL_VERSIONS` 对齐；各分支仅接受自己的版本，不得交叉。FUSE `/1` 仅保留历史回执校验，`/2` 登记下述批次专用入口的离线支持，不是通用契约模式或宿主运行许可。任一显式版本缺失（模式要求时）、非字符串或不匹配，或 `execution_mode` 未知/null/畸形 → 在**任何带副作用命令执行前、任何数据库连接前** fail closed，不落回任何默认分支。

## 批次专用分支：LnkReport R2 FUSE（`lnkreport-r2-fuse-verification/2`）

- 仅 `lnkreport-r2-v3-fuse-isolation-probe-20270101` / `lanlnk` / `lnkreport` / `/opt/code/lnkreport`；必须显式选 `lnkreport-r2-fuse-verification`、本版本、`none`、`[]`。以 `scripts/lnkreport_r2_fuse_admission.py` 的 `selects_branch` 识别本批标记，交 `dispatch` 校验；拒绝 `/1` 执行、旧模式回退、apply 或手工绕行。通用契约和旧分支权限不变。
- **第一道门：只读预检 → 持久排他占位（消费点）。** 独立校验已发布包的完整规范 JSON 摘要、当次 Owner 授权锚及全部封存输入的实测摘要（含助手字节和命令）。核验可信父路径、规范路径、挂载尚不存在、预期隔离约束及既有回执；不接受规划 namespace 或父挂载 ID 充作实测。只读预检失败不写占位、不准备资源。预检通过后，在预置、可信、独占的持久目录内按批次 ID 原子排他创建占位，同步文件与目录后才准准备资源。占位不得清除或重用；同批已有占位或既有消费证据拒绝重跑；占位持久性不明则停止并保留现场，不报「未消费」。
- **第二道门：准备 → 绑定与核验 → 复核后只放行一次。** `prepare` 只能在持久占位后调用，且不能触达助手（成功返回 `None`，失败抛错）；`observe_bound` 必须通过可信适配器取得实际 namespace 句柄身份、父挂载、独占路径身份、传播与隔离证据，并匹配封存的设备与助手身份。使用前再次观测并比较绑定；只有 `mount_once` 能接收放行，准备与观测回调不能持有该调用权。缺证、漂移、读取异常或准备失败均不调用 `mount_once`，保留占位，并如实记录已经发生的准备效果、清理和残留。未来主控必须持有已验证句柄至使用，回收前再核身份；只允许清理有证据属于本次的资源，不得重试。
- 当前仅有离线回调边界，**无宿主适配器、真实主控、挂载或探针运行许可**。签发和执行须另获授权；完整 argv/环境、唯一可继承设备 fd、运行/回收/证据硬限额须封存。助手限 `/usr/bin/fusermount3`，设备限 `/dev/fuse`，挂载路径限定在本批证据根内。只允许专用挂载及身份仍一致时至多一次普通卸载；无 sudo、`allow_other`、lazy/force、安装或一般提权权限，客户端不得持控制端。禁止项目写入及项目测试、真实服务、DB、OpenSpec、Git 发布和 Docs 写入。
- 严格回执用 `lnkreport_r2_fuse_verification` 台账，`changes: []`，走共享 `implementation_return_report`（命令见 §5「发射前必须实际运行 Draft202012 严格校验」；协议级违约为退出码 `1`）。分别记录预检未消费、占位后零挂载、已挂载情况：不得用 `preflight-blocked` 隐去准备效果；占位不是挂载证据。只有具备完整正向探针、资源归属、硬限额、保护面与独立回收证据，才可报 `passed`。不写实施声明。

## 1. Preflight checklist（逐项可勾选）

```markdown
- [ ] 1. 包路径已解析为绝对路径，并向用户复述路径与 package_id
- [ ] 2. package_status = released（draft/candidate 拒绝）
- [ ] 3. 包体「目标仓」绝对路径 == 当前仓根目录
- [ ] 4. resolver 公司/产品上下文：company_id / company_base / product_id 与包一致
- [ ] 5. 同 package_id 的 implementation-return 消费守卫已判定（权威规则见契约「一次性消费守卫」）：pending 且 `package_consumed=false`、无 feature commit / verification SHA / archive commit/path 的预创建空桩仅作 reservation，可继续**仅当**同时按契约 v2.1 核对目标侧证据渠道（同 package_id 既有回执 / 目标仓 active changes / feature commits）无已实施迹象——空桩本身不证明未实施；已消费、含执行完成证据或目标侧有已实施迹象则拒绝重跑并回呼 Owner
- [ ] 6. git 状态已采集：当前 HEAD、origin/main 指针、工作区干净度（脏文件逐一登记）
- [ ] 7. 输入锚点核对（基线漂移判定树）：按契约「签发路径检查」解析新格式锚表，用绝对路径确定所属仓库，逐行从声明的提交取文件字节复算 SHA-256。声明提交或路径不可读、哈希不匹配时暂停并回呼签发侧。历史包按签发时的路径约定和锚点格式处理。固定提交的字节核验通过后仍走②核对当前适用性。没有指定提交的历史锚点先按包声明的路径重算，如有差异则按判定树处置——① 锚点哈希是否可在所属仓库的**提交历史**中复验（逐可考历史版本重算比对）？可考历史不全、无法穷尽核对 → 如实记「无法判定」，升级回呼签发侧，不得把核对能力不足当成「瞬态未提交」证明；确认不可复验 = 签发侧瞬态锚点缺陷，同样升级回呼，不得对当前工作区重试匹配；② 可复验时，当前 HEAD / 工作区是否已前进超过锚点版本？已前进 → 内容级等价比对：**仅当既有授权与包适用条件仍覆盖当前输入**时才可记 discrepancy 后放行；等价但授权/适用条件不覆盖、不等价或无法判定 → 暂停回呼 docs 重新出包；未前进（锚点即当前字节）→ 记录后放行；③ 处置分支与证据（比对命令输出、diff 摘要）逐项记录进回执。**字节匹配不跳过②**——锚点在历史中字节匹配 ≠ 当前输入仍适用于继续执行（包可能已在更新版本重新签发）
- [ ] 8. 门禁命令自读：从本仓 AGENTS.md / Makefile 读出验证/测试命令与证据路径（禁止沿用其他产品的硬编码）
- [ ] 9. OpenSpec 概况：active changes、archive 概况、涉及的 scopes 与包内波次对得上；**执行模式/change 策略解析按契约 v2.1/v2.3「mode × policy 语义矩阵」（唯一权威）逐格判定**：先解析 `execution_mode`（含只读分支短路——不存在先于只读分支评估的创建模式通用条件），再解析 `change_policy`；未知/null/畸形 mode 或 policy 一律拒绝。执行要点：两字段缺省 = 兼容默认 `autonomous-batch` + `consume-existing`；`plan-and-apply` / `create-or-consume` 必须附封闭 `allowed_change_ids`（缺失即停在 preflight 回呼，fail closed）；`read-only-verification` 接受 `none` + `[]` 封闭空集、拒绝创建策略与非空集、缺省按 `none`/`[]` 解释、`consume-existing` 仅作无写权限旧别名；`controlled-verification` 必须显式声明（无缺省解释）且配 `change_policy: none` + `allowed_change_ids: []`（封闭空集）+ 显式 `executor_protocol_version` 等于 `controlled-verification/1`，非 `none` policy、非空清单、字段缺失/null/畸形或版本缺失/不支持 → 在任何带副作用命令前拒绝并回呼；`authorized-dev-db-verification` 同样必须显式声明（无缺省解释、不落回任何默认分支）、配 `change_policy: none` + `allowed_change_ids: []`（封闭空集）+ 显式 `executor_protocol_version: authorized-dev-db-verification/1`，且通过 §1 第 13 项全部预检后才允许建立数据库连接（旧执行器与旧契约不得把该值落回任何默认分支；判定格与拒绝组合见契约矩阵，本协议不复制）
- [ ] 10. 独占边界确认：包内声明的 tracked 文件/数据库/权限/路由/共享组件无他会话在途冲突
- [ ] 11. fail closed 预判：无越权（change ID/scope 超清单或波次）、无语义待决（包 Owner 决策覆盖全部范围内切片）、无环境边界问题（依赖/权限/共享环境可隔离）——任一命中 → 停在 preflight 按异常回呼格式上报
- [ ] 12. **受控核验 manifest 预检（仅 `controlled-verification` 包）**：对包体封闭隔离效果清单（形态见契约 v2.3「受控核验包」）逐项核验——① 资源：标识精确、可证明**可弃置且隔离**（业务库、既有用户/权限行集、未隔离共享资源、无法证明可弃置/隔离的资源 → **连接或变更前即停**，拒绝即零连接、零写入，不做探查性连接）；② 身份与命令：执行身份、命令形态与清单逐字一致，禁通配符/无界目标；③ 效果集与定量上限：对象/操作/数量/时间/进程上限可核对，每个效果可归因到清单内资源与身份；④ 保护资源：显式排除面齐备；⑤ 前后观测：before/after 取证计划完整（观测只记录效果，不事后追认授权）；⑥ 清理与回读：清理动作按资源排序、含独立清理后回读，不抹除证据、不触碰包外资源；⑦ 停止条件明确。任一项缺失、无界、不可核验或隔离证明不可判定 → 停在 preflight（包保持未消费），不发起连接、不执行任何带副作用命令，按 §4 回呼。回执台账中的 `resources` 必须如实记录 isolated/disposable 判定依据与结果（逐条 `isolated: true` / `disposable: true`）
- [ ] 13. **授权 dev 库核验预检（仅 `authorized-dev-db-verification` 包，本批共享 dev migration envelope 专用，不得泛化为通用共享 DB 模板）**：分两段——**A 段为静态 envelope 检查，在任何数据库连接前完成**（任一不满足 → 零连接拒绝，包保持未消费，按 §4 回呼）；**B 段为运行态检查，经首次申报的只读 preflight 连接完成**（该连接即首个 DB command，消费点自其开始）：
     A 段（静态，零连接判定）——
     ① 包体携带**显式 Owner 授权**（逐字引用授权语句/指针，缺显式授权即拒，不得由 released 状态推断）；
     ② 资源身份声明精确匹配：cluster = `postgres-shared`、database = `lnkcre_dev`、environment = dev，三者逐字一致；
     ③ `executor_protocol_version` 显式声明为 `authorized-dev-db-verification/1`（缺失/null/畸形/不在支持集 → 拒绝，不落回 controlled-verification 或任何默认分支）；
     ④ 迁移面唯一：仅 migration `000352` 的 **UP** 方向；包体不得包含 DOWN/回滚、cleanup/reset/drop/truncate、其他 SQL 或其他迁移；出现任一 → 拒绝；
     ⑤ 既有数据保全：包体声明保留全部既有数据（dev 共享库非 disposable，**禁止任何 isolated/disposable 表述或判定**）；
     ⑥ 禁面确认：不触 prod / mobile / 其他任何 DB；无产品代码/测试修改、无 OpenSpec 创建/apply、无 commit/archive/spec-sync/push、无 docs 写入；
     ⑦ 命令形态：仅执行本仓**既有 dbops migration 命令**（自读确认其存在与形态，不新造命令、不走 ad-hoc SQL）；
     ⑧ 观测计划：before/after 均为只读取证，且按**只读核验单元**逐项登记 SQL、客户端错误闭锁设置（`psql` 为 `ON_ERROR_STOP` 等效）与 pipeline 失败传播设置（`pipefail` 等效）、证据文件布局及 sequence 下限检查的适用条件（声明缺失或与 §3 闭锁属性相悖 → 拒绝）；after 含权限级 UI/API walkthrough（只核验权限面，不做功能实施声明）；
     ⑨ 停止条件明确：任何失败或未知漂移 → 立即停止，**无自动回滚**，保全证据回呼。
     B 段（运行态，经首次申报的只读 preflight 连接；消费点 = 首个 DB command 开始，此前 A 段被拒的包零连接、保持未消费）——
     ⑩ 连接后先核验**实际 DB 身份**即 `postgres-shared` 上的 `lnkcre_dev`（dev 环境）：不匹配 → **立即断开、不运行迁移**，按 §4 回呼如实报 blocked；
     ⑪ 随后只读读取 migration version 与数据前置条件：当前迁移版本**精确为 `000351`**（任何其他版本、缺失或不可判定 → 包已 consumed（preflight 连接已计入消费点）、如实报 failed/blocked、**禁止 retry**，不自动推进、不改版本）。
     ⑫ 此后每个只读核验单元按 §3「只读 SQL 单元闭锁」与「sequence 条件式核验」执行：任一单元 SQL 失败、解析失败、断言失败或 sequence 关联未知 → 立即停止，后续单元、迁移命令与 walkthrough 均不执行，单元证据原样保全（包已消费，不得重跑）。
```

任何一项无法勾选 → 停在 preflight，输出缺口，不进入执行。

## 2. 权限宣告输出模板

preflight 通过后、首个写动作前，必须输出一次：

```markdown
## 权限宣告（package_id: <id>）

| 权限位 | 状态 | 来源 |
|---|---|---|
| OpenSpec change 创建/补齐（proposal/design/tasks/spec） | granted（仅 plan-and-apply / create-or-consume 且 change ID ∈ allowed_change_ids、scope ∈ 波次 scope 集合）/ denied | 包执行模式与 change 策略；任一条件不满足即 denied |
| 范围内代码与测试（先写可失败测试） | granted | 包 §3 批次授权 |
| 精确 pathspec commit | granted/denied | 权限表（独立权限位，不得由 released/autonomous/plan-and-apply 推断） |
| 归档 + delta specs 同步 | granted/denied | 权限表（过门禁后，独立权限位） |
| push | granted/denied | 权限表（默认 denied，独立权限位，仅显式授予） |
| docs 仓写入 | denied | 永不可授予 |
| 产品语义 / S6 判据 / Owner 决策变更 | denied | 永不可授予 |

权限优先级：用户当前会话指令 > released 包批次授权 > 本仓默认规则（含「默认不提交 Git」）> 只读。
本宣告覆盖本仓默认不提交条款的范围 = 上表 granted 各项，且仅限包内 scope。
```

**read-only-verification 变体模板**（包 `execution_mode: read-only-verification` 时必须整体替换上表输出——实现模式模板中的 granted 行在只读模式不得保留）：

```markdown
## 权限宣告（package_id: <id>，execution_mode: read-only-verification）

| 权限位 | 状态 | 来源 |
|---|---|---|
| OpenSpec change 创建/补齐 | denied | execution_mode: read-only-verification |
| 代码与测试修改 | denied | execution_mode: read-only-verification |
| 数据库写入 / 迁移 | denied | 永不可授予 |
| commit | denied | 独立权限位，未授予 |
| archive | denied | 独立权限位，未授予 |
| push | denied | 独立权限位，未授予 |
| docs 仓写入 | denied | 永不可授予 |
| 产品语义 / S6 判据 / Owner 决策变更 | denied | 永不可授予 |
| 目标仓文件读取、无持久副作用的检查 | granted（仅限包内核验范围） | 包核验范围 |
| 数据库只读查询 | 须另行范围授权 + 连接授权（文件读取权限不隐含 DB 访问；DB 只读与 DB 写入是不同权限面，前者授权不放宽后者） | 包内显式授权 |
| 有副作用的测试/核验命令 | 默认 denied；仅包内显式列举且事前明确授权时，在该批准边界内可执行；授权不放宽 DB 写入/迁移 | OQ-2 裁决口径 |

只读模式授权边界 = 上表 granted 各项且仅限包内核验范围。执行前后的状态核对只是证据采集，不构成任何授权、不替代事前授权。
```

**controlled-verification 变体模板**（包 `execution_mode: controlled-verification` 时必须整体替换实现模式模板输出——实现模式模板中的 granted 行在本模式不得保留；逐类权限缺省 denied，仅 released 包 manifest 显式列明才 granted，且仅限所列资源/身份/命令/上限）：

```markdown
## 权限宣告（package_id: <id>，execution_mode: controlled-verification）

| 权限位 | 状态 | 来源 |
|---|---|---|
| OpenSpec change 创建/补齐/apply | denied | 永不可授予（受控核验不进入任何 apply/实现生命周期，也不记录 phase_record / feature_commits / gates，跳过 §3 全部循环） |
| 产品代码与测试修改 | denied | 永不可授予 |
| 业务数据库写入 / 既有用户/权限行变更 | denied | 永不可授予；被拒资源连接前即停（零连接、零写入） |
| 提权 / 权限绕过 / 全局角色或类生产共享态变更 | denied | 永不可授予 |
| commit | denied | 独立权限位，本模式永不可授予 |
| archive + delta specs 同步（spec sync） | denied | 独立权限位，本模式永不可授予 |
| push | denied | 独立权限位，本模式永不可授予 |
| docs 仓写入 | denied | 永不可授予 |
| 产品语义 / S6 判据 / Owner 决策变更 | denied | 永不可授予 |
| 清单内每个具名可弃置隔离资源 × 每类操作（资源准备 / 迁移 / 身份与数据设置 / 运行时写入 / 只读采样 / 清理 / 进程启停） | granted（仅当该资源该操作在 released 包隔离效果清单中逐项显式授予，且资源已通过 §1 第 12 项隔离预检；限定于清单所列身份/命令/对象/效果/定量上限）/ denied | 包隔离效果清单逐项判定；缺位、目标通配/无界或无法与保护资源分离即 denied，不推断、不扩权 |

受控核验授权边界 = 上表 granted 各项且仅限清单内资源/身份/命令/上限。denied 资源零连接、零写入；before/after 观测与清理回读只是证据采集，不构成任何授权、不事后追认。
```

**authorized-dev-db-verification 变体模板**（包 `execution_mode: authorized-dev-db-verification` 时必须整体替换实现模式模板输出——实现模式模板中的 granted 行在本模式不得保留；仅 §1 第 13 项预检全部通过后 granted 项方生效，且仅限本批 dev migration envelope）：

```markdown
## 权限宣告（package_id: <id>，execution_mode: authorized-dev-db-verification）

| 权限位 | 状态 | 来源 |
|---|---|---|
| OpenSpec change 创建/补齐/apply | denied | 永不可授予（本模式不进入任何 apply/实现生命周期，无 phase_record / feature_commits / gates） |
| 产品代码与测试修改 | denied | 永不可授予 |
| 数据库连接（仅 cluster `postgres-shared` / DB `lnkcre_dev` / dev 环境，只读观测 + 申报的唯一迁移） | granted（仅当 §1 第 13 项 A 段①–⑨全部通过；首次连接为申报的只读 preflight 连接，B 段⑩⑪在该连接上核验；仅限该库、该迁移、该方向；不扩展到任何其他连接目标） | 包显式 Owner 授权 + §1 第 13 项预检 |
| 迁移 `000352` UP（仅经本仓既有 dbops migration 命令） | granted（仅限该命令、该迁移、UP 方向） | 包显式 Owner 授权 |
| DOWN / 回滚 / cleanup / reset / drop / truncate / 任何其他 SQL / 其他迁移 | denied | 永不可授予（无自动回滚） |
| 其他数据库（prod / mobile / 任何非 `lnkcre_dev` 目标） | denied | 永不可授予（连接前即拒，零连接） |
| commit | denied | 独立权限位，本模式永不可授予 |
| archive + delta specs 同步（spec sync） | denied | 独立权限位，本模式永不可授予 |
| push | denied | 独立权限位，本模式永不可授予 |
| docs 仓写入 | denied | 永不可授予 |
| 产品语义 / S6 判据 / Owner 决策变更 | denied | 永不可授予 |
| 只读取证（before/after 快照、权限级 UI/API walkthrough） | granted（仅限包内核验范围；不构成授权、不事后追认） | 包核验范围 |

本模式授权边界 = 上表 granted 各项且仅限本批 envelope 声明的库/迁移/方向/命令。dev 共享库**不是隔离/可弃置资源**：本模式不引用、不允许任何 isolated/disposable 表述；全部既有数据保留，cleanup 记 `not-required`。观测与 walkthrough 只是证据采集，不构成授权。
```

## 3. 执行循环状态

**仅适用实现模式**（`autonomous-batch` / `plan-and-apply`，含缺省解释）；`read-only-verification` 包跳过本节全部循环（不 apply、不记录 phase_record / feature_commits / gates），按 §2 只读宣告与 §5 findings 分支输出核验结论；`controlled-verification` 与 `authorized-dev-db-verification` 包同样跳过本节全部实现循环（见各自执行纪律）。

**受控核验执行纪律（仅 `controlled-verification` 包）**：同样跳过本节实现循环（不 apply、不创建 change、不记录 phase_record / feature_commits / gates），改按以下推进：

- 仅执行 §1 第 12 项预检通过、§2 宣告 granted 的清单内命令；逐命令对照清单的身份/对象/效果/定量上限（数量/时间/进程）。
- **一次性消费点** = 首个已申报副作用或运行时启动，**孰先**；仅 preflight 阶段被阻断的包保持 `package_consumed=false`（未消费，可修正重签）。窗口开后无论后续成败或中断，包保持 consumed、不得重跑，回执如实记录部分效果与清理状态。
- **未申报效果或超限即停**：出现清单外副作用，或超出对象/命令/数量/时间/进程任一上限 → 立即停止受影响活动、**保全证据**、按 §4 异常回呼格式如实报 blocked/failed，不静默扩清单、不重试绕限。
- 清理按清单声明顺序执行、随后独立回读验证；清理不得抹除证据、不得触碰包外资源；清理失败本身如实记入回执，不追认任何授权。
- 回执台账 `resources` 必须如实记录 isolated/disposable 判定依据与结果；运行中发现某资源实际不满足隔离或可弃置 → 按未申报/不可核验处理：停止受影响活动、保全证据、报 blocked/failed，不静默降级继续。

**authorized-dev-db-verification 执行纪律（仅该模式包，本批共享 dev migration envelope 专用）**：同样跳过本节实现循环（不 apply、不创建 change、不记录 phase_record / feature_commits / gates），改按以下推进：

- **静态 envelope 检查（零连接）**：§1 第 13 项 A 段任一不满足 → 零连接拒绝（包保持未消费）。
- **首次申报的只读 preflight 连接（消费点）**：消费点 = 首个 DB command 开始，即该 preflight 连接。连接后先核验实际 DB 身份即 `postgres-shared` 上的 `lnkcre_dev`（dev 环境）：身份不匹配 → **立即断开、不运行迁移**，按 §4 如实报 blocked；身份匹配后只读读取 migration version 与数据前置条件：当前迁移版本必须精确为 `000351`——任何其他版本、缺失或不可判定 → 包已 consumed、如实报 failed/blocked、**禁止 retry**，不自动推进、不改版本。
- **before 只读取证**：对受影响对象做只读快照（版本、结构、受影响行计数），不做任何写动作；逐单元按下方「只读 SQL 单元闭锁」执行。
- **唯一写动作**：仅执行本仓既有 dbops migration 命令，把 `000352` 向 UP 推进一次；不执行任何其他 SQL、其他迁移、DOWN/回滚/cleanup/reset/drop/truncate。
- **after 只读取证 + walkthrough**：迁移完成后只读复核版本与受影响面（同样逐单元闭锁：任一单元失败即停，不做 walkthrough），并做**权限级** UI/API walkthrough（只核验权限面表现，不产出功能实施声明）。
- **一次性消费点 = 首个 DB command 开始（即只读 preflight 连接）**：一旦首个数据库命令开始执行，无论成败（含身份不匹配、版本漂移）均不得重试重跑；仅 A 段静态检查被拒的包保持未消费。
- **失败/未知漂移即停，无自动回滚**：任何失败（含任一只读 SQL 单元失败、sequence 关联未知）、版本漂移、效果计数与申报不符或未知状态 → 立即停止、保全证据、按 §4 如实报 blocked/failed；**不自动执行回滚**，不做任何补救性写动作。
- **审计并保全**：记录实际受影响计数（affected counts）并保全数据——全部既有数据保留，cleanup 记 `not-required`，不得出现 isolated/disposable 表述。
- **只读 SQL 单元闭锁（fail closed，契约 v2.5）**：身份核验、版本读取、before/after 快照、效果断言与 sequence 关联/取值查询逐单元执行并留证。任一单元出现 SQL statement 错误、输出解析失败或断言失败 → 该单元 failed/blocked，核验命令整体非零结束，**立即停止**：后续单元、唯一迁移命令与 walkthrough 均不执行；包已消费不得重跑，不以修正后重跑覆盖原失败证据，无自动回滚或补偿。等效实现必须同时满足五项闭锁属性：
  ① **客户端错误闭锁**——`psql` 启用 `ON_ERROR_STOP` 等效设置（并 `-X` 跳过 psqlrc）：任一 statement 出错立即非零退出，不继续执行后续 statement；
  ② **管道失败传播**——输出经 pipeline（`tee`、重定向）捕获时启用 `pipefail` 等效设置并保留原始客户端退出码；`tee` 或管道末端命令的成功不得覆盖客户端非零退出；
  ③ **不推断成功**——不得以末条语句状态、空输出、「未报错」或外层 shell 成功判定单元成功，单元成败只看其客户端退出码与断言结果；
  ④ **证据按单元绑定**——每单元独立目录保存 `command` / `stdout` / `stderr` / `exit_code` / `sha256sums`，单元目录已存在即拒绝运行，不覆盖既有证据（含失败证据）；
  ⑤ **调用纪律**——以 `set -euo pipefail` 按申报顺序串行调用，任一单元非零即终止。
  连接前可做离线语法检查，但它不替代 B 段身份核验、只读前置条件与运行时客户端错误闭锁；闭锁要求不扩大查询范围，不新增 DB 权限或连接目标，不授予写 SQL。

  参考命令形态（可直接复制；占位值按包体逐字登记替换，等价实现须满足同一闭锁属性；口令、密钥等机密走包内既有凭据通道，不得写进 `SQL_CLIENT` 参数或任何证据文件，连接标识 host / port / user / database 按本形态记入 `command` 证据）：

```bash
# 只读 SQL 核验单元参考命令形态（契约 v2.5）。占位值按包体逐字登记替换；等价实现须满足同一闭锁属性。
EVIDENCE_ROOT='<证据目录>'                    # 本次执行唯一；单元目录 = $EVIDENCE_ROOT/<unit-id>
SQL_DIR='<只读 SQL 目录>'                     # 包内逐字登记的只读 SQL 文件所在目录
SQL_CLIENT=(psql -h '<host>' -p '<port>' -U '<user>' -d '<database>')   # 只读连接身份与参数；口令/密钥等机密不得写进参数或证据

sql_unit() {                              # $1 = 单元 ID（全局唯一，不得复用）；$2 = 包内登记的只读 SQL 文件
  local unit=$1 sql=$2 rc=0
  local dir="$EVIDENCE_ROOT/$unit"
  mkdir -p -- "$EVIDENCE_ROOT" || return 77                       # 证据根目录无法建立（权限、空间等）→ 停止
  [ -e "$dir" ] && return 78                                      # 单元目录已存在 = 已运行过：拒绝覆盖既有证据（含失败证据）
  mkdir -- "$dir" || return 77
  printf '%s\n' "${SQL_CLIENT[*]} -X -v ON_ERROR_STOP=1 -At -f \"$sql\"" > "$dir/command"
  ( set -o pipefail                       # 管道内客户端失败必须传播：tee 的成功不得覆盖客户端退出码
    "${SQL_CLIENT[@]}" -X -v ON_ERROR_STOP=1 -At -f "$sql" 2> "$dir/stderr" | tee "$dir/stdout"
  ) || rc=$?                              # -X 跳过 psqlrc；-v ON_ERROR_STOP=1 首个 statement 出错即非零退出；-At 仅元组行（NULL 为空行）
  printf '%s\n' "$rc" > "$dir/exit_code"
  ( cd -- "$dir" && sha256sum -- command stdout stderr exit_code > sha256sums )
  return "$rc"                            # 非零 = 该单元 failed：调用方立即停止后续单元与全部写动作
}

unit_value() {                            # $1 = 单元目录；客户端成功且输出恰为一行时打印该行，否则非零退出
  local dir=$1 rc
  rc=$(cat -- "$dir/exit_code" 2>/dev/null) && [ "$rc" = 0 ] && [ "$(grep -c '' -- "$dir/stdout" 2>/dev/null)" = 1 ] || return 1
  tr -d '\r\n' < "$dir/stdout"
}

sequence_state() {                        # $1 = sequence 关联查询单元目录 → present / absent / unknown 写入 <dir>/sequence_state
  local dir=$1 value
  if ! value=$(unit_value "$dir"); then printf 'unknown\n' > "$dir/sequence_state"; return 1; fi     # 查询失败/权限不足/零行/多行 → 不得按 absent
  if [ -n "$value" ]; then printf 'present\n' > "$dir/sequence_state"; printf '%s\n' "$value" > "$dir/sequence_name"
  else printf 'absent\n' > "$dir/sequence_state"; fi                                                # 唯一空行 = NULL = 无关联 sequence
}

sequence_floor() {                        # $1 = sequence 取值单元目录；$2 = 包内明确的下限（非负整数）
  local dir=$1 floor=$2 value
  [[ "$floor" =~ ^[0-9]+$ ]] || { printf 'invalid-floor\n' > "$dir/sequence_floor"; return 2; }
  if ! value=$(unit_value "$dir") || [[ ! "$value" =~ ^[0-9]+$ ]]; then printf 'unknown\n' > "$dir/sequence_floor"; return 1; fi   # 取值失败/无法解析 → 不推断通过
  if [ "$value" -ge "$floor" ]; then printf 'passed\n' > "$dir/sequence_floor"
  else printf 'below-floor\n' > "$dir/sequence_floor"; return 1; fi                                              # 低于下限 → failed，立即停止
}
```

- **sequence 条件式核验（契约 v2.5）**：任何 sequence 下限要求先以只读关联查询判定，再按三态处置；`not-applicable` 仅在关联查询成功且明确无关联时成立。

  | 关联查询单元的结果 | 判定 | 处置 |
  |---|---|---|
  | 客户端退出 0，输出恰为一行且非空 | present（存在关联 sequence） | 执行只读取值单元并按包内明确下限核验：取值 ≥ 下限 → 通过；低于下限 → failed，立即停止 |
  | 客户端退出 0，输出恰为一空行（NULL） | absent（无关联 sequence） | 记录 `not-applicable` 与查询值/依据；不运行 `setval`、建序列、DDL 或任何修复 SQL |
  | 客户端非零（含权限不足）、零行、多行、证据缺失或取值非整数 | unknown | failed/blocked 并立即停止；不得按 absent 处理，不得推断通过 |

  调用形态（接在参考命令形态之后；unknown 非零即停，不归并为 absent）：

```bash
# sequence 条件式核验调用形态：present → 核验下限；absent → 只记 not-applicable；unknown → 非零即停（不归并为 absent）
sql_unit s1-seq-assoc "$SQL_DIR/seq-assoc.sql"                 # 包内登记的只读关联查询，如 pg_get_serial_sequence('<table>', '<column>')
sequence_state "$EVIDENCE_ROOT/s1-seq-assoc"
case "$(cat "$EVIDENCE_ROOT/s1-seq-assoc/sequence_state")" in
  present) sql_unit s2-seq-value "$SQL_DIR/seq-value.sql"; sequence_floor "$EVIDENCE_ROOT/s2-seq-value" '<下限>' ;;
  absent)  printf 'not-applicable\n' >> "$EVIDENCE_ROOT/s1-seq-assoc/sequence_state" ;;   # 只记录；不运行 setval / DDL / 修复 SQL
  *)       printf 'unexpected sequence_state; stop\n' >&2; exit 1 ;;                         # 防御分支：任何非预期状态一律停止
esac
```

  三态结果与依据（查询输出、客户端退出码、证据路径与哈希）按 §5 记入回执。

**实现模式执行循环**（原文，仅上述两模式及缺省解释适用）：

- 一次一个 change apply；每次 apply 前后记录实际 revision。
- **plan-and-apply 三段（仅当执行模式授权）**：每个 change 按「创建/补齐工件（仅 allowed_change_ids 内、scope 在波次集合内）→ strict validate（不过不得 apply）→ apply」推进；逐 change 记录 `phase_record`：`created`（含新建 change ID 与工件清单）/ `planned` / `validated`（含命令与结果）/ `implemented`，未发生阶段如实标 `skipped(附原因)`。apply-existing 单纯模式（默认）无此三段，行为与 v1.x 完全一致。
- 波次仅用于调度：无依赖切片可并行准备/验证，被阻塞切片不得拖停独立切片。
- 每 change 完成 → 记录 `feature_commits` / `verification_sha` / `gates`；过门禁且权限授予 → archive + delta spec 同步（保留未受影响 requirement/scenario）。
- 状态词只用：`pending / in-progress / blocked / done / skipped(附原因)`；不得把 blocked 写成 done。
- **fail closed 触发点**（执行中持续判定）：越权（清单/波次外 change 或 scope）、语义待决（Owner 决策不足以裁决当前切片）、环境边界问题（依赖/权限/共享环境无法隔离）→ 停对应 change，按 §4 格式回呼；其余切片不受影响继续推进。

## 4. 异常回呼输出格式

仅当包内「异常回呼条件」命中时回呼 docs，格式：

```markdown
## 异常回呼（package_id: <id>）
- 事实：<观察到什么，含 revision/命令输出摘要>
- 受影响 change：<change id 与波次>
- 最小决策请求：<一句话，可选项 + 推荐>
- 可独立继续切片：<不受影响、将继续推进的 change 清单>
```

不得因无关切片阻塞已授权且依赖独立的工作；其余一切自主推进，不向 docs 请求步骤级提示。

## 5. Return JSON 发射与自校验清单

按包内 `checkpoint_policy`（`track-close-or-N-s6-rows` / `per-batch`）发射 `implementation-return` JSON 到包体指定回执路径。发射前逐项自检：

```markdown
- [ ] schema_version / return_id / product_id / origin_flow 填写且 origin_flow = implementation-package-execution
- [ ] package_ref 指向本包 MD 绝对路径
- [ ] trace_ids 覆盖全部 wave/change/REQ
- [ ] source_revision / head_revision / commits_ahead_of_origin_main / pushed 与实际 git 状态一致
- [ ] changes[] 每 change 含 s6_rows / feature_commits / verification_sha / gates；plan-and-apply / create-or-consume 包还须含 phase_record（created / planned / validated / implemented，未发生阶段如实 skipped）
- [ ] read-only-verification 包的回执分支（最小显式字段见契约 v2.1 约束 7）：`execution_mode: "read-only-verification"`、`changes=[]` + 空集原因、核验范围与限度、findings（字符串 + 证据锚点：命令/路径/revision）、`schema_version: "1.0"`、初始 `review_status: "pending"`；引用的 gate/test 结论必须归因于抄录来源（archived evidence），不得伪称核验会话自身运行；不得伪造 feature commit / archive path / 已运行测试；`package_consumed` 语义与执行包一致（核验完成发射完整回执时置 true，空桩保持 false）；交付只落包内授权的本地回执路径——该路径在 docs 仓时仅在会话内交付内容、绝不写入
- [ ] controlled-verification 包的回执分支（模式专属核验形态，字段与规则同回执校验器 `implementation_return_compat.controlled_verification_return_violations`）：顶层 `executor_protocol_version`（固定 `controlled-verification/1`） + `execution_mode: "controlled-verification"` + `controlled_verification` 台账 + `changes=[]`。台账必填：`result`（blocked/passed/failed/partial）、`consumption_point`（preflight-blocked/first-side-effect/runtime-start）、`resources`、`commands`、`effects`、`observations`、`cleanup`（`status`：not-required/succeeded/failed/partial/skipped）、`findings`、`evidence_hashes`、`limits`、`protected_surfaces`；`deviations` 可选；`blocking_stage` 在 `consumption_point: preflight-blocked` 时必填。`resources` 每条须记录 `resource_id`、`isolated: true`、`disposable: true`（缺失或 false 视为无法证明可弃置且隔离，回执校验不通过）。一致性：`preflight-blocked` ⇒ `package_consumed=false` + `result=blocked` + `blocking_stage` 必填 + `effects` 为空（`commands` 可列出只读 preflight 命令）；`first-side-effect` / `runtime-start` ⇒ `package_consumed=true`。每条 `effect` 必须归属 `resources` 中已声明资源；`target` 不得通配/无界、不得命中受保护面；不得出现 commit/push/archive/spec-sync/apply 操作；`pushed` 不得为 true；`changes` 非空、顶层 `archive_commit` 为提交号、逐 change 携带 feature commit/phase_record 均属违约。findings 不向后续包授予任何权限
- [ ] authorized-dev-db-verification 包的回执分支（专属形态，`authorized_dev_db_verification`）：顶层 `executor_protocol_version: "authorized-dev-db-verification/1"` + `execution_mode: "authorized-dev-db-verification"` + `authorized_dev_db_verification` 台账 + `changes=[]`。迁移已启动时登记：`command`（实际执行的 dbops migration 命令）、`resource_identity`（cluster `postgres-shared` / DB `lnkcre_dev` / environment dev，实际核验值）、`migration`（direction: UP，version: 000352，含 before 版本 000351）、`effects`（实际受影响计数审计，逐项记录实际 affected counts 并注明数据已保留）、`before_observations` / `after_observations`（只读取证摘要与证据锚点）、`walkthrough`（权限级 UI/API walkthrough 结果）、`cleanup`（`status: "not-required"`，注明数据保留）、`evidence_hashes`、`protected_surfaces`（dev 共享库既有数据、prod/mobile/其他 DB、仓内代码/OpenSpec/提交面）。**禁止**：任何 feature commit / archive path / apply / phase_record / 实施声明（`changes` 非空、`archive_commit` 为提交号均属违约）；**禁止**任何 `isolated` / `disposable` 表述或判定（dev 共享库不满足该语义，出现即回执不合规）；`pushed` 不得为 true。一次性消费（契约 v2.6 统一）：首个申报的 DB 命令（即只读 preflight 连接）开始后无论成败/身份不匹配/版本漂移 `package_consumed=true` 不得重跑，`consumption_point` 记 `first-db-command`（旧词表 `first-side-effect` / `runtime-start` 仅为既有回执保留，判定不变）；A 段静态检查被拒（§1 第 13 项 A 段未过，零连接）→ `package_consumed=false` + `result: blocked` + `blocking_stage` 必填。失败/未知漂移（含 B 段版本非 `000351`、身份不匹配）如实报 `failed`/`blocked`，不得伪称 passed。该专属分支须通过共享回执校验器的严格校验；发射前实际运行并记录退出码，协议级违约返回 `1`，运行性问题返回 `2`，仅退出码 `0` 可发射。不得绕过或以宽松自检替代。只读 SQL 单元证据逐单元登记（契约 v2.5）：`commands` 逐单元记录命令、身份与 `exit_code`；`evidence_hashes` 记录每单元 `command` / `stdout` / `stderr` / `exit_code` 文件的路径与 sha256；`observations` 记录各单元结果，sequence 关联以 `sequence_applicability: present | absent | unknown` 标注（仅 absent 记 `not-applicable`）；失败单元如实登记，不得被后续记录替换或省略
- [ ] authorized-dev-db-verification 包的「已消费、迁移未启动」回执分支（契约 v2.6；共享校验 `implementation_return_compat.authorized_dev_db_verification_return_violations` 同口径）：迁移命令从未启动而停止（B 段身份不匹配、版本漂移、任一只读核验单元失败或 sequence 关联未知）时，另登记 `stop_stage`（停止阶段，封闭为 `db-identity-check` / `migration-version-precondition` / `before-snapshot`，与消费点分别登记），且 `consumption_point: first-db-command` + `package_consumed=true` + `result` 仅 `failed` / `blocked`；`applied_migrations=[]`、`effects=[]`、无 `after` 取证；失败单元在 `commands` 登记客户端原始 `exit_code` 与 `unit`。客户端退出 0 后的核验失败在该命令另记 `verification_result: failed` 与非空 `failure_reason`，核验命令整体仍按失败停止。客户端非零退出仍可作为失败记录。其 `evidence_hashes` 条目带同一 `unit`、哈希算法与非空哈希值。`commands` 只登记实际执行的命令，记录了迁移命令时不得使用此分支。`before` 取证按实际取得如实保留，失败发生在完整 before 快照之前时不要求完整。**禁止**放入该分支：已启动的迁移（迁移命令已执行）、迁移效果、`after` 取证、`passed` / `partial` 结果——迁移已启动按已消费迁移分支如实登记实际应用的 migration、效果与 before/after 取证；缺停止阶段、缺失败单元或其证据哈希同样校验不通过。仅退出码 `0` 可发射
- [ ] 发射前必须实际运行与回执侧同一严格校验命令：受控核验协议级违约（`controlled_verification_return_violations` 非空）时该命令同样返回退出码 `1`——源件形态校验与协议级校验任一不通过即 `1`，`1` 不得发射
- [ ] **发射前必须实际运行 Draft202012 严格校验**（可复制命令形态：`cd /opt/code/skill/skills/business/product-prd-generator && uv run --extra dev python -m product_prd_generator.implementation_return_report '<absolute-return.json>'`，jsonschema 在 dev extra；该命令的规范化步骤依赖 `skills/business/product-prd-generator/product_prd_generator/implementation_return_compat.py`，属跨 skill 共享文件，改其 API 或路径须同步本清单与 openspec-practice 的吸收侧复跑入口）。退出码语义：`0` = 源件严格校验通过；`1` = 源件存在校验错误（即使规范化视图通过——规范化通过不得追溯为源件通过）；`2` = 运行性问题（用法/文件读取/JSON 解析/依赖缺失），不是校验结论，修正运行条件后重跑。`1` 不得发射；不得以宽松自检脚本替代——历次形状违规回执均自称「自检 OK」而严格校验失败（见契约形状红线）。受控核验回执的协议级违约（`controlled_verification_return_violations` 非空）同样计入 `1`；legacy 回执退出码行为不变
- [ ] 路径类字段逐条存在性核对（契约 v2.8 形状红线；严格校验不查这一项）：`evidence_hashes[].path`、`external_originals.*.hashes[].path` 等须为存在的绝对路径或相对证据根的路径；由 `sha256sum` 清单行派生路径时按首个双空格切分取其后的相对路径，禁止对整行做固定偏移切片；计数、字节数等数值字段登记为 JSON 数值，不写成字符串
- [ ] s6_ledger_untouched / docs_anchoring / protected_workspace_preserved 三项硬边界均为核验事实
- [ ] incidents[] / follow_ups[] / docs_side_audit / review_status / proposed_updates[] 齐备
- [ ] package_consumed = true（首次执行完成的完整 return 才标记消费；预创建 pending 空桩保持 false）
```

## 6. 常见拒绝原因表

| 拒绝原因 | 表现 | 处置 |
|---|---|---|
| candidate/draft 包误当正式包 | `package_status ≠ released` | 退回 docs 侧走 Owner 确认 + release |
| 目标仓不匹配 | 包体「目标仓」≠ 当前仓 | 确认应在哪个仓执行；不迁移执行 |
| 基线漂移 | 输入锚点 SHA-256 重算不一致 | 回呼 docs 重新出包或确认工作区版本 |
| 包已消费 | 同 package_id 的 return 已标记 `package_consumed=true`、进入 reviewed/absorbed，或含执行完成证据 | 拒绝重跑；需重新出包授权 |
| 上下文不可解析 | company/product resolver 失败 | 停在四要素校验，说明缺口，不静默默认 |
| change 创建越权 | `plan-and-apply`/`create-or-consume` 但 `allowed_change_ids` 缺失，或要创建的 change ID 不在清单内 / scope 超出波次 | 停在 preflight 或对应 change，回呼 docs 补授权；不得自行扩权 |
| 语义待决 | 包内 Owner 决策不足以裁决当前切片产品语义 | 停对应 change 回呼（最小决策请求）；独立切片继续 |
| 环境边界问题 | 依赖/权限/共享环境无法隔离 | 停对应 change 回呼；不得静默变通 |
| read-only 模式组合冲突 | `read-only-verification` 搭配 `create-or-consume` 或非空 `allowed_change_ids`，或 `change_policy`/`allowed_change_ids` 显式 null / 畸形值 | 停在 preflight 拒绝并回呼 docs 修正包体；无任何实现模式默认可覆盖只读模式 |
| 受控核验模式组合冲突 | `controlled-verification` 搭配非 `none` policy、非空 `allowed_change_ids`、mode 字段缺失/null/畸形，或无缺省解释字段缺省 | 停在 preflight 拒绝（在任何带副作用命令前，包保持未消费）并回呼 docs 修正包体；不得落回任何默认分支 |
| executor 协议版本缺失/不支持 | 包未声明 `executor_protocol_version`，或声明值不是该模式固定版本（受控核验仅 `controlled-verification/1`） | 在任何带副作用命令前 fail closed 拒绝并回呼 docs；旧执行器不得带病执行 |
| 隔离无法证明 / 受保护资源被选中 | 清单资源为业务库、既有用户/权限行集、未隔离共享资源、无法证明可弃置/隔离，或命令/目标含通配符/无界 | 连接或变更前即停（零连接、零写入），停在 preflight（§1 第 12 项）回呼 docs；不重选资源、不静默替换 |
| 未申报 / 超限效果 | 运行中出现清单外副作用，或超出对象/命令/数量/时间/进程上限 | 立即停止受影响活动并保全证据，按 §4 回呼、如实报 blocked/failed；包保持 consumed 不得重跑，不得静默扩清单 |
| authorized-dev-db 模式组合冲突 | `authorized-dev-db-verification` 搭配非 `none` policy、非空 `allowed_change_ids`、字段缺失/null/畸形，或 `executor_protocol_version` 非 `authorized-dev-db-verification/1`、无显式 Owner 授权 | 在**任何数据库连接前** fail closed 拒绝（零连接，包保持未消费）并回呼 docs 修正包体；不落回 controlled-verification 或任何默认分支 |
| envelope 越界 | 包体要求 DOWN/回滚/cleanup/reset/drop/truncate、其他 SQL/迁移，或目标非 `postgres-shared`/`lnkcre_dev`/dev（prod、mobile、其他 DB） | 连接前即拒（零连接）；运行中发现同样立即停止、保全证据、回呼；无自动回滚 |
| dev 库版本漂移 | preflight 连接读取的 `lnkcre_dev` 当前迁移版本 ≠ 精确 `000351`，或 B 段身份核验不匹配（身份不匹配 → 立即断开、不运行迁移） | 包已 consumed（preflight 连接即消费点，`consumption_point: first-db-command`）：停止并如实报 failed/blocked、保全证据、禁止 retry；不自动推进、不改版本、不回滚；回执走「已消费、迁移未启动」分支（身份不匹配记 `stop_stage: db-identity-check`，版本漂移记 `stop_stage: migration-version-precondition`） |
| 一次性消费后重试 | 首个 DB 命令已开始（无论成败/中断）后再次尝试执行 | 拒绝重跑；包保持 consumed，如实回执部分效果 |
| 授权 dev 库只读 SQL 单元失败被掩盖 | 客户端未启用 `ON_ERROR_STOP` 等效设置，或 pipeline 未启用 `pipefail` 等效传播（`tee` 成功覆盖客户端非零退出），以末条语句、空输出或外层 shell 状态判定成功 | 单元按 failed/blocked 处理并立即停止后续核验与写动作；包已消费不得重跑，不以修正后重跑覆盖原失败证据 |
| 授权 dev 库 sequence 关联未知 | 关联查询失败、权限不足、关系无法判定或输出解析异常 | 按 failed/blocked 停止；不得按不存在处理，不运行 `setval`、DDL 或修复 SQL |
| 授权 dev 库迁移前停止回执越界 | 「已消费、迁移未启动」分支（`stop_stage`）放入已启动的迁移、非空 `applied_migrations` / `effects`、`after` 取证或 `passed` 结果，或与 `package_consumed=false` 组合，或缺停止阶段、失败单元及其证据哈希 | 共享回执校验返回 `1`，不得发射；迁移已启动改按已消费迁移分支如实登记，不得为通过校验伪造或省略事实 |
| 只读越权（试图写面动作） | 只读模式下尝试创建 change、修改代码/测试、commit、archive、push、写 docs 仓、DB 写入/迁移，或执行未事前授权的有副作用命令 | 立即停止该动作并按 §4 异常回呼格式上报；状态核对与回执发射不构成授权 |
