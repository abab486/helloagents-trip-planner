# 两周产品化与上线计划（v2 · 可执行版）

> 取代 v1 的「P0/P1/P2 三阶段」写法。v1 的战略部分（定位、不做清单、导出思路、风险）保留在本文末尾。
>
> **约束**：14 天 × 每天 3 小时 = 42 小时；实现与测试由 Agent 全权完成，你每天花 15–30 分钟评审代码与数据。
>
> **本文的验收标准**：14 天结束时，有一个公网可访问、可匿名生成、可保存、可分享、可导出、超预算会自动重排的站点，且 `pytest` 全绿。

---

## 0. 一页摘要

| 项 | 内容 |
|---|---|
| 周期 | 2026-12-02（周三）→ 2026-12-15（周二），14 天 |
| 每日预算 | 3 小时（我执行，你评审） |
| 两个里程碑 | **M1 · 12-08**：可分享（保存 + 只读分享链接 + ICS/CSV 导出）<br>**M2 · 12-15**：已上线（HTTPS + 限流 + 监控 + 回滚预案） |
| 分支 | 我在 `feat/product-v1` 上做，每天至少一次提交；**不合 main、不 push 任何远端、不动生产**，除非你明确说 |
| 每天结束 | `pytest` 全绿 + `vue-tsc --noEmit` 通过 + `docs/sprint-v1/DNN.md`（改了什么/为什么/怎么验/待你决策） |
| 你的动作 | 每天 15–30 分钟：读 `DNN.md` → 看 diff → 跑本文给的验收命令（可选）→ 回一句「继续 / 改 X」 |

**当前基线（已实测，2026-12-01）**：`pytest` 105 条全绿；MySQL 8.0.44 本机可用（`trip_agent` 库已存在）；高德 Web 服务 Key 可用；本机**无 Docker**（VM 上有）；本沙箱内 `npm run build` 因 esbuild `spawn EPERM` 失败（环境限制，构建放到容器/远端验证）。

> **D0（12-01 晚，30 分钟）**：在 VM 上把 staging 点起来，详见第 5 节。它不占 D1–D14 的 42 小时。

---

## 1. 相对 v1 计划的六个改动（请先确认这几条，再开工）

| # | v1 写法 | v2 改为 | 理由 |
|---|---|---|---|
| 1 | P0-1「账号 + 行程持久化」 | **只做匿名身份**（签名 cookie），不做邮箱/密码 | 没有邮件基础设施；账号体系至少 +2 天，而 42 小时装不下。匿名 uid + 分享链接已能满足「我的行程」 |
| 2 | P0-3「加 2–3 个城市」 | **两周内不加城市**，只把硬编码改成配置 | 真实成本是每城的数据核实（当前镇江 10 家酒店有 6 家、12 家餐厅有 7 家还是「示例」）。先修数据，再谈扩城 |
| 3 | 数据质量写进「风险」 | **升为 D1–D2 的正式任务** | 分享页是公开界面，占位酒店一旦被分享出去，「可信」卖点当场破产 |
| 4 | P0-4「按 deployment.md 执行即可」 | 补一条**代码级修复**：限流按 `X-Forwarded-For` 最左值取 IP，可被客户端伪造绕过 | 现网 nginx 用 `$proxy_add_x_forwarded_for`（追加），最左值不受信 |
| 5 | F1 顺序里含「减一天」 | **不自动减一天**，只在压不下去时提出「加预算 / 少一天」让你选 | 减一天会破坏 `travel_days == 日期区间` 的模型不变式，且用户未必接受 |
| 6 | P2-3「天气写进排期」 | **两周内不做**，因为天气目前是 `build_fake_weather` 硬编码假数据 | 在假天气上做排期建议，等于把「可信」建立在假数据上；真天气源是独立任务 |

保留不变的判断：实时协作、足迹地图、插件系统、社区攻略不做；PDF 不引入后端库。

> **已确认（2026-12-01）**：第 1 条（匿名身份）与第 2 条（不扩城）通过；上线形态取 **A（Linux VM + Docker Compose + Caddy/Cloudflare Tunnel）**。形态 B 降级为 D12 的可选兜底。

