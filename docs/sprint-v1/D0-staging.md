# D0 · 在 VM 上用 Docker 起 staging（约 30 分钟 + 首次构建）

> 目标：在 `http://<VM_IP>:18080` 打开站点，`/health` 返回 `cache=redis`，并真实生成一次行程。
>
> 这一步不占 14 天计划的时间，但它把「首次镜像构建」这个风险从 D12 提前到了今天。

---

## 1. 在 VM 上先自检（1 分钟）

```bash
docker --version            # 需要 >= 24
docker compose version      # 需要 >= v2.20（能识别 ${VAR:-default}）
free -m                     # 建议可用内存 >= 2G（mysql + redis + api + web）
df -h /                     # 镜像约 1.5–2G
ss -ltn | grep -E ':(18080|18000|3306|6379)\b' || echo "端口干净"
hostname -I                 # 记下 IP，Windows 那边要用
```

如果 `18080`/`18000` 被占，改 `.env` 里的 `WEB_PORT`/`API_PORT` 即可，不用改代码。

> **不要**把 staging 的 mysql/redis 端口映射到宿主机：compose 里没有暴露 3306/6379，VM 上原有的 MySQL/Redis 实例不会被打扰。

## 2. 把代码放到 VM 上（二选一）

**A. 推分支后 clone（以后能 `git pull` 更新，推荐）**

```bash
# Windows 仓库根目录
git push -u origin feat/product-v1

# VM
git clone <你的仓库地址> helloagents-trip-planner
cd helloagents-trip-planner
git checkout feat/product-v1
```

**B. 打包拷贝（不想推远端时用）**

```powershell
# Windows 仓库根目录
git archive --format=zip -o ..\trip-v1.zip feat/product-v1
scp ..\trip-v1.zip <user>@<VM_IP>:/home/<user>/
```

```bash
# VM
unzip trip-v1.zip -d helloagents-trip-planner
cd helloagents-trip-planner
```

## 3. 配 `.env`（2 分钟）

```bash
cp .env.staging.example .env
vi .env
```

必须改的三项：

| 变量 | 填什么 | 不填会怎样 |
|---|---|---|
| `LLM_API_KEY` | 你的 key（**只放服务端**） | 生成接口返回 503 `LLM_NOT_CONFIGURED` |
| `MYSQL_ROOT_PASSWORD` | 强随机字符串 | 用默认 `trip_pass`，且容器内网可被同网段访问 |
| `CORS_ORIGINS` | `http://<VM_IP>:18080` | 浏览器跨域被拦（页面能开，请求失败） |

省钱的两项（默认已设）：`RATE_LIMIT_PER_MINUTE=3`、`LLM_MODEL_ID=deepseek-flash`。
地图是可选：`VITE_AMAP_WEB_JS_KEY` / `VITE_AMAP_SECURITY_JS_CODE` 留空则地图降级，文字行程不受影响。

## 4. 起服务

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f api        # 看到 "Uvicorn running on http://0.0.0.0:8000" 即可 Ctrl-C 退出
```

**首次构建 5–15 分钟**（Python 依赖里有 hello-agents / fastmcp / uv，比较重），之后改代码重建只要 1–2 分钟。

## 5. 验收（逐条打勾）

```bash
# ① 后端活着，且缓存/数据库都是真后端
curl -fsS http://127.0.0.1:18000/health | python -m json.tool
#   期望：status=healthy，cache=redis，db 相关字段正常

# ② 前端通过 nginx 反代也活着
curl -fsS http://127.0.0.1:18080/health

# ③ 限流生效（连续 5 次，第 4 次起应为 429）
for i in $(seq 1 5); do
  curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:18080/api/v1/trips \
    -H 'Content-Type: application/json' \
    -d '{"city":"镇江","start_date":"2026-12-12","end_date":"2026-12-13","travel_days":2,"budget_limit":800}'
done
```

然后**在 Windows 浏览器**打开 `http://<VM_IP>:18080`，真实生成一次（约 13 秒），确认预算明细和 Trace 都出来了。

