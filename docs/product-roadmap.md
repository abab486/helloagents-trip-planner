# 产品化与上线计划（v3 · 中文提交 · 每天 6 小时）

> 取代 v2 的 14 天版本。v3 的变化：可投入时间翻倍、上线前补齐 critic/天气/前端、上线后追加知识检索与多轮改行程。
>
> **约束**：每天 6 小时；实现与测试由 Agent 完成，你每天花 30–45 分钟评审代码与数据。
>
> **验收标准**：D14 有一个公网可访问、可生成、可保存、可分享、可导出、超预算会自动重排、天气来自真实预报的站点；D19 补上景点知识检索与自然语言改行程。

---

## 0. 一页摘要

| 项 | 内容 |
|---|---|
| 周期 | 2026-12-03（周三）→ 2026-12-20（周六），18 个工作日 × 6 小时 ≈ 108 小时 |
| 里程碑 | **M1 · D5**：可分享（保存 + 只读链接 + 我的行程）<br>**M2 · D14**：已上线（HTTPS + 限流 + 监控 + 回滚）<br>**M3 · D19**：v1.1（知识检索 + 自然语言改行程） |
| 分支 | `feat/product-v1`；**提交信息用中文**；推送由你执行，我只在本地提交 |
| 每天结束 | `pytest` 全绿 + `vue-tsc --noEmit` 通过 + `docs/sprint-v1/DNN.md` |
| 你的动作 | 每天 30–45 分钟：读 `DNN.md` → 看 diff → 跑验收命令（可选）→ 回「继续 / 改 X」 |

**当前进度**：D0 staging 已通（真实生成 200、缓存与限流验证过）；D1 数据校准完成（26/40 条，报告在 `backend/app/data/zhenjiang/_amap_diff.md`）。
**当前基线**：`pytest` 126 条全绿；本机 MySQL 8.0.44 可用；高德 Web 服务 Key 已验证（POI + 天气都通）；本机无 Docker，构建在 VM 容器内验证。

---

## 1. 相对 v2 的改动（已与你确认）

| # | 改动 | 理由 |
|---|---|---|
| 1 | 上线节奏：**先上线再迭代** | 简历上早点有可点开的链接；RAG/多轮属于 v1.1 |
| 2 | 预算重排拆成 **两个节点**：`budget_repair`（代码）+ `critic`（LLM） | repair 必须确定性、可解释；critic 负责「方案好不好」，是你想要的多 Agent 编排 |
| 3 | 天气从「不做」改为 **D10 做真实的** | 高德 `/v3/weather/weatherInfo` 已实测可用（4 天预报 + reporttime），不需要新依赖 |
| 4 | 知识卡从 12 张扩到 **50–70 张 + BM25 检索**（D15–D17） | 12 张叫「卡片展示」，60 张才配叫检索；不引向量库 |
| 5 | 新增 **自然语言单点改行程**（D18–D19，patch DSL） | 这是「上下文管理」最诚实的落点：LLM 只出 patch，代码执行 |
| 6 | **旧链路全删**（D3），`/api/poi/photo` 迁到 `v1` | 你的决定（12-02 改回）：删干净。配图接口迁成 `GET /api/v1/pois/{id}/photo`，前端只改一个 URL |
| 7 | 前端视觉重做放在 **D11–D12**（上线前最后一步） | 按你的要求：功能齐了再统一美化 |
| 8 | 提交信息改**中文**，推送你自己做 | 按你的要求 |

---

## 2. 旧链路删除清单（已决定全删，D3 执行）

旧链路是**一个封闭子图**，只有三个旧路由能到达它，与 v1 链路零交集：

```
api/main.py
├── api/routes/trip.py  → agents/trip_planner_agent → services/context_builder
│                                                    → services/budget_calculator → services/price_normalizer
│                                                                                 → db/repository → db/pool
│                                                    → services/llm_service → hello_agents
├── api/routes/poi.py   → services/amap_service → hello_agents(MCPTool)
│                       → services/unsplash_service
└── api/routes/map.py   → services/amap_service
```