---

## 2. 两周后「上线」意味着什么（DoD）

上线日必须逐条通过，缺一条就不算上线：

- [ ] `https://<域名>/` 打开首页，无 Key 泄露（前端产物里搜不到 `LLM_API_KEY`）
- [ ] 真实生成一次：< 180s 返回，画面显示预算明细、来源徽标、注意事项
- [ ] 超预算输入（如 1 天 300 元）返回「已压到 X 元」或「差 Y 元」的明确结论，且 `total == sum(lines)` 仍成立
- [ ] 「保存」后关掉浏览器再打开 `/me`，行程还在（同一个匿名 uid）
- [ ] 复制分享链接，用**无痕窗口**打开，能看到同样的行程且没有编辑/保存按钮
- [ ] 分享页导出 `.ics`，导入手机日历时间正确（Asia/Shanghai，无 8 小时偏移）
- [ ] 导出 `.csv` 用 Excel 打开，中文不乱码，末尾有汇总/预算/超支行
- [ ] 连续请求触发 429，且**伪造 `X-Forwarded-For` 不能绕过**
- [ ] `/health` 返回 `cache=redis`、`db=mysql`（或明确的降级原因）
- [ ] Sentry 收到一条测试事件（若配了 DSN）
- [ ] 回滚演练：切回上一个 tag，站点仍可用

---

## 3. 需要你做的事（含 1 项已完成）

| 截止 | 你要做的事 | 耗时 | 不做会怎样 |
|---|---|---|---|
| ~~D1 前~~ | ~~确认六个改动~~ → **已确认（2026-12-01）**：匿名身份 + 不扩城 + 上线形态 A | 已完成 | — |
| **D1 前** | LLM 账户设置日/月预算上限 | 5 min | 公网 Demo 有被刷爆风险（一次 6.3k token） |
| **D1 前** | 告我 VM 的 IP（VM 里跑 `hostname -I`）+ 这台 Windows 能不能访问；VM 上 3306/6379/8080 有没有被别的项目占用 | 5 min | staging 起不来，D4 之后只能本机验证，D13 风险回到原样 |
| **D4 前** | 若要我直接部署自测：我生成一把 SSH 公钥，你贴到 VM 的 `authorized_keys`；不方便就你执行我给的命令 | 10 min | 每天多一轮「你贴日志、我改」的往返 |
| **D10 前** | 域名 + DNS 控制权（SSH 若已给就不必重复） | 20 min | D13 无法执行，只能停在「staging 可跑」 |
| **D7 前** | 手机装好日历 App，准备导入 ICS 试一次 | 10 min | ICS 只能靠单测，不能证明真的能用 |
| **D11 前** | （可选）注册 Sentry 免费版，给我 DSN | 10 min | 线上报错只能靠日志文件 |
| **D13 前** | 决定：站点公开 / 加访问码 / 只给链接 | 5 min | 默认公开，可能被爬虫刷 LLM 额度 |

---

## 4. 排期总览

| 天 | 日期 | 主题 | 产出 | 里程碑 |
|---|---|---|---|---|
| D0 | 12-01 晚 | staging 点灯（VM，30 分钟） | ✅ 已通过：4 服务 healthy、真实生成 200、缓存与限流正常 | ✅ |
| D1 | 12-02 周三 | 数据可信化（一）坐标与区县 | ✅ 已完成 12-01：26/40 条校准 | |
| D2 | 12-03 周四 | 数据可信化（二）替换占位项 | 14 行替换：10 条占位 + 4 家待定酒店 | |
| D3 | 12-04 周五 | 口径修复：一日游不该收一晚房费 | `hotel_id` 可空 + 夜晚数修复 | |
| D4 | 12-05 周六 | 持久化（一）表结构与存储层 | `schema_app.sql` + `TripStore` | |
| D5 | 12-06 周日 | 持久化（二）匿名身份与接口 | 保存 / 读取 / 删除 / 我的行程 | |
| D6 | 12-07 周一 | 导出 ICS / CSV | 两个导出接口 + 生成器 | |
| D7 | 12-08 周二 | 只读分享链接 | `/t/{id}` + 分享页裁剪 | **M1 可分享** |
| D8 | 12-09 周三 | 预算内自动重排（一）确定性修复器 | `budget_repair.py` | |
| D9 | 12-10 周四 | 预算内自动重排（二）前端与评测 | 结果页「已压到 X 元」+ 达标率 | |
| D10 | 12-11 周五 | 人话风险提示 + 费用来源 | `advice.py` + 来源徽标 | |
| D11 | 12-12 周六 | 打磨（**缓冲日**） | Sentry / 打印视图 / 移动端 | |
| D12 | 12-13 周日 | 打包与上线包 | compose 补 `schema_app` + smoke 脚本 + VM 构建 | |
| D13 | 12-14 周一 | 上线演练 | 公网 HTTPS + 限流 + 回滚 | |
| D14 | 12-15 周二 | 正式上线 + 交接 | README / runbook / P1 清单 | **M2 已上线** |

