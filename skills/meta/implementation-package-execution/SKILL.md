---
name: implementation-package-execution
description: 一次性实施交接包（implementation-package）的项目仓侧标准执行入口 Skill。用于目标项目仓会话收到 docs 侧 released 实施包后，一行触发全流程执行：四要素校验（package_status=released、目标仓匹配、公司/产品上下文、消费状态判定）、执行模式/change 策略解析（autonomous-batch/plan-and-apply/read-only-verification/controlled-verification/authorized-dev-db-verification、consume-existing/create-or-consume + allowed_change_ids fail closed、受控核验须 policy none + 封闭空集 + executor_protocol_version 校验、授权 dev 库核验须显式 Owner 授权 + 精确资源身份 postgres-shared/lnkcre_dev/dev + 仅 000352 UP + 静态 envelope 检查在任何 DB 连接前 fail closed（版本前置 000351 与 DB 身份经首次申报的只读 preflight 连接核验，该连接即消费点；漂移则已消费报 failed/blocked 禁止 retry））、preflight 门禁自读、权限宣告、按波次自主实施（plan-and-apply 下先创建/补齐 OpenSpec 工件并 strict validate 再 apply）、发射 implementation-return 回执（含逐 change phase_record；controlled-verification 包改用模式专属核验回执：findings + 效果台账，无 phase_record；authorized-dev-db-verification 包改用专属 authorized_dev_db_verification 回执：命令/资源身份/迁移方向与版本/实际效果计数/before-after 观测/权限级 walkthrough/cleanup not-required，无任何实施声明）。预创建的 pending 空桩仅作 reservation，不阻断首次执行；已消费回执拒绝重跑。commit/archive/push 独立权限位，永不从 released/autonomous 推断。适用全部公司（lanlnk / lianyou，经 resolver 解析）全部产品；产品差异只出现在包体配置，不出现在协议结构。触发场景：“执行实施包 <绝对路径>”、“检查本产品 released 未消费实施包”、“实施包 preflight”、“输出实施包回执”。
compatibility: Pure prompt skill，无运行时脚本依赖。在目标项目仓会话内触发；协议唯一权威见本 skill references/execution-protocol.md 与 openspec-practice/references/implementation-package.md（本 skill 不复制契约正文）。
---

# Implementation Package Execution / 实施包项目侧执行入口

## 定位

docs → 项目仓 released implementation-package 的**项目仓侧标准执行入口**。docs 侧出包、Owner 决策与 release 审核仍归 `openspec-practice`；本 skill 只负责项目仓侧消费：校验、preflight、权限宣告、执行、回执。

适用全部公司（经 `COMPANY_BASE` / resolver 解析，当前 lanlnk、lianyou）与全部产品。产品差异只出现在包体配置（路径、门禁、S6/台账键），不出现在协议结构。

触发语（标准一行形态）：**「执行实施包 <绝对路径>」**。

## 快速流程

1. **解析包路径**：解析实施包绝对路径，**必须先复述**该路径与 `package_id` 再进入下一步。
2. **校验四要素**（任一失败立即拒绝并说明缺口）：
   - `package_status = released`（draft / candidate 包不得执行）；
   - 包体「目标仓」= 当前仓（resolver 给出的 `code_root` 绝对路径比对）；
   - resolver 公司/产品上下文可解析且与包一致（company_id / product_id）；
   - 同 `package_id` 的回执通过消费状态判定：pending 且 `package_consumed=false`、无执行完成证据的预创建空桩可继续；已消费、终态或含执行完成证据的回执拒绝重跑。
