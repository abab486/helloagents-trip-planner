#!/usr/bin/env bash
# staging 验收脚本
#
#   bash scripts/staging_check.sh            # 只跑不花钱的检查（健康 / 首页 / 反代）
#   bash scripts/staging_check.sh --full     # 额外真实生成一次行程（会消耗 LLM token）
#
# 退出码：0 全通过，1 有失败项。可以放进 CI 或部署后自检。
set -uo pipefail

BASE="${BASE:-http://127.0.0.1:18080}"
FULL=0
[[ "${1:-}" == "--full" ]] && FULL=1

# 每轮用独立临时目录：否则上一轮抓下来的文件会让这一轮「假 PASS」
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

fail=0
pass() { printf '  [PASS] %s\n' "$1"; }
bad()  { printf '  [FAIL] %s\n' "$1"; fail=$((fail + 1)); }

# curl 失败时自己会打印 000，所以这里不要再用 `|| echo 000` 补一遍
http_code() {
  local code
  code=$(curl -sS -m "${2:-15}" -o "$3" -w '%{http_code}' "$1" 2>/dev/null) || code=""
  printf '%s' "${code:-000}"
}

# 文件存在且非空才继续判断内容，避免拿旧文件当证据
has_file() { [[ -s "$1" ]]; }

echo "target: $BASE"

# 1. 后端健康 + 真后端（Redis / MySQL）
code=$(http_code "$BASE/health" 10 "$WORK/health.json")
if [[ "$code" == "200" ]] && has_file "$WORK/health.json"; then
  pass "GET /health -> 200"
  grep -q '"cache":"redis"' "$WORK/health.json" \
    && pass "cache=redis（不是内存兜底）" \
    || bad "cache 不是 redis，检查 REDIS_URL 与 redis 容器"
else
  bad "GET /health -> $code"
fi

# 2. 前端静态页
code=$(http_code "$BASE/" 10 "$WORK/index.html")
if [[ "$code" == "200" ]] && has_file "$WORK/index.html"; then
  pass "GET / -> 200"
  grep -q '<div id="app">' "$WORK/index.html" \
    && pass "index.html 是前端产物" \
    || bad "index.html 不像前端产物，检查 web 镜像构建"
else
  bad "GET / -> $code"
fi

# 3. nginx 到 api 的反代（/api 路径不是 404）
code=$(http_code "$BASE/api/v1/graph" 10 "$WORK/graph.json")
[[ "$code" == "200" ]] && pass "GET /api/v1/graph -> 200（nginx 反代正常）" || bad "GET /api/v1/graph -> $code"

if [[ "$FULL" == "1" ]]; then
  body='{"city":"镇江","start_date":"2026-12-12","end_date":"2026-12-13","travel_days":2,"budget_limit":800,"preferences":["历史文化"],"transportation":"公共交通"}'
  code=$(curl -sS -m 150 -o "$WORK/trip.json" -w '%{http_code}' \
    -X POST "$BASE/api/v1/trips" -H 'Content-Type: application/json' -d "$body" 2>/dev/null) || code=""
  code=${code:-000}
  if [[ "$code" == "200" ]] && has_file "$WORK/trip.json"; then
    pass "POST /api/v1/trips -> 200"
    python3 - "$WORK/trip.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
data = d["data"]
ok = True
total = data["budget"]["total"]
lines = sum(l["amount"] for l in data["budget"]["lines"])
if total != lines:
    print("  [FAIL] 预算恒等式不成立: total=%d lines=%d" % (total, lines)); ok = False
else:
    print("  [PASS] 预算恒等：total=%d == sum(lines)" % total)
names = [a.get("name", "") for day in data["days"] for a in day.get("attractions", [])]
names += [m.get("name", "") for day in data["days"] for m in day.get("meals", [])]
if any("示例" in n for n in names):
    print("  [FAIL] 行程里出现占位数据（D2 之后这条应该不会再触发）"); ok = False
print("  [INFO] days=%d total=%d over=%d cached=%s" % (len(data["days"]), total, data["budget"]["over_budget"], d.get("cached")))
raise SystemExit(0 if ok else 1)
PY
    [[ $? -ne 0 ]] && fail=$((fail + 1))
  elif [[ "$code" == "429" ]]; then
    bad "POST /api/v1/trips -> 429（限流触发，等一分钟或调大 RATE_LIMIT_PER_MINUTE）"
  else
    bad "POST /api/v1/trips -> $code"
  fi
fi

echo
if [[ "$fail" -eq 0 ]]; then
  echo "全部通过"
else
  echo "$fail 项失败"
fi
exit $(( fail > 0 ))