> 周六周日（D4/D5/D11/D12）是可调整日：想休息就顺延，总工期变 16 天，但 **D7 里程碑和 D13/D14 上线日不要动**。
> 如果某天超时：先用 D11 的缓冲，再从 D9 的「A/B 两方案」里砍。

---

## 5. 每日详细计划

每天固定产出三样：代码提交、`docs/sprint-v1/DNN.md`（改了什么/为什么/怎么验/待决策）、验收命令的输出摘要。

### D0 · 12-01 晚 · staging 点灯（**替代原「D12 首次构建」的风险**）〔30 分钟〕

**目标**：把「上线」这件事从第 12 天才验证，提前到第 0 天就有环境，之后每天都能在真实部署上自测。

**我会做**（已完成，见 `docs/sprint-v1/D0-staging.md`）
1. 不新建第二份 compose：把 `docker-compose.yml` 的端口和 CORS 参数化（`WEB_BIND`/`WEB_PORT`/`API_BIND`/`API_PORT`/`CORS_ORIGINS`），默认值保持现在行为不变；staging 只靠 `.env` 区分
2. 补 `frontend` 镜像的高德 JS Key 构建参数（留空则地图自动降级，不影响文字行程）
3. 给一份 `.env.staging.example` + 逐条验收命令 + 常见故障对照表

**你要做的**
- 按 `D0-staging.md` 第 2 节把代码放到 VM（推分支后 clone，或 `git archive` 打包 scp）
- `cp .env.staging.example .env`，改三项：`LLM_API_KEY`、`MYSQL_ROOT_PASSWORD`、`CORS_ORIGINS`
- `docker compose up -d --build`，把 `docker compose ps` 和 `/health` 输出贴回（**首次构建 5–15 分钟**）

**兜底**：如果 VM 不可达（NAT / 没开），不阻塞 D1–D2，退化为「本机 MySQL + `npm run dev` 联调」，D12 恢复首次构建验证，D13 风险相应变高。

**你评审**：只要看到 `/health` 返回 `{"status":"healthy"...}`、浏览器能打开 `http://<VM_IP>:18080` 即可。

---

### D1 · 12-02 周三 · 数据可信化（一）：坐标与区县校准 〔核心〕

**目标**：让 40 条 POI 的坐标、区县、地址可追溯，不再是人工估算。

**交付物**
- `backend/app/data/tools/amap_sync.py`：读 CSV → 查高德 Web 服务（`/v3/geocode/geo` 与 `/v3/place/text`）→ 产出 staging JSON + diff 报告；`--apply` 写回 CSV，幂等可重跑
- `backend/app/data/zhenjiang/_amap_snapshot.json`：本次抓取的原始证据（入库，便于复核）
- 三张 CSV 的 `lat/lng` 校准，`coord_source=amap`，`last_verified=2026-12-02`，`source_url=https://www.amap.com/place/{poi_id}`
- `test_amap_sync.py`（用录制 fixture，**不联网**）+ 数据集校验加「`area` 与高德 `adname` 一致性」检查

**我会做**
1. 写脚本并先 dry-run，产出「坐标变化 > 300m」清单
2. 跑 40 条，人工核对区县不一致的条目（预计 3–5 条，如「金山寺」高德返回句容市与润州区两条，需按 `level=兴趣点` 取润州区）
3. 写回 CSV，跑 `validate_zhenjiang` 与全量 `pytest`