**删除范围**（文件全删，不注释掉）：

- 路由：`api/routes/trip.py`、`api/routes/poi.py`、`api/routes/map.py`
- Agent/服务：`agents/trip_planner_agent.py`、`services/context_builder.py`、`services/budget_calculator.py`、`services/price_normalizer.py`、`services/llm_service.py`、`services/amap_service.py`
- 模型：`models/schemas.py`、`models/budget.py`、`models/mini.py`
- 旧价格库：`db/repository.py`、`db/pool.py`、`db/init_db.py`、`db/schema.sql`
- 测试：`test_plan_trip_parallel.py`、`test_budget_calculator.py`、`test_price_normalizer.py`、`test_repository_db.py`（约 30 条）

**保留并迁移**：

- `/api/poi/photo` 前端在用（`Result.vue` 景点配图）→ 迁成 `GET /api/v1/pois/{id}/photo`，只留 `services/unsplash_service.py`（2.4k，无重依赖）
- `data/validate_zhenjiang.py`、`data/loader.py`、`dag/*`、`infra/*`、`llm/client.py` 全部保留（都在 v1 链路上）

**连带收益**：

| 项 | 变化 |
|---|---|
| 依赖 | `requirements.txt` 去掉 `hello-agents`、`fastmcp`、`uv`、`huggingface_hub` |
| 镜像构建 | 约 6 分钟 → 2 分钟内（VM 上实测对比后记录） |
| 「假 MCP」 | 一并消失，简历里不再有说错的风险 |
| 测试数 | 126 → 约 96（删掉的是旧链路测试，D4 起重新增长） |

**连带改动**：`api/main.py` 路由注册、`docker-compose.yml` 的 mysql init 挂载（D4 改指向 `schema_app.sql`）、`README` 旧链路描述、`frontend/src/views/Result.vue` 的配图 URL。

**回退**：整个过程按文件分 2–3 个提交，出问题 `git revert` 即可，不需要记清单。


---

## 3. 三个概念的准确含义（别在面试里说错）

**「持久化」不等于账号**（D4–D5）：

- 给的是：匿名 cookie 身份 → 保存后关掉浏览器、隔几天回来，`/me` 里还能看到这份行程。
- 给不了：换设备、换浏览器、无痕窗口、清了 cookie 就找不回来。
- 兜底：分享链接是真正持久的东西（任何人凭链接都能看），账号是便利。
- 这就是「不做完整注册」的代价，也是它当时被砍掉的原因。

**`budget_repair` 不是 Agent**（D7）：

- 它是**代码节点**，纯函数：酒店降档 → 同区换便宜餐厅 → 去非 must_see 景点 → 仍超就返回差额。
- 不调 LLM，因此可复现、可测试、零 token、不增加延迟。

**`critic` 才是 LLM 节点**（D8）：

- 只输出结构化 issues（`severity` / `target` / `reason` / `suggestion`），**不重写方案**。
- 由代码判断：`over_budget` 或存在 warning → 跑 critic → critic 说「需要重排」→ 触发第二 pass → 最多两轮。
- 收益必须被评测证明；如果 15 条 case 显示没有提升，就默认关闭并在文档里写清楚（诚实比好看重要）。

---

## 4. 排期总览