## 6. 常见故障对照

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面打开但请求 502 | api 没起来 / 还在 healthcheck | `docker compose logs api`，常见是 `LLM_API_KEY` 为空只影响生成，不影响 502；502 多为容器崩溃 |
| **改了 `.env` 但不生效** | 环境变量在**容器创建时**注入，`restart` 只是重启进程 | 必须 `docker compose up -d <service>` 重建容器；改完用 `grep` 确认文件真的写进去了 |
| 生成返回 401 `api key ... is invalid` | `.env` 里还是模板值 `sk-replace-me`；`/health` 只检查「非空」所以会误报 `llm_configured: true` | 换成真 key 后 `up -d api` |
| 构建卡在 `pip install` | 网络慢或 PyPI 不通 | 换源：在 `backend/Dockerfile` 的 pip install 前加 `-i https://pypi.tuna.tsinghua.edu.cn/simple` |
| 构建 OOM（1G 内存的 VM） | npm build + pip 同时吃内存 | 给 VM 加到 2G，或先 `docker compose build api` 再 `build web` 分开构建 |
| `Access denied for user 'root'` | 改过 `.env` 里的密码但 mysql 数据卷已初始化 | 密码只在首次初始化生效：`docker compose down -v` 后重来（**会删数据**） |
| 表不存在 / 缺 `zj_*` | 初始化 SQL 只对空数据卷执行一次 | 同上，或用 `docker compose exec -T mysql mysql -uroot -p... < backend/app/db/schema_zhenjiang.sql` |
| 生成接口 429 | 限流 3/min 太低或之前的调用没到窗口重置 | 等 1 分钟，或临时调大 `RATE_LIMIT_PER_MINUTE` |
| 地图不显示 | 没传 `VITE_AMAP_*`，或 JS Key 没配域名白名单 | 可在高德控制台把 `http://<VM_IP>:18080` 加白名单后重建 web 镜像 |
| 中文乱码 | 终端编码 | 不影响数据；用 `curl ... | python -m json.tool` 看 |

## 7. 停止 / 重建 / 清理

```bash
docker compose stop              # 停，保留数据
docker compose up -d             # 再起
docker compose down              # 删容器，保留数据卷
docker compose down -v           # 连数据卷一起删（重置 MySQL）
docker compose build api && docker compose up -d api    # 只重建后端
```

## 8. 和正式上线的区别

| | staging（今天） | 生产（D13） |
|---|---|---|
| 端口 | `0.0.0.0:18080`（局域网直连） | `127.0.0.1:8080` + Caddy / Cloudflare Tunnel 反代 443 |
| 域名 | 无，用 IP | 真实域名 + HTTPS |
| 数据 | 随便造 | 真实用户行程（D4 之后有 `trip` 表，要备份） |
| 限流 | 3/min | 2–5/min + 供应商侧日预算上限 |

staging 与生产共用同一份 `docker-compose.yml`，靠 `.env` 区分，**不需要维护第二份 compose 文件**。

---

## 9. 完成情况（2026-12-01 已验证）

VM：VirtualBox NAT（`10.0.2.15`），NAT 端口转发 `18080 → web`、`2222 → ssh`；Windows 用 `http://127.0.0.1:18080` 访问。

| 检查 | 结果 |
|---|---|
| `docker compose ps` | api/mysql/redis 全部 healthy，web 监听 `0.0.0.0:18080` |
| `GET /health`（Windows 经转发） | 200，22ms，`cache=redis`，`graph_nodes=5` |
| 首页 | 正常返回前端产物 |
| 真实生成（2 天 800 元） | 200，`total=625`、`over=0`、`degraded=false`，`plan` 节点 14.6s |
| 同参数重放 | `cached=true`，`trip_id` 复用（Redis 计划缓存生效） |
| 限流 | 同分钟第 4 次起 429（`RATE_LIMIT_PER_MINUTE=3`） |

**两个已知观察**：

1. 计划缓存命中的请求**仍然计入限流配额**。这是设计上的取舍（防刷优先），但公网 Demo 的 `3/min` 会显得很紧，D13 调参时要留意；想放宽可以给缓存命中单独放行，但要先想清楚刷缓存的成本。
2. 生成结果里能看到 `镇江菜馆(示例)`、`西津渡茶楼(示例)` —— 正是 D2 要替换的占位数据。staging 现在就是「数据可信度」最直观的证据面。

## 10. 一键自查

```bash
bash scripts/staging_check.sh           # 不花钱：健康 / 首页 / nginx 反代
bash scripts/staging_check.sh --full    # 额外真实生成一次，并校验预算恒等式
```

退出码非 0 表示有失败项，可直接用在部署后自检或 CI。