**验收**
```powershell
cd F:\agent\helloagents-trip-planner\backend
$env:PYTHONIOENCODING="utf-8"
F:\agent\env313\Scripts\python.exe -m app.data.validate_zhenjiang
F:\agent\env313\Scripts\python.exe -m pytest -q
```

**你评审（15 分钟）**：`_amap_snapshot.json` 里随便抽 5 条，看坐标与地址对不对；看 diff 里区县被改动的条目是否合理。

> **完成情况（12-01 提前做完）**：26/40 条自动采纳并写回，报告见 `backend/app/data/zhenjiang/_amap_diff.md`，评审要点见 `docs/sprint-v1/D01.md`。4 家酒店高德查无此店，已并入 D2 处理范围（D2 从 10 行变成 14 行）。

---

### D2 · 12-03 周四 · 数据可信化（二）：把占位与待定条目换成真东西 〔核心〕

> **2026-12-01 已确认口径**：H002/H005/H006/H009 **全部替换**（不留「换名换坐标」分支）；A015 区县保留「镇江新区」；R004 名称不带分店后缀；`demo-trip.json` 允许暂时不一致，D12 重刷。

**交付物**
- 10 条占位（3 酒店 + 7 餐厅）+ 4 家高德查无此店的酒店（H002/H005/H006/H009）→ 高德真实 POI（名称、地址、坐标、区县、人均、营业时间、POI id）
- 价格口径统一：酒店为「参考价（来源+核实日）」，餐厅 `avg_price` 用高德 `biz_ext.cost`（人均）
- `open_hours` 从高德 `opentime2` 落库（该字段一直空着）
- 数据质量门（新增校验，失败即 `pytest` 红）：名称/备注含「示例」→ 失败；`source_url` 不是具体条目页 → 失败
- `manifest.json` 更新（`data_version=2026-12-03`，去掉「Day 2/Day 3 待办」的旧承诺）

**我会做**：先确认 8 个必去景点各自的合理餐饮/住宿半径，再挑 POI，避免「酒店在句容、行程在市区」；替换后重跑一次规则规划器，确认总额与每日安排仍合理。

**验收**：同 D1，另加 `grep -r "示例" backend/app/data/zhenjiang/*.csv` 应无输出。

**你评审**：替换后的酒店/餐厅名字是否都真实存在、价格是否离谱（这一条最需要你的本地常识）。

---

### D3 · 12-04 周五 · 口径修复：一日游不该收一晚房费 〔核心〕

**问题**：`nights = max(travel_days - 1, 1)`（`walking_skeleton.py:386`）让 1 天行程也收 1 晚房费。实测 1 天 300 元预算：总额 400，其中酒店 200 —— 「超预算 100」里有一半是虚构的。这个 bug 会被导出和分享页放大（一日游的日历里出现跨夜酒店）。

**交付物**
- `DayPlanDraft.hotel_id` 改为可空；`budget_plan` 夜晚数改 `max(days-1, 0)`
- 新增 blocking 校验 `HOTEL_REQUIRED_FOR_NIGHTS`：有住宿夜数却没订酒店 → 拦下（防止放开后多日行程漏酒店）
- Planner prompt 加一句「1 天行程不必订酒店」；`render_trip` / 前端 / eval 期望同步更新
- 测试：1 天 0 晚、3 天 2 晚、多日漏酒店被拦

**验收**：重跑 15 条 eval，产出**修改前后对比表**（超预算率应下降）。

**你评审**：对比表；确认「1 天不订酒店」符合你的产品预期（若你认为一日游也该有酒店，这条改为在 UI 明示口径，2 小时即可切换）。

---

### D4 · 12-05 周六 · 持久化（一）：表结构与存储层