| 天 | 日期 | 主题 | 关键产出 | 里程碑 |
|---|---|---|---|---|
| D2 | 12-03 三 | 数据收尾 | 14 行换成真实 POI + 质量门 | |
| D3 | 12-04 四 | 旧链路全删 + 住宿口径 | ✅ 已完成 12-02：22 文件删除、镜像 675→350MB、构建 358→122s | |
| D4 | 12-05 五 | 持久化 | ✅ 已完成 12-02：trip 表 + TripStore + 匿名身份 + 我的行程 4 个接口，144 测试 | |
| D5 | 12-06 六 | 身份 + 分享 | ✅ 代码完成 12-04：令牌/公开读取/只读页/撤销，152 测试；staging 浏览器复验待 VM 开机 | **M1** |
| D6 | 12-07 日 | 导出 | ✅ 完成 12-05：ICS（75 字节折行/时区/跨夜酒店）+ CSV（BOM/CRLF/汇总）+ 打印视图，测试 170 | |
| D7 | 12-08 一 | 预算修复节点 | ✅ 完成 12-05：确定性三级降档 + gap 如实回报，测试 189 | |
| D8 | 12-09 二 | critic 节点 | 二次规划条件边 + 对比评测 | |
| D9 | 12-10 三 | 人话提示 + 费用来源 | `advice.py` + 来源徽标 | |
| D10 | 12-11 四 | 真实天气 | AMap 预报进排期 + 降级 + 评测快照 | |
| D11 | 12-12 五 | 前端视觉重做 | 设计系统 + 三个页面 | |
| D12 | 12-13 六 | 移动端与打磨 | 375px 走查 + 空态/错误态 + Sentry | |
| D13 | 12-14 日 | 上线包 | compose/资源/监控 + staging 全量验收 | |
| D14 | 12-15 一 | 上线 | 域名 + HTTPS + 限流 + 回滚演练 | **M2** |
| D15 | 12-16 二 | 知识卡扩充 | 50–70 张带来源的卡片 | |
| D16 | 12-17 三 | 知识检索 | BM25 + `/v1/knowledge` + 测试 | |
| D17 | 12-18 四 | 卡片 UI | 点景点开抽屉 + 相关推荐 | |
| D18 | 12-19 五 | 自然语言改行程 | patch DSL + 应用器 + 校验 | |
| D19 | 12-20 六 | 改行程收尾 | 前端交互 + 评测 + 文档 | **M3** |

> 周末不休息的前提下。想休就把后面的往后挪，**M1 和 M2 的间隔至少保留 8 天**，别压缩 D7–D10 的评测工作。

---

## 5. 每日详细计划

### D2 · 12-03 三 · 数据收尾：把占位和查无此店的条目换成真东西 〔6h〕

**交付物**
- 14 行替换：10 条占位（H007/H008/H010 + R006–R012）+ 4 家高德查无此店（H002/H005/H006/H009）
- 价格口径统一：餐厅 `avg_price` 用高德 `biz_ext.cost`（人均）；酒店保留参考价并写清来源与核实日
- `open_hours` 从高德 `opentime2` 落库（酒店/餐厅该字段一直空着）
- 质量门（失败即 `pytest` 红）：名称或备注含「示例」→ 失败；`source_url` 不是具体条目页 → 失败
- `manifest.json` 升到 `2026-12-03`，去掉「待替换」的旧承诺

**我会做**：按 8 个必去景点的分布挑 POI，避免「酒店在句容、行程在市区」；替换后跑一次规则规划器，确认总额与每日安排仍合理。

**验收**：`pytest` 全绿；`grep -r "示例" backend/app/data/zhenjiang/*.csv` 无输出。

**你评审**：替换后的名字是否都真实存在、价格是否离谱（最需要你的本地常识）。

---

### D3 · 12-04 四 · 旧链路全删 + 住宿口径修复 〔6h〕

**交付物**
- 按第 2 节的清单删除旧路由 / 旧 service / 旧 model / 旧价格库 + 4 个旧测试
- 新增 `GET /api/v1/pois/{id}/photo`（承接 Unsplash 配图，前端 `Result.vue` 只改一个 URL）
- `requirements.txt` 去掉 `hello-agents`、`fastmcp`、`uv`、`huggingface_hub`；VM 上重建镜像并记录构建耗时（预期 6 分钟 → 2 分钟内）
- `DayPlanDraft.hotel_id` 改可空；夜晚数改 `max(days-1, 0)`；新增 blocking `HOTEL_REQUIRED_FOR_NIGHTS`
- Planner prompt 说明「1 天行程不必订酒店」；`render_trip` / 前端 / eval 期望同步