3. **preflight**：HEAD / origin 指针、工作区干净度、按执行协议 §1 核对输入锚点和当前适用性；门禁命令与证据路径**从本仓 AGENTS.md / Makefile 自读**——不硬编码任何产品的命令或路径。
4. **解析执行模式/change 策略**（缺字段按兼容默认 `autonomous-batch` + `consume-existing`，与 v1.x apply-existing 行为一致）：
   - LnkReport R2 FUSE 批次标记必须先交给 `references/execution-protocol.md`「批次专用分支」指定的入口（先用 `selects_branch` 识别，再调用 `dispatch`）；只接受独立显式协议，不回退到本流程的通用权限宣告、实现循环或旧核验分支。`/2` 采用「只读预检 → 持久排他占位 → 准备并复核实际资源 → 一次放行」；`/1` 仅保留历史回执校验。当前仅支持离线替身；不得运行真实主控、助手或探针。
   - `execution_mode: plan-and-apply` 和/或 `change_policy: create-or-consume` 时，包体**必须**附带封闭 `allowed_change_ids` 清单——缺失即拒绝执行并回呼（fail closed）；清单内 change 可在包内波次 scope 集合内创建/补齐 OpenSpec proposal/design/tasks/spec；
   - `consume-existing`（默认）下发现波次声明的 change 不存在 → 回呼，不自行创建；
   - `execution_mode: read-only-verification` → 进入**只读核验分支**（全写面 denied）：mode×policy 组合按契约 v2.1/v2.3「mode × policy 语义矩阵」（唯一权威）判定，权限宣告变体与 findings 回执形态按 `references/execution-protocol.md` §1 第 9 项 / §2 只读变体 / §5 只读分支执行——本 skill 不复制矩阵与枚举。
   - `execution_mode: controlled-verification` → 进入**受控核验分支**（独立非 apply 模式）：必须显式声明 `change_policy: none` + `allowed_change_ids: []`（封闭空集）+ 显式 `executor_protocol_version` 等于 `controlled-verification/1`，任一缺失/null/畸形或版本不支持 → 在任何带副作用命令前 fail closed，不落回任何默认分支；隔离效果清单（manifest）预检、权限宣告变体、执行纪律与模式专属回执按 `references/execution-protocol.md` §1 第 12 项 / §2 受控核验变体 / §3 受控核验执行纪律 / §5 受控核验回执分支执行——本 skill 不复制矩阵、清单与字段枚举。
   - `execution_mode: authorized-dev-db-verification` → 进入**授权 dev 库核验分支**（独立非 apply 模式，本批共享 dev migration envelope 专用，不得泛化为通用共享 DB 模板）：必须显式声明（无缺省解释、不落回任何默认分支）+ `change_policy: none` + `allowed_change_ids: []`（封闭空集）+ 显式 `executor_protocol_version: authorized-dev-db-verification/1` + 包体携带**显式 Owner 授权**；envelope 精确锁定：cluster `postgres-shared`、DB `lnkcre_dev`、环境 dev、仅迁移 `000352` UP（before 版本精确 `000351`）、保全全部既有数据。检查分两段：**静态 envelope 检查在任何数据库连接前**（unknown/unsupported、包体要求越界——DOWN/回滚/cleanup/reset/drop/truncate/其他 SQL/迁移/prod/mobile/其他 DB——→ 零连接拒绝）；**运行态检查经首次申报的只读 preflight 连接**（该连接即首个 DB command，消费点）——连接后先核验实际 DB 身份即 `postgres-shared`/`lnkcre_dev`/dev（不匹配立即断开、不运行迁移），再读 migration version 与数据前置条件（版本非精确 `000351` → 包已 consumed、如实报 failed/blocked、禁止 retry）。预检、权限宣告变体、执行纪律与专属 `authorized_dev_db_verification` 回执分支按 `references/execution-protocol.md` §1 第 13 项 / §2 授权 dev 库变体 / §3 授权 dev 库执行纪律 / §5 专属回执分支执行——本 skill 不复制清单与字段枚举。