**交付物**
- `backend/app/db/schema_app.sql`：`trip` 表（`trip_id` PK、`owner_uid`、`share_token` unique、`request_json`/`facts_json`/`plan_json`/`result_json`、`data_version`、`created_at`、`updated_at`、`deleted_at`）
- `backend/app/db/trip_store.py`：`TripStore` 协议 + `MemoryTripStore`（测试/无库开发）+ `MySQLTripStore`（沿用 `repository.py` 的 pymysql 风格，不引入 ORM）
- `init_db` 支持应用表；`docker-compose.yml` 挂第二份 SQL
- 契约测试跑两遍：memory 必跑，mysql 由环境变量开关（本机 MySQL 已可用，可全跑）
- **staging 同步**：`schema_app.sql` 应用到 VM 上的 staging MySQL（compose 的 `docker-entrypoint-initdb.d` 只对空库生效，已建库要用幂等 `ALTER`/`CREATE IF NOT EXISTS` 补）

**你评审**：为什么存 JSON 快照而不是拆表（理由：导出/重算要「原计划那版数据」，拆表会漂移）；`deleted_at` 软删是否够；**这条分割线**（facts 留 CSV、trips 进 MySQL）是否认同。

---

### D5 · 12-06 周日 · 持久化（二）：匿名身份与接口

**交付物**
- HMAC 签名的 `uid` cookie（`httpOnly` / `SameSite=Lax` / 180 天 / 无密码无邮箱）
- `POST /v1/trips/{id}/save`（快照落库，返回可分享状态）、`GET /v1/trips/{id}`（owner 校验）、`GET /v1/me/trips`、`DELETE /v1/trips/{id}`
- `TripService` 改造：`save/get` 走 `TripStore`，Redis 只做加速
- 测试：越权访问（别人的 id）、cookie 篡改、过期快照保存失败、删除后不可读

**你评审**：cookie 安全参数；越权用例是否真的覆盖了「猜 id」和「改 cookie」两条路。

---

### D6 · 12-07 周一 · 导出 ICS / CSV

**交付物**
- `services/export_ics.py`：RFC 5545 折行**按字节**（不在 UTF-8 多字节中间切）、`TZID=Asia/Shanghai` + 固定 VTIMEZONE、`UID={trip_id}-{date}-{i}`、景点/三餐定时事件、酒店跨夜事件、**一日游不生成酒店事件**
- `services/export_csv.py`：`utf-8-sig` BOM + CRLF + 末尾汇总/预算上限/超支行
- `GET /v1/trips/{id}/export.ics|.csv`，`filename*=utf-8''...`，不占 LLM 配额
- 测试：中文折行、BOM、时区、无酒店、超预算行

**你评审**：把 `.ics` 导进手机日历看时间对不对（这是唯一无法靠单测证明的部分）。

---

### D7 · 12-08 周二 · 只读分享链接 〔里程碑 M1〕

**交付物**
- `share_token`（32 位随机、与 `trip_id` 独立、可重置）+ `GET /v1/trips/{id}?token=`
- 前端 `/t/{id}?token=` 路由复用结果页，新增 `readonly` 模式：**隐藏 trace、编辑、保存**，保留导出
- 分享视图裁剪：去掉 `free_text_input`（可能含「带爸妈」这类个人信息）与内部 trace
- `<meta name="robots" content="noindex">`；`vue-tsc` + 全量 `pytest`

**验收（M1 gate）**：保存 → 复制链接 → 无痕窗口打开 → 能看到完整行程 → 能导出 → 看不到编辑按钮。

**你评审**：一个陌生人拿到这条链接，能不能照着走（信息够不够、有没有内部字段漏出）。

---

### D8 · 12-09 周三 · 预算内自动重排（一）：确定性修复器

**原则**：修复必须是**纯函数、不调 LLM**（现在 P50 已 13.2s / 6.3k token，再调一次会翻倍且引入不确定性）。

**交付物**
- `services/budget_repair.py`：四级降档，逐级尝试直到达标，全程记录
  1. 酒店降档（同区优先，不降星到「无」）
  2. 换同区更便宜餐厅（不破坏早/午/晚餐型）
  3. 去非 `must_see` 景点（保底每天 ≥1 个）
  4. 仍超 → 返回 `unreachable_gap`，不硬凑