**验收**：`pytest` 全绿（条数下降是预期的，约 96）；`/docs` 只剩 v1 接口；VM 重建后 `/health` 正常、配图能出、1 天行程总额下降且无酒店行。

**你评审**：删完的 `/docs` 接口列表是否清爽；1 天行程「不订酒店」是否符合你的产品预期。

---

### D4 · 12-05 五 · 持久化：表结构与存储层 〔6h〕

**交付物**
- `backend/app/db/schema_app.sql`：`trip` 表（`trip_id` PK、`owner_uid`、`share_token` unique、`request_json`/`facts_json`/`plan_json`/`result_json`、`data_version`、`created_at`、`updated_at`、`deleted_at`）
- `backend/app/db/trip_store.py`：`TripStore` 协议 + `MemoryTripStore`（测试用）+ `MySQLTripStore`（pymysql，不引 ORM）
- `GET /api/v1/me/trips`、`DELETE /api/v1/trips/{id}`（软删）
- compose 的 mysql init 改挂 `schema_app.sql`；契约测试跑两遍（memory 必跑，mysql 由环境变量开关）

**你评审**：为什么存 JSON 快照而不是拆表（导出/重算要「原计划那版数据」，拆表会漂移）；软删是否够。

---

### D5 · 12-06 六 · 匿名身份 + 保存 + 只读分享页 〔6h〕**M1**

**交付物**
- HMAC 签名的 `uid` cookie（`httpOnly` / `SameSite=Lax` / 180 天 / 无密码无邮箱）
- `POST /api/v1/trips/{id}/save`、`GET /api/v1/trips/{id}`（owner 或 share token）
- `share_token`（32 位随机、可重置）；前端 `/t/{id}?token=` 复用结果页的 `readonly` 模式：隐藏 trace/编辑/保存，保留导出
- 分享视图裁掉 `free_text_input`（可能含「带爸妈」这类个人信息）与内部 trace；`<meta name="robots" content="noindex">`
- 越权测试：猜 id、改 cookie、过期快照保存

**验收（M1）**：保存 → 复制链接 → 无痕窗口打开 → 完整行程可见 → 能导出 → 无编辑按钮。

**你评审**：陌生人拿到链接能不能照着走；有没有内部字段漏出。

---

### D6 · 12-07 日 · 导出 ICS / CSV / 打印视图 〔6h〕

**交付物**
- `services/export_ics.py`：按**字节**折行（不在 UTF-8 多字节中间切）、`TZID=Asia/Shanghai` + 固定 VTIMEZONE、`UID={trip_id}-{date}-{i}`、一日游不生成酒店事件
- `services/export_csv.py`：`utf-8-sig` BOM + CRLF + 末尾汇总/预算上限/超支行
- `GET /v1/trips/{id}/export.ics|.csv`，`filename*=utf-8''...`
- 打印视图 `@media print`（现有截图式 PDF 保留作兜底）

**你评审**：把 `.ics` 导进手机日历看时间对不对（唯一无法靠单测证明的部分）。

---

### D7 · 12-08 一 · 预算修复节点（代码）〔6h〕

**交付物**
- `services/budget_repair.py`：四级降档（酒店档位 → 同区便宜餐厅 → 去非 must_see → 返回差额），纯函数 + 修复日志
- DAG 加节点：`budget → budget_repair → critique`；Trace 记录每步省了多少
- `POST /v1/trips` 新增 `budget_repair: bool = true`；响应加 `repair: {applied, steps[], before, after, gap}`
- 结果页：超预算横幅改成「已从 1020 压到 780 元」+ 明细可展开；压不下去给差额与两个选项（只跳回表单，不自动改）

**验收**：800 内、300 压不下去、must_see 不被删、修复后预算恒等仍成立；eval 增加「重排后达标率」。

**你评审**：降档顺序是否可接受；极端案例会不会压出「省内但体验崩了」的方案。

---

### D8 · 12-09 二 · critic 节点（LLM）+ 二次规划 〔6h〕

