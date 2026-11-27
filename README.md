# 号卡更换与激活办理平台（SIM Replacement & Activation）
## 含独立「家庭宽带移机」业务模型（Broadband Relocation）

一个用于演练“客户申请换卡 → 身份核验 → 营业分配兼容卡 → 网络准备/停旧/启新 → 客户确认可用 → 结清”的全栈系统；并新增**独立的宽带移机业务模型**：同一客户把家庭宽带搬到新址，需安排工勘、取得通道许可、完成装机测试，再交给客户确认切换与旧设备回收，**不能只修改账户地址**。

**所有客户、证件、号码、ICCID/IMSI、套餐、身份结果、网络回执，以及旧址/新址楼宇、孔位、端口、通道授权，均为虚构**，由项目内置适配器与虚构资源库模拟，不接触任何真实通信账户，也不依赖真实地图或运营商网络。

技术栈：React 18 + TypeScript + Vite、FastAPI + SQLAlchemy 2 + PostgreSQL 18；自带模拟时钟与网络/制卡适配器；宽带移机与号卡换卡共用同一模拟钟。

---

## 1. 一键启动（Docker Compose）

```bash
docker compose up --build
```

- PostgreSQL 18：compose 网络内 `db:5432`，宿主映射 `127.0.0.1:5433`（避开本机 5432），库/用户/密码均为 `ccdev`
- 应用与前端：<http://localhost:8000>（FastAPI 直接托管 `frontend/dist`）
- 首次启动自动建表并写入虚构数据
- 接口文档（附加项，全栈项目不强制）：Swagger UI <http://localhost:8000/docs>，OpenAPI <http://localhost:8000/openapi.json>

> 说明：本交付工作容器内没有 `docker` 可执行文件，因此 Compose/Dockerfile 已按规范编写并通过 YAML 解析校验，但**镜像构建未在本工作区实际执行**；下列“本地验证”全部使用预装运行时真实执行通过。

---

## 2. 本地开发启动（已在交付环境真实验证）

环境已预装：Python 3.12.10、Node 22.14.0、PostgreSQL 18.1（127.0.0.1:5432，库/用户/密码 `ccdev`）。

### 2.1 启动后端