- `POST /v1/trips` 新增 `budget_repair: bool = true`；响应新增 `repair: {applied, steps[], before, after, gap}`
- Trace 增加 `budget_repair` 节点事件（可解释：哪一步省了多少钱）
- 测试：800 内、300 压不下去、`must_see` 不被删、修复后预算恒等仍成立

**你评审**：降档顺序是否可接受；极端案例会不会压出「省内但体验崩了」的方案。

---

### D9 · 12-10 周四 · 预算内自动重排（二）：前端与评测

**交付物**
- 结果页：超预算横幅改为「已为你从 1020 压到 780 元」+ 修复明细可展开（每步省多少）
- 压不下去时：「最低 330 元，差 30 元」+ 两个选项按钮（加预算 / 少一天，**只跳回表单，不自动改**）
- eval 增加「重排后达标率」指标，跑一次 15 例并输出对比
- 全量测试 + `vue-tsc`

**你评审**：文案是否说人话；达标率数字是否真实可复现。

---

### D10 · 12-11 周五 · 人话风险提示 + 费用来源

**现状**：`ValidationIssue` 已有中文 `message`/`suggestion`，结果页已展示前 3 条 warning。真正缺的是排序、跨区判断、超支解释。

**交付物**
- `services/advice.py`：`ValidationIssue` → 用户话术（严重度排序、合并重复、最多 3 条）
- 跨区/距离提示：用 D1 校准后的坐标算每日跨度（haversine + 区县），产出「第 2 天跨 3 个区，路上约 90 分钟」
- `BudgetPanel` 每条费用加来源徽标（高德条目 / CSV / 规则默认），tooltip 说明口径
- 测试：话术映射快照测试（改了文案就要改快照，防止无声漂移）

**你评审**：这些话术是否准确、有没有过度承诺（例如「90 分钟」是怎么算的要在 tooltip 里写清）。

---

### D11 · 12-12 周六 · 打磨（**缓冲日，宁可不做也不延期**）

**交付物（按优先级，做不完就砍）**
1. Sentry 接线（后端 + 前端，DSN 为空则 no-op，过滤 `free_text_input`）
2. 打印视图 `@media print`（现有截图式 PDF 保留作为兜底）
3. 移动端 375px 走查（首页 / 结果页 / 分享页）
4. 拉伸项：记住上次表单（localStorage）、打包清单

**你评审**：手机上自己刷一遍生成→保存→分享。

---

### D12 · 12-13 周日 · 上线包加固（staging 从 D0 就在跑，这天不再「首次构建」）

**交付物**
- `docker-compose.yml`（生产版）补挂 `schema_app.sql`；`api` 服务加 `SENTRY_DSN`/`PUBLIC_BASE_URL`/`SITE_ACCESS_CODE`（可选）三个环境变量
- `.env.production.example`：生产用到的全部变量，含注释（哪些必填、哪些可空、默认值为什么是这个）
- `scripts/smoke.py`：健康检查 → 生成 → 保存 → 分享读取 → 导出 ICS/CSV → 限流 六连测，一条命令跑完；对着 staging 跑一遍必须全绿
- 前端产物体检：容器内 `vue-tsc && vite build` 通过（已在 staging 每天验证），另外检查产物里搜不到 `LLM_API_KEY`/`AMAP_API_KEY`
- 把 staging 镜像提升为 `release-YYYYMMDD` tag，作为 D13 的部署源

**你评审**：`.env.production.example` 是否漏项；smoke 脚本断言是否真能挡住「表面 200、内容错」的情况。

---

### D13 · 12-14 周一 · 生产上线演练（staging → prod）

**交付物**
- `docs/runbook.md`：部署命令、环境变量、验证清单、回滚步骤、常见故障（含「MySQL 起不来」「Redis 未连上」「LLM 401」「initdb 没执行」）
- 生产 compose `up -d`（不是 `--build`，直接用 D12 的 release 镜像），Caddy 或 Cloudflare Tunnel 出 HTTPS
- 公网实测：连续请求触发 429；伪造 `X-Forwarded-For` 不能绕过；`/health` 返回 `cache=redis` 与 `db=mysql`
- 分享链接 / ICS / CSV 在公网可用（数据从 staging 迁移：只需 MySQL dump 里 `trip` 表，或直接不迁）
- 回滚演练：切 `release-*` 上一个 tag，站点仍可用