**交付物**
- `agents/critic.py`：输入 `plan + facts + request + budget + 上一步修复记录`，输出严格 JSON（`needs_replan`、`issues[]`）
- 图变成：`plan → validate → budget → budget_repair → critique →[条件] plan_v2 → validate → budget → render`，最多两 pass
- 触发条件由代码判断（`over_budget>0` 或存在 warning），并受 `CRITIC_ENABLED` / `CRITIC_MAX_PASSES` 控制
- Trace 记录两遍 pass 的节点与耗时；评测跑「有/无 critic」对比（must-see 覆盖、偏好匹配、token、P50）

**你评审**：对比表——如果 critic 没有带来可测量的提升，我们默认关闭并写进文档，而不是留着装样子。

---

### D9 · 12-10 三 · 人话风险提示 + 费用来源 〔6h〕

**交付物**
- `services/advice.py`：`ValidationIssue` → 用户话术（严重度排序、合并重复、最多 3 条）
- 跨区/距离提示：用 D1 校准后的坐标算每日跨度（haversine + 区县），产出「第 2 天跨 3 个区，路上约 90 分钟」
- `BudgetPanel` 每条费用加来源徽标（高德条目 / CSV / 规则默认）+ tooltip 说明口径
- 话术映射用快照测试，防止文案无声漂移

**你评审**：话术准不准、有没有过度承诺（「90 分钟」怎么算要在 tooltip 里写清）。

---

### D10 · 12-11 四 · 真实天气写进排期 〔6h〕

**交付物**
- `services/weather.py`：调高德 `/v3/weather/weatherInfo`（已验证：4 天预报 + `reporttime`），带缓存与超时
- 策略：出行日在预报窗口内 → 用真实预报；超出窗口 → 明确「暂无预报」，**不编造、不回退假数据**
- `WeatherFact` 增加 `report_time`、`source=amap`；校验器把「假天气」相关逻辑摘掉
- 排期建议：雨天优先 `indoor=1` 的景点；结果页显示「预报更新于 12-11 11:04」
- 评测：把天气快照进 case，保证可复现（否则每次跑结果都不一样）

**文案已定（12-02）**：出行日超出预报窗口时显示「**暂无预报**」，不编造、不回退假数据，也不假装成气候预测；UI 加一行说明「高德预报仅覆盖未来 4 天，出发前 3 天再来查看」。

**为什么不用付费延长预报**（你问过，结论：高德付费解决不了）

- 高德天气 API 的预报**固定 4 天**，这是产品能力上限；付费买到的是**配额与商用授权**（免费 5000 次/月，超出后按次购买），不是更长的预报。
- 要 7–30 天预报只能换源：和风天气支持最多 30 天逐日，按量计费（约 0.01 元/次，参考价 665 元/月档），不提供免费额度；心知、彩云类似。
- 但**更长的预报不等于更可信**：3 天内准确率尚可，7 天明显衰减，10 天以上接近气候概率。旅行规划常提前 1–4 周，买 15 天等于买「更长的假精度」，和「可信」定位冲突。
- 因此**不做双源、不做长预报**：窗口内真预报 + 窗口外「暂无预报」。

**你评审**：拿一个 3 天内的日期和一个 10 天后的日期各生成一次，确认「真预报」和「暂无预报」两种状态都对，且雨天的室内替换确实生效。

---

### D11 · 12-12 五 · 前端视觉重做 〔6h〕

**交付物**
- 设计系统：颜色/字号/间距/圆角统一到 `styles/tokens.css`，去掉零散内联样式
- 三个页面：首页（输入）、结果页（时间线 + 预算 + 地图 + trace 折叠）、分享页（只读、更适合截图转发）
- 关键信息层级：日期 → 景点 → 预算 → 风险提示；Trace 默认收起

**你评审**：给 1–2 个你喜欢的参考（网站/截图），我按那个方向调；否则我按「旅行杂志 + 克制留白」做。

---

### D12 · 12-13 六 · 移动端与打磨 〔6h〕