```bash
cd backend
/opt/python-3.12/bin/python3 -m venv .venv
.venv/bin/pip install -r requirements.txt \
  -i https://pypi.tuna.tsinghua.edu.cn/simple

# 默认 DATABASE_URL 已指向 postgresql+psycopg://ccdev:ccdev@127.0.0.1:5432/ccdev
# 自动化验证建议关闭“自动走钟”，改为脚本显式 tick：
SIM_AUTO_START=0 ALLOW_RESET=1 \
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

健康检查：<http://127.0.0.1:8000/api/health>

### 2.2 启动前端（二选一）

方式 A：Vite 开发服务器（热更新，`/api` 代理到 8000）

```bash
cd frontend
/opt/node-22/bin/npm install --registry=https://registry.npmmirror.com
/opt/node-22/bin/npm run dev
# 打开 http://localhost:5173
```

方式 B：构建后由后端统一托管（推荐演示，单端口）

```bash
cd frontend && /opt/node-22/bin/npm run build
# 产物在 frontend/dist，FastAPI 会自动挂载到 http://127.0.0.1:8000/
```

---

## 3. 测试账号（密码见下，均为虚构）

| 角色 | 账号 | 密码 | 能做什么 |
| --- | --- | --- | --- |
| 管理员 | `admin` | `admin123` | 全部界面与全部操作（推荐演示用） |
| 营业员（王岚） | `clerk01` | `test1234` | 受理、身份核验、分配/改分兼容卡；宽带工勘草稿、许可确认、施工确认、变更 |
| 网络办理员（陈工） | `net01` | `test1234` | 网络指令；宽带施工推进、验收测试、切换后回收/拆旧端口；推进模拟钟 |
| 客户 李明 | `13900001111` | `test1234` | 号码换卡；宽带迁址申请、确认切换（旧址线路 `BB-2026-0111`） |
| 客户 王芳 | `13900002222` | `test1234` | 宽带迁址申请（旧址线路 `BB-2026-0222`，可演示新址 C 的独立通道） |

另有 7 个虚构号码 `13900001111` ~ `13900007777`，开户证件号见验证脚本 `IDCARD` 或订单详情的“填入开户证件号”提示。登录页可一键填充账号，也可“重置虚构数据”。

---

## 4. 业务模型与关键规则（如何落到代码）

- **四类身份分离**：客户 `ss_customers`、号码 `ss_phone_numbers`、实体卡 `ss_sim_cards`、激活凭据 `ss_credentials` 各有独立 ID；订单 `ss_replace_orders` 只编排它们之间的关系。
- **唯一激活约束**：`ss_credentials` 上有 PostgreSQL **部分唯一索引** `ux_ss_credentials_one_active (number_id) WHERE status='active'`；服务层再对号码行 `SELECT … FOR UPDATE` 加锁。并发建单同样用号码行锁 + 在办单部分唯一索引 `ux_ss_orders_one_open_per_number` 双保险。
- **制卡完成 ≠ 激活**：准备配置成功只把新凭据置为 `prepared`（未激活就绪），只有启用回执成功才置 `active`。
- **配置继承**：准备时把当前已确认套餐、权限、账期日写入 `profile_snapshot`；已用流量/通话/权益计数与权益流水挂在号码/订阅上，**换卡不清零、不改账期**。准备期间若套餐变更获批（`plan_version+1`），快照变 stale，启用会被 `PROFILE_PLAN_STALE` 拒绝，必须 `refresh_profile` 后再启用。
- **两条办理时序**（模拟时长：准备 2 分钟、停旧 1 分钟、启新 1 分钟，总 4 分钟）：
  - `prepare_first`（旧卡在手的正常升级）：备 0–2、停 2–3、启 3–4；**预计中断 T+3~T+4**；准备失败时旧卡仍 active、零中断。
  - `stop_first`（旧卡不在手/先撤旧）：停 0–1、备 1–3、启 3–4；**预计中断 T+1~T+4**；若准备失败，客户已在中断中，需紧急改分卡重备，实际中断会拉长。
- **报失强制先挂失**：`reason=lost` 不允许 `prepare_first`，且没有成功的 `report_loss` 指令时，停旧/准备都会被 `LOSS_FIRST_REQUIRED` 拒绝。
- **指令四态 + 预计/实际时刻**：`ss_network_commands` 记录 `sent / succeeded / rejected / unknown`，分别保存预计完成时刻、适配器真实执行时刻、平台确认时刻；页面分“预计 vs 实际”展示。
- **停旧结果未知的纪律**：回执丢失时，适配器侧已成功但平台超时置 `unknown`，此时启用、改分/另开第二张卡都返回 409；只能对**原指令**发起 `query_command`，以适配器留底为准落地结果，中断起点按网络真实执行时刻追溯。
- **迟到/重复回执**：`ss_scheduled_receipts` 可编排未来回执；对已终态指令的重复/迟到成功回执只写 `ss_command_receipts`（`applied=false` + `ignore_reason`），不会复活旧凭据或产生第二个 active。
- **已启新不可一键回滚**：对已激活订单直接取消返回 `USE_CONTROLLED_EXCHANGE`；只能创建受控退换单，网络台停退新凭据（`returned`、卡 `quarantine`），**旧凭据保持 stopped 不恢复**，并留下营业重新发卡待办。
- **仍需办理的任务**：`ss_task_items` 在每个关键状态生成/完成/作废对应角色待办，四个界面与订单详情均可见。

---

## 4A. 宽带移机业务模型（独立表 `bb_*`，与换卡完全分离）

宽带移机不复用换卡表：旧址线路、新址楼宇、入户通道、孔位、端口、通道授权、勘察草稿、施工工单、装机测试、切换回执、设备回收都是 **`bb_` 前缀的独立模型**（`backend/app/models.py` 后半段、`services/broadband.py`、`routers/broadband.py`），全程虚构地址与资源。

**两条路径（示例数据，两路径均满足同一新址带宽、均有可取得的合法使用条件与同等验收目标）**

| 路径 | 做法 | 等待 | 费用 | 共享资源 | 需通知对象 | 许可 |
| --- | --- | --- | --- | --- | --- | --- |
| **P** | 复用已验收公共入户通道 | 30 分钟 | ¥200 | 占公共通道共享容量（与邻户共用孔位段） | 楼宇物业前台 / 公共通道维护组 / 同通道在服邻户 | 公共通道使用授权 |
| **Q** | 新建独立入户通道 | 120 分钟 | ¥600 | 不占公共共享容量，少受邻户施工牵连 | 楼宇物业工程部 / 消防·弱电备案窗口 | 物业许可 + 施工备案 |

页面 ⑤ 宽带迁址并排比较 **等待、施工范围、共享资源、需通知对象、费用**，据选择生成实际工单。

**落地纪律（逐条在代码与验证脚本中核对）**

- **草稿 ≠ 占用**：勘察草稿写 `bb_allocations.status=trial`，**不改任何 `bb_holes / bb_ports` 的 state**；页面“试排可用”只代表当下可穿通。
- **地址相同 ≠ 孔位/端口可用**：`path_definition()` 按新址逐条核对可用通道容量与每个孔位/端口状态；新址 C 的公共通道容量已满、候选端口 `P-C5-P-02` 被邻户占用，故 P 不可用，只能走 Q（出 P 草稿直接 422 `BB_PATH_UNAVAILABLE`）。
- **原子锁定完整路径**：施工确认时对整条路径的**全部孔位 + 全部端口** `SELECT … FOR UPDATE`，全或无；任一被占则抛 `RESOURCE_CONFLICT`，路由 `commit` 仅落“退回重排”的草稿/订单/待办状态、**不留下半条路径的 reserved**（未锁半条路径）。许可未齐返回 422 `BB_PERMITS_REQUIRED`。
- **不可穿通 → 保留已做工程 + 变更**：施工分段按模拟钟推进；某段不可穿通时该段 failed、之前 Done 的段保留并在 `stage_p2` 记录已做分钟；生成变更单（`bb_change_cases`），应用变更只追加后续、**不回写为从未开工**；已做资源置 `consumed` 保留。
- **测试失败不得停旧**：新线验收失败时旧址线路保持 `active` 且仍是 `is_primary` 计费主线路，新线 `test_failed` 且非主线路；保留重测待办。
- **新旧并存，仅确认那条计费**：测试通过后新旧线路并存（旧址仍 active/主线路、新线 `testing_ok`）；只有**客户确认切换**后新线才 `is_primary`，旧址 `stopped`，`billing_primary_line_no` 仅为新线。
- **旧设备/旧端口分别留待办，不自动释放**：切换后旧端口置 `pending_dismantle`，设备全部 `at_old_site`；分别生成 `bb_recover_equipment` 与 `bb_dismantle_port` 待办。少一件设备则置 `missing` 并留 `bb_equipment_shortfall`；只有收齐（或核销）且旧端口确认拆除才 `completed`。
- **重复切换回执幂等**：第二次到达的 cutover 回执写 `bb_receipts.applied=false / duplicate_cutover_receipt_ignored`，不复活旧址、不产生第二个主线路。
- **已施工取消保留工程**：取消已开工订单时工单置 cancelled 并备注已做分钟、资源置 `consumed`、费用按已发生工程按比例确认（如 Q 完成 30/120 分 → ¥150）；旧址线路保持 active/主线路。仅草稿阶段取消则费用 `waived`、trial 不占资源。
- **旧址服务真相**：订单详情 `service_truth` 始终显示 `old_line_status/is_primary`、`new_line_status/is_primary`、`billing_primary_line_no`、`old_port_state`、待收验设备数，核对“新旧实际服务”。

**关键 API**（前缀 `/api/broadband`，Swagger 可交互）：`POST /orders`、`GET /orders/{id}`、`GET /orders/{id}/compare`、`POST /orders/{id}/survey`、`POST /orders/{id}/permits/grant`、`POST /orders/{id}/confirm-construction`、`POST /orders/{id}/test`、`POST /orders/{id}/change/apply`、`POST /orders/{id}/cutover/confirm`、`POST /orders/{id}/cutover/repeat-receipt`、`POST /orders/{id}/recover-equipment`、`POST /orders/{id}/dismantle-port`、`POST /orders/{id}/cancel`、场景注入 `scenario/occupy-path-hole`、`scenario/release-holder`、`scenario/test-fail`、`scenario/block-step`、`GET /snapshot`。

---

## 5. 页面说明（对应题目四类界面 + 宽带迁址）

顶部右侧是**模拟时钟**：可 `+1 分 / +5 分`、开关“自动走钟”（默认每 2.5 真实秒推进 1 模拟分钟，可用 `SIM_TICK_REAL_MS` 调整）。所有“2 分钟/1 分钟”均为**模拟分钟**，用手动 tick 可瞬间、确定地走完流程。

1. **① 客户申请**：选号码、换卡原因、旧卡是否在手；两张时序卡片实时说明中断窗口与失败恢复差异；可勾选“停旧回执丢失”故障注入。提交后在同页订单卡完成证件核验、运行可用性探测、确认新卡可用、结清，并能看到“失败后找谁”的联系人。
2. **② 营业办理**：卡库存状态统计、全量虚构卡库（外形/制式/profile）、营业待办、受理队列；完成身份核验、分配卡、准备被拒后改分兼容卡。
3. **③ 网络任务**：网络待办、unknown/sent 指令计数、最近指令表、快捷 tick；在订单详情中下发挂失/准备/停旧/启新/查询原指令/刷新配置。
4. **④ 激活核验**：全局凭据台账（每号 active 数、stale 配置、套餐版本）、待确认订单的探测与客户确认、已结清/退换订单。
5. **⑤ 宽带迁址**：提交宽带移机申请（旧址线路 → 新址楼宇，要求带宽）；新址资源池（孔位/端口状态）；**P/Q 并排比较**（等待、费用、施工范围、共享容量、需通知对象、所需许可、试排原因）；工勘草稿 → 许可确认 → 施工确认（原子锁定完整路径，冲突退回重排）→ 施工分段进度 → 验收测试（失败旧址不停）→ 客户确认切换 → 旧设备回收/旧端口拆除；以及施工变更、费用候选/确认、待办、切换回执（含重复幂等）与场景注入按钮。

订单详情是核心：分钟轴（预计中断描边格 + 实际中断红色格）、预计/实际时刻对照、全部指令四态、回执流水（含忽略原因）、任务清单、卡与配置快照、结算与受控退换、场景注入按钮。

---

## 6. 自动化验证（推荐核对方式）

### 6.1 80 项端到端断言（覆盖题目要求的五个验证点）

先按 2.1 启动后端（建议带 `SIM_AUTO_START=0`），然后：

```bash
# 在仓库根目录，使用后端 venv（已含 httpx、psycopg）
backend/.venv/bin/python scripts/verify_scenarios.py
# 可选环境变量：
#   VERIFY_BASE_URL=http://127.0.0.1:8000
#   VERIFY_PG_DSN="host=127.0.0.1 port=5432 dbname=ccdev user=ccdev password=ccdev"
```

脚本先调 `/api/test/reset` 重建数据，可重复执行；通过 HTTP 黑盒驱动 + psycopg 直查数据库约束。结束时应输出：

```
ALL SCENARIO CHECKS PASSED：80 项断言全部通过
```

场景与核对点对照：

| 脚本段落 | 构造的场景 | 实际核对内容 |
| --- | --- | --- |
| 场景 1 | 8 个请求**同时**给 `13900001111` 换卡 | 恰好 1 个 200、其余 7 个 409 `ORDER_IN_PROGRESS`；先准备路径预计/实际中断均为 T+3~T+4；办结后每号恰 1 个 active 且为新凭据；旧凭据 stopped、旧卡 retired；配置继承 PLAN_5G_199 与权限；用量/账期不变；无遗留待办 |
| 场景 2 | 给 Mate70-X 分配 `K0001`（legacy_v1） | 准备指令 `rejected/PROFILE_INCOMPATIBLE`、订单 `prepare_failed`；旧凭据仍 active、零中断；出现 `reassign_card` 待办；K0001 释放回库；改分 K0003 后成功办结 |
| 场景 3 | 准备中批准套餐升 299 档 | plan_version 1→2 而账期/用量不变；准备完成快照 v1 且 stale；启新被 `PROFILE_PLAN_STALE` 拒；`refresh_profile` 后快照变为 PLAN_5G_299 且含“机场贵宾厅”；再启用成功，权益数据仍不变 |
| 场景 4 | 停旧指令注入 `lose_response` | 到期适配器真实成功但平台仍 `sent`，再 tick 变 `unknown/stop_old_unknown`；启用 409、改分卡 409 `STOP_UNKNOWN_QUERY_FIRST`；查询原指令后才落地 succeeded；中断起点追溯为网络真实执行 T+1；因 unknown+查询+重备，实际中断 T+1~T+6 |
| 场景 5 | 编排旧启用指令的 6 分钟后**重复迟到回执** | 回执留痕 `applied=false / duplicate_late_receipt_ignored`；active 仍唯一且为新凭据，旧凭据仍 stopped；已启新直接回滚 409 `USE_CONTROLLED_EXCHANGE`；受控退换后新凭据 returned、新卡 quarantine、旧凭据仍不恢复，并保留 `exchange_reissue` 待办 |
| 场景 6 | 客户报失 `13900006666` | 报失选 prepare_first 被 422 拒；未挂失先停旧被 422 拒；挂失→停旧→备→启名义窗口精确为 T+1~T+4；旧凭据 `loss_blocked`；结算 20 元 |
| 场景 7 | 先停旧路径再遇准备不兼容 | T+1 已实际中断且失败时无中断终点；改分后状态正确恢复为 `old_stopped`（不要求重新停旧）；重试成功，实际终点 T+6 |
| DB 级 | 直连 PG 插入第二个 active 凭据 | 触发 `UniqueViolation`，证明部分唯一索引是最终防线；卡库存总数守恒 20、reserved=0、retired=7、in_use=6、quarantine=1、in_stock=6 |

### 6.2 宽带移机 79 项端到端断言

```bash
# 同一后端，另开终端：
backend/.venv/bin/python scripts/verify_broadband.py
```

脚本先调 `/api/test/reset` 重建数据，可重复执行；通过 `/api/broadband/*` 黑盒驱动 + psycopg 直查数据库约束。结束时应输出：

```
ALL BROADBAND CHECKS PASSED：79 项断言全部通过
```

| 脚本段落 | 构造的场景 | 实际核对内容 |
| --- | --- | --- |
| 种子 | 新旧址资源 | 旧址线路 active/主线路；新址 B P 候选孔位初始空闲；新址 C 公共已满且候选端口被邻户占用（同址≠端口可用） |
| 场景 0 | 仅草稿阶段取消 | 费用 `waived` 0；trial 不占用，Q 候选孔位/端口仍 free |
| 场景 1 | 新址 B 比较 P/Q + P 草稿 | P 30 分/¥200、Q 120 分/¥600；共享 vs 独立；通知对象；许可数 1 vs 2；草稿不占端口、allocation=trial |
| 场景 2 | P 孔位试排后被占 | 施工确认 409 `RESOURCE_CONFLICT` 且指明 `H-B3-P-01`；订单退回 `resource_conflict`；未占孔位/端口仍 free、被占孔位仍属维护单、无 LOCKED allocation（未锁半条路径） |
| 场景 3 | 维护释放后重排 P | 草稿不冲突；施工确认原子锁定 3 孔位/2 端口同时 reserved；费用 200→confirmed；30 分钟装机 `installed_ready`，全部分段 done |
| 场景 4 | 新线测试失败再重测 | 失败时旧址 active/主线路、新线 test_failed 非主线路、留重测待办；重测通过 `test_passed` 时旧址仍是主线路、新线 testing_ok 非主线路（并存） |
| 场景 5 | 确认切换 + 重复回执 + 回收 | 切换后新线主线路、旧址 stopped、旧端口 pending_dismantle、设备仍在旧址、旧设备/旧端口分别留待办；重复回执仅 1 条入账 + applied=false 留痕、无第二个主线路；少 1 件留缺件待办；补收+拆端口后 completed |
| 场景 6 | 施工不可穿通 | vertical 段 failed、前段 done 保留、`stage_p2`=30；变更单 requested 记录 30 分；应用变更工单仍 blocked、资源 consumed；取消按 30/120 计 ¥150，旧址仍 active/主线路 |
| 场景 7 | 新址 C 公共已满 | P 不可用、出 P 草稿 422 `BB_PATH_UNAVAILABLE`；Q 草稿成功、两许可、未齐时 422 `BB_PERMITS_REQUIRED`；齐后 Q 120 分/¥600 施工确认成功 |
| 场景 8 | 取消已施工订单 | 已完成 30 分保留（取消备注）、旧址仍 active/主线路、已施工资源 consumed、费用 confirmed ¥150、留 `bb_recover_partial` 待办 |
| DB 级 | 主线路/回执/资源不变量 | 同一客户 active 主线路恰 1 条；cutover 入账=1 且有忽略重复；每个被占孔位唯一持有单号 |

### 6.3 UI 渲染冒烟（可选）

```bash
cd frontend
/opt/node-22/bin/npm install --registry=https://registry.npmmirror.com
/opt/node-22/bin/npm install -D jsdom --cache /tmp/npm-cache  # 如尚未安装
npm run smoke:ui    # 需后端已在 :8000（重置数据后请先建一张换卡单，否则订单详情无内容）
```

用 jsdom 真实挂载整个 React 应用、注入 admin 登录态并切换五个页签（含 ⑤ 宽带迁址），断言关键区块与订单详情均渲染，输出 `UI_SMOKE_OK`。

---

## 7. 本工作区实际执行过的验证结论

以下均为本交付过程中**真实执行**的结果（非推断）：

- `backend/.venv` 按 `requirements.txt` 安装成功；`reset_and_seed()` 建表（含 `bb_*` 独立宽带表与部分唯一索引）、写入 7 客户/号码/在用凭据、20 张卡及虚构新旧址资源成功。
- uvicorn 多次启动成功，`GET /api/health` 200；`/docs` 200；`/openapi.json` 200（含全部 `/api` 与 `/api/broadband` 路径）。
- `scripts/verify_scenarios.py`（号卡）对运行中的 uvicorn + 预装 PostgreSQL 18 反复执行，最终结果：**`ALL SCENARIO CHECKS PASSED：80 项断言全部通过`，退出码 0**（脚本会先 reset，可重复）。
- `scripts/verify_broadband.py`（宽带移机）反复执行，最终结果：**`ALL BROADBAND CHECKS PASSED：79 项断言全部通过`，退出码 0**（覆盖 P 孔位试排后被占、P/Q 比较、施工确认无半锁、不可穿通变更、测试失败旧址不停、确认切换、设备少一件、重复切换回执、已施工取消保留工程等题目要求的演示点）。
- 两个脚本在同一后端进程上先后执行互不干扰（宽带脚本先 reset，号卡脚本再 reset，均通过）。
- 前端 `npm run build`（`tsc --noEmit && vite build`）**通过**，产物约 207 KB JS / 9.4 KB CSS；FastAPI 托管后 `GET /` 与 `/assets/*.js` 均 200。
- `npm run smoke:ui`（jsdom 挂载真实 App）**通过**：客户申请、订单详情（时间线/指令/回执/任务）、营业办理、网络任务、激活核验、**宽带迁址**全部渲染，`UI_SMOKE_OK`，未捕获致命运行时错误；另单独挂载 `BbOrderDetail`（施工不可穿通态）亦渲染正常。
- `docker-compose.yml` 通过 YAML 解析校验；但本容器无 docker CLI，**未实际执行镜像构建/Compose 启动**，该路径需在装有 Docker 的环境用第 1 节命令做最终确认。

---

## 8. 目录结构

```
.
├── Dockerfile                 # 多阶段：node 构建前端 -> python 运行并托管 dist
├── docker-compose.yml         # db(postgres:18) + app
├── scripts/
│   ├── verify_scenarios.py    # 80 项号卡端到端断言（五场景 + 挂失/恢复/DB 约束）
│   └── verify_broadband.py    # 79 项宽带移机端到端断言（P/Q/P 冲突/变更/测试/切换/回收/取消/回执）
├── backend/
│   ├── requirements.txt
│   └── app/
│       ├── main.py            # FastAPI、异常处理、自动 tick、静态托管
│       ├── config.py db.py models.py enums.py schemas.py seed.py
│       ├── serializers.py     # 含 bb_* 序列化与 service_truth
│       ├── routers/
│       │   ├── api.py         # 号卡全部 /api 路由
│       │   └── broadband.py   # 宽带 /api/broadband 路由
│       └── services/
│           ├── auth.py clock.py tasks.py commands.py
│           ├── effects.py     # 回执落地的状态机副作用
│           ├── simulator.py   # 虚构适配器 + tick/unknown/迟到回执 + 宽带施工推进
│           ├── workflow.py    # 号卡：申请/核验/分卡/动作守卫/确认结清/退换
│           ├── scenarios.py   # 号卡：套餐变更、迟到回执编排
│           └── broadband.py   # 宽带移机：路径定义/比较/工勘/许可/原子锁定/施工/变更/测试/切换/回收
└── frontend/
    ├── vite.config.ts         # dev /api -> 127.0.0.1:8000
    └── src/
        ├── App.tsx api.ts labels.ts ui.tsx styles.css
        ├── components/OrderDetail.tsx OrderBrowser.tsx BbOrderDetail.tsx
        └── pages/Login/Customer/Clerk/Network/Activation/Broadband
```