**你评审**：在公网真的生成一次（这一步只能你点）。

---

### D14 · 12-15 周二 · 正式上线 + 交接 〔里程碑 M2〕

**交付物**
- README 更新：截图、真实链接、**Limitations 写清**（单城、参考价、非实时、1 天不含住宿）
- `/health` 接 UptimeRobot 之类监控
- 上线后 24h 观察清单（错误率、429 比例、平均 token、P95 延迟）
- P1 待办清单交接（见第 8 节）

**你评审**：README 的「限制」是否诚实——这条决定别人信不信你。

---

## 6. 每日的固定流程（你的 15 分钟怎么花）

1. 打开 `docs/sprint-v1/DNN.md`：3 分钟读「改了什么 / 为什么 / 怎么验 / 待你决策」
2. `git diff <上一提交>`：8 分钟只看「待你决策」提到的文件 + 新增测试
3. 想自己验就跑文档里那两行命令（`pytest` / `vue-tsc`）
4. 回一句：**继续** / **改 X 再继续** / **这条砍掉**

我会在每天开工前先读 `DNN-1.md` 的「待决策」，不重复问已经答过的问题。

**Git 约定**：分支 `feat/product-v1`；每天 1–3 个 commit，信息形如 `feat(data): calibrate 40 POIs with amap (D1)`；不合 main、不推送。

---

## 7. 验收与发布 Gate

| Gate | 时点 | 判据 |
|---|---|---|
| G0 | D1 前 | ✅ 已通过：六个改动确认（匿名身份 / 不扩城 / 形态 A） |
| G0.5 | D0 | staging `/health` 从这台 Windows 可达；不可达则记录降级方案，不阻塞 D1 |
| G1 | 每天 | `pytest` 全绿 + `vue-tsc --noEmit` 通过 + `DNN.md` 已写 |
| G2 | D7 | M1 可分享：无痕窗口能打开分享链接并导出 |
| G3 | D12 | 对着 staging 跑 smoke 全绿（真实 LLM 一次）+ 产物里搜不到 Key + `release-*` tag 已打 |
| G4 | D13 | 公网 HTTPS + 429 生效 + 回滚可用 |
| G5 | D14 | 第 2 节 DoD 十一条全过 |

**构建验证说明**：本机沙箱内 `npm run build` 会因 esbuild `spawn EPERM` 失败（环境限制，与代码无关）。因此日常前端门禁是 `vue-tsc --noEmit`；完整构建在 D12 的 VM 容器内验证（`docker compose build` 会跑 `vue-tsc && vite build`），CI 作为第二道保险。若你希望我在本机构建，需要放开沙箱权限执行一次精确命令。

---

## 8. 两周内明确不做（以及之后 3 个月的方向）

| 不做 | 理由 | 之后估时 |
|---|---|---|
| 多城市 | 每城 3–5 天数据核实；代码改动其实只有 1–2 天 | P1，先修数据再扩城 |
| 真天气写进排期（F3） | 现在天气是假数据，需先接真源 + 评测可复现改造 | P1，3 天 |
| 一句话输入（F2） | 相对日期解析（「这周末」）与预算解析需评测集 | P1，3 天 |
| 旅途中改行程（F7） | 需位置 + 当前时间 + 局部重排 | P2，1–2 周 |
| 成本 A/B 两方案 | 先做单方案 + 差额明说，两方案要改 API 与 UI | P2，2 天 |
| 邮箱账号 / 跨设备同步 | 无邮件基础设施 | P2 |
| 特色餐饮文化注释 | 数据半成品在库（`knowledge_cards.csv` 从未被加载） | P2，1–2 天 |

保留 v1 的判断：实时协作、足迹地图、插件系统、社区攻略不做（容器类产品已做到天花板）。

---