**交付物**
- 375px 走查（首页/结果/分享）；触控目标 ≥ 44px；地图懒加载
- 空态/错误态文案（LLM 超时、限流、数据缺失）
- Sentry 接线（后端 + 前端，DSN 为空则 no-op，过滤 `free_text_input`）
- 记住上次表单（localStorage）+ 打包清单（拉伸项）

**你评审**：手机上自己刷一遍生成 → 保存 → 分享。

---

### D13 · 12-14 日 · 上线包与全量验收 〔6h〕

**交付物**
- `docker-compose.yml` 生产参数（端口、`PUBLIC_BASE_URL`、`SITE_ACCESS_CODE` 可选）
- `.env.production.example`；`scripts/smoke.py`（健康 → 生成 → 保存 → 分享 → 导出 → 限流 六连测）
- `scripts/staging_check.sh --full` 在 staging 全绿；产物里搜不到 `LLM_API_KEY`/`AMAP_API_KEY`
- 打 `release-20261214` 镜像 tag；`docs/runbook.md`（部署/回滚/常见故障）

**你评审**：`.env.production.example` 是否漏项；smoke 断言能不能挡住「表面 200、内容错」。

---

### D14 · 12-15 一 · 上线 〔6h〕**M2**

**交付物**
- 生产 `up -d`（用 D13 的 release 镜像）；Caddy 或 Cloudflare Tunnel 出 HTTPS
- 公网实测：连续请求 429、伪造 `X-Forwarded-For` 不能绕过、`/health` 显示 `cache=redis`
- 分享链接 / ICS / CSV 在公网可用；回滚演练（切上一个 tag）
- README 更新：真实链接、截图、**Limitations 写清**（单城、参考价、预报仅 4 天、一日游不含住宿）
- 接 UptimeRobot；上线后 24h 观察清单

**你评审**：在公网真的生成一次（这一步只能你点）。

---

### D15 · 12-16 二 · 知识卡扩充到 50–70 张 〔6h〕

**交付物**
- `knowledge_cards.csv` 从 12 张扩到 50–70 张：每个必去景点 3–4 张（历史 / 美食 / 诗词 / 实用贴士）
- 每条都要 `source_url` + `last_verified`；不确定的宁可不写
- 新增 `attraction_id` 之外的主题标签（用于检索与相关推荐）
- 数据质量门：`attraction_id` 必须存在；`content` 长度下限；来源必须是具体条目页

**你评审**：抽 5 张看内容是否准确、有没有编造（这是全项目最容易被挑错的地方）。

---

### D16 · 12-17 三 · 知识检索（BM25）+ 接口 〔6h〕

**交付物**
- `services/knowledge.py`：纯 Python BM25（中文按字 + 二元组切分，不引分词库、不引向量库）
- `GET /api/v1/pois/{id}/cards`（该景点的卡 + 相关景点推荐）
- `GET /api/v1/knowledge/search?q=`（关键词检索，返回 top-k + 来源）
- 测试：排序合理性（关键词命中排前面）、空结果、越界 id
- 说明写清：这是**词法检索**，不是向量检索，也不叫 RAG——面试时说清比说大更值钱

**你评审**：拿几个真实问题（「金山寺有什么典故」「镇江吃什么」）试检索质量。

---

### D17 · 12-18 四 · 景点卡片 UI 〔6h〕

**交付物**
- 结果页点击景点 → 右侧抽屉：卡片列表（主题、正文、来源链接）+「附近还有」推荐
- 分享页同样可看（只读）
- 加载态与失败降级（检索挂了不影响行程展示）

**你评审**：在手机上点几个景点，看信息是否真的有用、会不会挡视线。

---

### D18 · 12-19 五 · 自然语言单点改行程（后端）〔6h〕