5. **宣告权限**：按包权限表逐项列 granted / denied（至少覆盖 OpenSpec change 创建/补齐、commit / archive / push / docs 写入），权限优先级按契约（released 包授权 > 仓默认规则；commit/archive/push 各自独立判定，push 与 commit 均不得由 released/autonomous/plan-and-apply 推断；docs 写入永不获得）。`read-only-verification` 包改用协议 §2 只读变体模板整体替换（denied 边界与 DB 读写区分细则见协议，本 skill 不复制）。`controlled-verification` 包改用协议 §2 受控核验变体模板整体替换（逐清单项 granted/denied、保护项永拒；本模式跳过实现循环，不 apply、不记 phase_record）。`authorized-dev-db-verification` 包改用协议 §2 授权 dev 库变体模板整体替换（仅 §1 第 13 项预检全过后 granted 项生效，限定 postgres-shared/lnkcre_dev/dev 与 000352 UP；本模式跳过实现循环，不 apply、不记 phase_record）。
6. **执行**：按包内依赖波次与授权推进，**一次一个 apply**，尊重仓内 OpenSpec 纪律（`openspec-*` skills / `opsx apply` 短语或既有工作流）。plan-and-apply 下每个 change 按「创建/补齐工件 → strict validate → apply」三段推进：validate 不过不得 apply；逐 change 记录 `phase_record`（created / planned / validated / implemented，未发生阶段如实标 skipped+原因）。`read-only-verification` 包不 apply、不创建 change，按协议只读分支输出核验结论与 findings 证据锚点。`controlled-verification` 包不 apply、不创建 change、不记 phase_record，仅按封闭隔离效果清单执行申报命令；一次性消费点 = 首个已申报副作用或运行时启动孰先（preflight 阻断保持未消费，窗口开后不得重跑）；出现未申报效果或超限 → 停止受影响活动、保全证据，按协议处理。`authorized-dev-db-verification` 包不 apply、不创建 change、不记 phase_record，仅按 §1 第 13 项预检通过后的 envelope 执行：静态 envelope 检查零连接通过后，经**首次申报的只读 preflight 连接**核验 DB 身份（不匹配立即断开、不运行迁移）并读 migration version 与数据前置条件（消费点 = 该首个 DB command 开始），随后 before 只读取证 → 仅既有 dbops migration 命令推进 000352 UP → after 只读取证 + 权限级 UI/API walkthrough；审计实际受影响计数并保全数据（cleanup not-required，数据保留）；失败/未知漂移立即停止、无自动回滚；首个 DB 命令开始后无论成败不得重试重跑（版本漂移同样视为已消费，报 failed/blocked，禁止 retry）。
7. **fail closed**：越权（change ID / scope 超出 allowed_change_ids 或波次）、语义待决（包内 Owner 决策不足以裁决当前切片产品语义）、环境边界问题（依赖/权限/共享环境无法隔离）→ 停对应 change 并按异常回呼格式上报，不静默变通。
8. **自主推进**：仅在包内异常回呼条件或上一条 fail closed 命中时暂停对应行并回呼 docs（格式见协议），其余自主推进，**不向 docs 请求步骤级提示**。
9. **回执**：按包内 `checkpoint_policy` 发射 `implementation-return` JSON 并自校验字段（schema 自检清单见协议；plan-and-apply/create-or-consume 包必须含逐 change `phase_record`；read-only 包用 findings 分支；controlled-verification 包用协议 §5 受控核验回执分支——模式专属核验形态，无 phase_record/实施声明；authorized-dev-db-verification 包用协议 §5 `authorized_dev_db_verification` 专属回执分支——命令/资源身份/迁移方向与版本/实际效果计数/before-after 观测/权限级 walkthrough/cleanup not-required/证据哈希/保护面，无任何 feature/apply 声明）。

## 硬门禁