## 9. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| 每天只有 3h，节点超时 | 上线延期 | D11 是缓冲日；再不够就砍 D9 的两方案、D11 的第 4 项 |
| ~~本机无 Docker~~ VM 有 Docker | staging 不可用时上线路径不确定 | D0 点灯；不可用则退化为 D12 首次构建，D13 风险升高 |
| 沙箱内不能 `vite build` | 前端产物无法本机验证 | 容器内构建（staging 每天验证）+ 日常 `vue-tsc` |
| 高德额度/取数有误 | 数据可信度受损 | 保留 `_amap_snapshot.json` 证据 + 你抽查 |
| LLM 成本被刷 | 账单 | 限流 3/min（D13 实测）+ 供应商侧日预算上限 |
| 分享链接被枚举 | 隐私 | 32 位随机 token + `noindex` + 可重置；不暴露 `free_text_input` |
| MySQL 无迁移工具 | 后续改表困难 | 本次用幂等 DDL；D14 在 runbook 里写清「改表必须写迁移脚本」 |
| 数据校准引入新错误 | 行程地点错乱 | D3 的 eval 对比表会暴露；`area==adname` 校验兜底 |

---

## 10. 部署形态（**已定：VM 上 Docker Compose**）

**环境分层**

| 环境 | 位置 | 用途 | 起于 |
|---|---|---|---|
| 开发 | 这台 Windows（本机 MySQL 8.0.44 + MemoryCache） | 写代码 / 单测 / `npm run dev` | D1 |
| staging | 你的 Linux VM（compose 内 mysql + redis，端口 18080） | 每天收工前部署验证，真实容器 + 真实 Redis | **D0** |
| 生产 | 同一台 VM，端口 80/443 + 域名，`release-*` 镜像 | 对外 | D13 |

**为什么 staging 要提前到 D0**：原计划把「首次 `docker compose build` 成功」押在 D12，一旦镜像构建出问题就只有 2 天缓冲；提前到 D0 后，每天都能证明「代码 + 容器 + Redis + MySQL」这条真链路是通的，而且前端 `vite build` 在容器里跑，**正好绕开本机沙箱的 esbuild 限制**。

**一个必须注意的点**：你 VM 上已经有 MySQL/Redis。staging 用 compose **自带**的 mysql/redis（独立 volume、独立端口），不要连你现有实例，也不要占 3306/6379 —— 你的 `trip_agent` 库在 Windows 本机（已实测可用），VM 上的实例留给别的项目。

**回滚**：`release-YYYYMMDD` 镜像 tag + git tag 各一份，`docs/runbook.md` 写清切换命令。

---

## 11. 附：v1 保留的战略内容

**定位**：不是「多 Agent 行程生成器」，而是「可信的行程生成入口」。成熟开源平台（TREK、AdventureLog）做的是「行程管理容器」；本项目的价值是「入口」——用可校验的方式决定行程该长什么样。

**导出方案**（v1 第四节，已并入 D6）：导出不做成新功能，做成渲染层——从行程快照重放 `validate → budget → render` 拿到 `TripResult` 再转格式，零新存储，导出结果与页面永远一致。

**风险提醒**（v1 第五节，仍然成立）：城际交通缺失要在 UI 明说；ICS 里 9:00/14:00/17:30 是规则映射，描述需注明「可自行调整」；多城市数据质量会决定「可信」卖点的成色。

---

## 12. 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v1 | 2026-11-30 | 初版：功能清单（F1–F11）+ P0/P1/P2 三阶段 |
| v2 | 2026-12-01 | 改为 14 天每日计划；砍多城市与真天气；新增数据可信化（D1–D2）、住宿口径修复（D3）、匿名身份（D4–D5）、导出（D6）、分享（D7）、预算重排（D8–D9）、人话提示（D10）、上线（D12–D14）；补限流 XFF 漏洞与构建环境限制 |
| v2.1 | 2026-12-01 | 确认：匿名身份、不扩城、上线形态 A（VM + Compose）；D12 改为「上线包 + VM 试构建」，形态 B 降为兜底 |
| v2.2 | 2026-12-01 | 新增 **D0 staging 点灯**（VM 已有 Docker/MySQL/Redis）；staging 从 D4 起每天部署验证，D12 由「首次构建」降级为「上线包加固」，D13 由「从零部署」改为「staging→prod 提升」；明确 **facts 留 CSV、trips 进 MySQL** 的分割线 |