**交付物**
- `PlanPatch` 模型：`replace_attraction` / `remove_attraction` / `add_attraction` / `change_hotel` / `cheaper_hotel` / `change_restaurant` / `change_pace`
- `agents/patcher.py`：LLM 只输出 patch（严格 JSON），代码应用到 `PlanDraft` → 重新 `validate` → 不合法则 `budget_repair` 一次 → 仍不合法返回原因
- `POST /api/v1/trips/{id}/messages`：存消息 + 应用 patch + 返回新结果与「改了什么」摘要
- 会话存储：`trip_message` 表（或复用 trip 的 JSON），只带最近 N 轮进 prompt（控制 token）
- 测试：删到 0 个景点被拦、换酒店后预算重算、非法 patch 不落地

**你评审**：patch 的操作集合够不够用（比如「把第二天换成室内的」应该映射到哪个 op）。

---

### D19 · 12-20 六 · 改行程收尾 〔6h〕**M3**

**交付物**
- 结果页底部加输入框：「换掉第二天的博物馆」「酒店便宜点」→ 显示 diff（旧→新）+ 可撤销
- 评测：10 条改行程 case（意图 → 期望 patch），统计正确率与误改率
- 文档：README 增加「它不做什么」；`docs/runbook.md` 补一次发布记录

**你评审**：自己用自然语言改三次，看是否听话、会不会改坏。

---

## 6. 每日的固定流程（你的 30 分钟）

1. 打开 `docs/sprint-v1/DNN.md`：5 分钟读「改了什么 / 为什么 / 怎么验 / 待你决策」
2. `git diff <上一提交>`：20 分钟只看「待你决策」提到的文件与新增测试
3. 想自己验就跑文档里那两行命令
4. 回一句：**继续** / **改 X 再继续** / **这条砍掉**

**Git 约定**：分支 `feat/product-v1`；提交信息用中文，形如 `数据(校准): 用高德替换 14 条占位条目 (D2)`；不合 main；推送由你做。

---

## 7. 验收与发布 Gate

| Gate | 时点 | 判据 |
|---|---|---|
| G1 | 每天 | `pytest` 全绿 + `vue-tsc --noEmit` 通过 + `DNN.md` 已写 |
| G2 | D5 | M1：无痕窗口能打开分享链接、能导出、无编辑入口 |
| G3 | D13 | staging 全量 smoke 绿 + 产物无 Key + release tag 已打 |
| G4 | D14 | 公网 HTTPS + 429 生效 + 回滚可用 + 伪造 XFF 无效 |
| G5 | D19 | v1.1：检索可用、自然语言改行程 10 例通过率 ≥ 8/10 |

---

## 8. 明确不做

| 不做 | 理由 |
|---|---|
| 邮箱账号 / 跨设备同步 | 无邮件基础设施；分享链接已覆盖「发给别人」 |
| 多城市 | 每城 3–5 天数据核实；代码改动只有 1–2 天，先修完镇江 |
| 向量检索 / embedding | 50–70 条数据下 BM25 排序已够，多一个依赖不如少一个 |
| LangGraph / 多 Agent 框架重写 | 手写 DAG executor 带拓扑/并行/超时/重试/失败隔离测试，比调库更有说服力 |
| 实时协作、足迹地图、插件系统 | TREK / AdventureLog 已做到天花板 |
| 下单 / 库存 / 实时票价 | 需第三方交易接口，合规与维护成本都不划算 |
| 买更长的天气预报（30 天源） | 10 天以上预报接近气候概率，卖的是假精度；窗口外说「暂无预报」更可信 |

### 多城市接入时工具能复用多少（2026-12-02 评估）

结论：**算法能复用，数据不能复用；接第二城的成本约 3–5 天，其中 3 天是数据。**

| 部分 | 与城市绑定吗 | 说明 |
|---|---|---|
| 打分逻辑、类型过滤（11/14/08、10、05）、复合 typecode 拆分、距离/品牌闸门、双阈值、报告格式、PIN 机制 | **否** | 两个工具的核心，换城市原样可用 |
| `CITY` 常量 + adcode、`DATA_DIR` | 是，各 1 行 | 抽成 `city_profile.json` 即可参数化 |
| `AREA_ALIASES`（镇江新区是功能区） | 是 | 每个城市的功能区不同，需要各自维护 |
| `SPECS` / `PINS` | 是 | 本质是「这个城市要哪些酒店餐厅」的清单，只能按数据集手写 |
| `validate_zhenjiang.py` 里的 `EXPECTED_COUNTS` / `AREAS` / `CATEGORIES` | 是 | 这是接第二城最大的代码债：365 行校验器要改成读城市档案 |
| `TripRequest.city` 白名单 | 是 | 改成「已注册城市」查询 |
| 数据本身（POI、价格、营业时间、知识卡） | 是 | 真正的成本：每城 2–4 天核实 |