- 四要素校验失败 → 立即拒绝执行并说明缺口，不做「部分执行」。
- 权限表驱动一切写动作：表内未列即 denied；push 与 commit 不得由「自主执行 / released / plan-and-apply」推断，各自独立权限位。
- OpenSpec change 创建/补齐仅在 `plan-and-apply` / `create-or-consume` + 封闭 `allowed_change_ids` 同时成立时 granted，且 change scope 必须落在包内波次 scope 集合内；三者任一不满足 → fail closed 回呼。
- 语义待决、环境边界问题 → 停对应 change 回呼，不静默变通。
- return 发射前做 schema 自检（逐字段对照契约附录）。
- 不写 docs 仓；不改产品语义 / S6 判据 / Owner 决策。
- 消费守卫：同 `package_id` 的 return 只有在已消费、已进入终态或含执行完成证据时才拒绝重跑；pending 且 `package_consumed=false` 的合法空桩 reservation 不阻断首次执行（空桩 ≠ 目标未实施证明，按契约 v2.1 核对目标侧证据渠道）。
- `read-only-verification`：全写面 denied；mode×policy 非法组合按契约 v2.1 语义矩阵在 preflight 拒绝；findings 回执 `changes=[]` 须附模式与原因，发射前必须实际运行严格校验——细则见 `references/execution-protocol.md`。
- `controlled-verification`：mode/policy/封闭空集/`executor_protocol_version` 任一不满足 → 在任何带副作用命令前拒绝（无缺省解释、无宽容回退，不落回默认分支）；隔离效果清单预检不过或资源不可证明可弃置/隔离（业务库、既有权限行、未隔离共享资源）→ 连接前即拒（拒绝即零连接、零写入，回执台账须如实记录 isolated/disposable 判定）；产品代码/测试、OpenSpec 创建/修改/apply、业务库、既有用户/权限行、提权绕过、commit/archive/spec sync/push、docs 写入永不可授予；一次性消费点 = 首个已申报副作用或运行时启动孰先，窗口开后无论成败/中断均不得重跑；未申报效果或超限 → 停止受影响活动、保全证据——细则见 `references/execution-protocol.md`。
- `authorized-dev-db-verification`：unknown/unsupported（mode/version 缺失、null、畸形或不是本分支固定值）→ 在**任何数据库连接前** fail closed（零连接、零写入，不落回任何默认分支）；静态 envelope 越界（无显式 Owner 授权、包体声明的 cluster/DB/环境不匹配 `postgres-shared`/`lnkcre_dev`/dev、含 DOWN/回滚/cleanup/reset/drop/truncate/其他 SQL/迁移、目标含 prod/mobile/其他 DB）→ 连接前即拒（零连接）；运行态检查经首次申报的只读 preflight 连接：实际 DB 身份不匹配 → 立即断开、不运行迁移；`lnkcre_dev` 当前迁移版本非精确 `000351` → 包已 consumed、报 failed/blocked、禁止 retry；执行中失败或未知漂移 → 立即停止、保全证据、**无自动回滚**；首个 DB 命令（含 preflight 连接）开始后无论成败/中断不得重试重跑；仅经既有 dbops migration 命令推进 `000352` UP 一次；全部既有数据保留（cleanup not-required），**不得出现任何 isolated/disposable 表述**（dev 共享库不满足该语义），不得泛化为通用共享 DB 模板；产品代码/测试、OpenSpec 创建/apply、commit/archive/spec sync/push、docs 写入永不可授予——细则见 `references/execution-protocol.md`。

## 维护

- 协议唯一权威 = 本 skill `references/execution-protocol.md` + 契约 `skills/meta/openspec-practice/references/implementation-package.md`（v1.4+；执行模式/change 策略见契约 v2.0「执行模式与 change 策略」，read-only 分支/组合矩阵/版本三分见 v2.1，controlled-verification 受控核验分支/隔离效果清单/一次性消费窗口见 v2.3；`authorized-dev-db-verification` 为契约 v2.4 登记的独立模式，协议版本 `authorized-dev-db-verification/1`，按本仓 references/execution-protocol.md §1 第 13 项执行；执行器支持版本须与共享回执校验器支持集合一致，不得自行泛化）。
- 本 skill 不复制契约正文与协议矩阵，也不复制受控核验清单与回执字段枚举（以共享 schema 与 compat 校验为准）；契约升级时只核对协议文件与新版契约不矛盾。