所以「多城市」被放进不做清单，不是因为工具写死了，而是因为**数据不可复用**；工具侧改造大约 3–4 小时（抽 `city_profile` + 把阈值变成配置），值得在真正接第二城时再做。

---

## 9. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| 每天 6h 仍不够 | 里程碑延期 | D12 是缓冲日；再不够先砍 D19 的评测深度，不砍 D13/D14 |
| **旧链路删除** | 删漏导致运行时报 ImportError / 配图接口漏迁 | 按文件分 2–3 个提交；删完跑全量 `pytest` + 容器重建 + 生成一次 + 首页配图检查；出问题 `git revert` |
| critic 无收益 | 白花 token 与延迟 | D8 的对比评测是硬门槛，无提升就默认关闭并写清 |
| 天气超出 4 天窗口 | 用户以为功能坏了 | 明确「暂无预报」，并在 UI 说明预报范围 |
| 知识卡内容出错 | 可信度受损 | 每张卡必须带来源；你抽检；宁可少写 |
| 多轮改行程改坏 | 用户信任崩塌 | patch 必须过 `validate`；非法不落地；提供撤销 |
| 真实用户流量低 | 心理落差 | 目标定为「可点开的作品」，不追 UV |

---

## 10. 部署形态（已定）

| 环境 | 位置 | 用途 |
|---|---|---|
| 开发 | 这台 Windows（本机 MySQL 8.0.44 + MemoryCache） | 写代码 / 单测 / `npm run dev` |
| staging | 你的 VirtualBox VM（NAT + 端口转发 18080/2222） | 每天收工前部署验证 |
| 生产 | 同一台 VM 或云主机，80/443 + 域名 + `release-*` 镜像 | 对外 |

一份 `docker-compose.yml` 靠 `.env` 区分环境；回滚靠镜像 tag + git tag，步骤写进 `docs/runbook.md`。

---

## 11. 附：保留的战略判断

**定位**：不是「多 Agent 行程生成器」，而是「可信的行程生成入口」。TREK / AdventureLog 做的是「行程管理容器」，本项目做「入口」——用可校验的方式决定行程该长什么样。

**导出方案**：导出不做成新功能，做成渲染层——从行程快照重放 `validate → budget → render` 拿到 `TripResult` 再转格式，零新存储，导出结果与页面永远一致。

**仍然成立的风险提醒**：城际交通缺失要在 UI 明说；ICS 里 9:00/14:00/17:30 是规则映射，描述需注明「可自行调整」。

---

## 12. 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v1 | 2026-11-30 | 功能清单（F1–F11）+ P0/P1/P2 三阶段 |
| v2 | 2026-12-01 | 14 天每日计划；砍多城市与真天气；数据可信化、持久化、导出、分享、预算重排、上线 |
| v2.2 | 2026-12-01 | 新增 D0 staging；facts 留 CSV、trips 进 MySQL 的分割线 |
| v3 | 2026-12-02 | 每天 6h、18 个工作日；新增旧链路摘除、repair+critic 双节点、真实天气、前端重做、知识检索、自然语言改行程；先上线再迭代；提交改中文 |
| v3.1 | 2026-12-02 | ~~保留旧链路，D3 改为摘路由注册~~（当日即被 v3.2 覆盖） |
| v3.2 | 2026-12-02 | 改为**全删旧链路**，`/api/poi/photo` 迁到 `/api/v1/pois/{id}/photo`；天气超窗文案定为「暂无预报」；明确不做双源长预报 |
