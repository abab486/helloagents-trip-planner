<template>
  <div class="result-container">
    <div class="page-header">
      <a-button class="back-button" size="large" @click="goBack">← 返回首页</a-button>
      <a-space size="middle" wrap>
        <a-tag v-if="meta?.cached" color="blue">缓存命中</a-tag>
        <a-tag v-if="isDemo" color="purple">示例行程</a-tag>
        <a-tag v-if="readonly" color="green">只读分享</a-tag>
        <a-tag v-if="tripData?.degraded" color="orange">降级结果</a-tag>

        <template v-if="readonly">
          <a-dropdown>
            <template #overlay>
              <a-menu>
                <a-menu-item key="ics" @click="downloadExport('ics')">加入日历 (.ics)</a-menu-item>
                <a-menu-item key="csv" @click="downloadExport('csv')">预算明细 (.csv)</a-menu-item>
                <a-menu-item key="print" @click="printTrip">打印 / 另存为 PDF</a-menu-item>
                <a-menu-item key="image" @click="exportAsImage">保存为图片 (.png)</a-menu-item>
              </a-menu>
            </template>
            <a-button>导出 / 打印 <DownOutlined /></a-button>
          </a-dropdown>
        </template>
        <template v-else-if="!editMode">
          <a-button @click="toggleEdit">编辑行程</a-button>
          <a-dropdown>
            <template #overlay>
              <a-menu>
                <a-menu-item key="ics" @click="downloadExport('ics')">加入日历 (.ics)</a-menu-item>
                <a-menu-item key="csv" @click="downloadExport('csv')">预算明细 (.csv)</a-menu-item>
                <a-menu-item key="print" @click="printTrip">打印 / 另存为 PDF</a-menu-item>
                <a-menu-item key="image" @click="exportAsImage">保存为图片 (.png)</a-menu-item>
              </a-menu>
            </template>
            <a-button>导出行程 <DownOutlined /></a-button>
          </a-dropdown>
          <a-button @click="shareTrip">分享</a-button>
        </template>
        <template v-else>
          <a-button type="primary" :loading="recalculating" @click="saveAndRecalculate">
            保存并重算
          </a-button>
          <a-button @click="cancelEdit">取消</a-button>
        </template>
      </a-space>
    </div>

    <div v-if="tripData" class="content-wrapper">
      <div class="side-nav">
        <a-affix :offset-top="24">
          <a-menu mode="inline" :selected-keys="[activeSection]" @click="scrollToSection">
            <a-menu-item key="overview">行程概览</a-menu-item>
            <a-menu-item key="budget">预算明细</a-menu-item>
            <a-menu-item key="map">景点地图</a-menu-item>
            <a-sub-menu key="days" title="每日行程">
              <a-menu-item v-for="(day, index) in tripData.days" :key="`day-${index}`">
                第{{ day.day_index + 1 }}天
              </a-menu-item>
            </a-sub-menu>
            <a-menu-item v-if="tripData.trace.length && !readonly" key="trace">执行轨迹</a-menu-item>
            <a-menu-item v-if="tripData.weather.length" key="weather">天气参考</a-menu-item>
          </a-menu>
        </a-affix>
      </div>

      <div class="main-content">
        <!-- 预算修复：超预算时这里说清楚「原来多少、现在多少、还差多少」 -->
        <a-alert
          v-if="tripData.repair?.applied"
          :type="tripData.repair.gap > 0 ? 'warning' : 'success'"
          show-icon
          class="top-alert"
          :message="
            tripData.repair.gap > 0
              ? `已自动降档到最低 ${tripData.repair.after} 元，仍超出 ${tripData.repair.gap} 元`
              : `已按预算自动降档：${tripData.repair.before} 元 → ${tripData.repair.after} 元`
          "
        >
          <template #description>
            <div class="repair-steps">
              <div v-for="(step, index) in tripData.repair.steps" :key="index">
                · {{ step.detail }}（省 {{ step.saved }} 元）
              </div>
              <div class="repair-note">
                降档顺序固定：换便宜酒店 → 换同区便宜餐厅 → 去非必去景点；必去景点不会被删。
              </div>
            </div>
          </template>
        </a-alert>
        <a-alert
          v-else-if="tripData.repair && tripData.repair.gap > 0"
          type="warning"
          show-icon
          class="top-alert"
          :message="`当前最低 ${tripData.repair.after} 元，比预算多 ${tripData.repair.gap} 元`"
          description="已没有更省的替换项：可以考虑加预算，或减少一天行程。"
        />
        <a-alert
          v-if="tripData.degraded"
          type="warning"
          show-icon
          class="top-alert"
          message="部分数据降级"
          description="某些节点的数据不可用，结果已标记为 degraded；请核对后再使用。"
        />
        <a-alert
          v-if="blockingIssues.length"
          type="error"
          show-icon
          class="top-alert"
          message="行程存在校验问题"
          :description="issueText(blockingIssues)"
        />
        <a-alert
          v-else-if="warningIssues.length"
          type="info"
          show-icon
          class="top-alert"
          message="提示"
          :description="issueText(warningIssues)"
        />

        <div class="top-info-section">
          <div class="left-info">
            <a-card id="overview" :title="`${tripData.request.city}旅行计划`" :bordered="false" class="overview-card">
              <div class="overview-list">
                <div class="overview-row">
                  <span class="overview-label">日期</span>
                  <span>{{ tripData.request.start_date }} 至 {{ tripData.request.end_date }}（{{ tripData.request.travel_days }} 天）</span>
                </div>
                <div class="overview-row">
                  <span class="overview-label">主题</span>
                  <span>{{ preferenceText }}</span>
                </div>
                <div class="overview-row">
                  <span class="overview-label">交通</span>
                  <span>{{ tripData.request.transportation }}</span>
                </div>
                <div class="overview-row">
                  <span class="overview-label">住宿</span>
                  <span>{{ tripData.request.accommodation }}</span>
                </div>
                <div v-if="meta" class="overview-row meta-row">
                  <span class="overview-label">记录</span>
                  <span class="mono">{{ meta.trip_id }} · {{ meta.request_id }}</span>
                </div>
                <div v-if="tripData.notes.length" class="overview-row">
                  <span class="overview-label">说明</span>
                  <span>{{ tripData.notes.join('；') }}</span>
                </div>
              </div>
            </a-card>

            <BudgetPanel :budget="tripData.budget" />
          </div>

          <div class="right-map">
            <a-card id="map" title="景点地图" :bordered="false" class="map-card">
              <div id="amap-container"></div>
              <p class="map-note">按天分段，步行/公交/驾车路线来自高德；规划失败的段用直线示意。</p>
            </a-card>
          </div>
        </div>

        <TraceTimeline v-if="!readonly" :trace="tripData.trace" />

        <a-card v-if="tripData.weather.length" id="weather" title="天气参考" :bordered="false" class="weather-section">
          <a-row :gutter="[12, 12]">
            <a-col v-for="weather in tripData.weather" :key="weather.date" :xs="24" :md="8">
              <div class="weather-card">
                <div class="weather-date">{{ weather.date }}</div>
                <div class="weather-main">
                  <span class="weather-icon">{{ weather.day_weather.includes('雨') ? '🌧️' : '☀️' }}</span>
                  <div>
                    <div class="weather-day">{{ weather.day_weather }} {{ weather.day_temp }}°C</div>
                    <div class="weather-night">夜间 {{ weather.night_weather }} {{ weather.night_temp }}°C</div>
                  </div>
                </div>
                <div class="weather-rain">降水概率 {{ weather.precipitation_prob }}% · {{ weather.source }}</div>
              </div>
            </a-col>
          </a-row>
        </a-card>

        <a-card title="每日行程" :bordered="false" class="days-card">
          <a-collapse v-model:activeKey="activeDays" accordion>
            <a-collapse-panel
              v-for="(day, index) in tripData.days"
              :key="index"
              :id="`day-${index}`"
            >
              <template #header>
                <div class="day-header">
                  <div>
                    <span class="day-title">第{{ day.day_index + 1 }}天</span>
                    <span class="day-date">{{ day.date }}</span>
                  </div>
                  <div class="day-header-right">
                    <a-tag v-if="day.theme" color="purple">{{ day.theme }}</a-tag>
                    <a-tag color="blue">{{ day.transport_mode }}</a-tag>
                  </div>
                </div>
              </template>

              <a-list
                :data-source="day.attractions"
                :grid="{ gutter: 16, column: 2 }"
                class="attraction-list"
              >
                <template #renderItem="{ item, index: attrIndex }">
                  <a-list-item>
                    <a-card :title="item.name" size="small" class="attraction-card">
                      <template #extra v-if="editMode">
                        <a-button
                          danger
                          size="small"
                          :disabled="day.attractions.length <= 1"
                          @click="deleteAttraction(day.day_index, attrIndex)"
                        >
                          删除
                        </a-button>
                      </template>

                      <div class="attraction-image-wrapper">
                        <img
                          :src="item.photo_url || getAttractionImage(item.name, attrIndex)"
                          :alt="item.name"
                          class="attraction-image"
                          @error="handleImageError"
                        />
                        <div class="attraction-index">{{ attrIndex + 1 }}</div>
                        <div v-if="item.must_see" class="must-see-badge">必去</div>
                      </div>

                      <div class="attraction-tags">
                        <a-tag color="blue">{{ item.area }}</a-tag>
                        <a-tag :color="item.ticket_price > 0 ? 'orange' : 'green'">
                          {{ item.ticket_price > 0 ? `¥${item.ticket_price}` : '免费' }}
                        </a-tag>
                        <a-tag color="cyan">{{ item.duration_min }} 分钟</a-tag>
                        <a-tag v-if="item.indoor" color="purple">室内</a-tag>
                        <a-tag color="default">步行强度 {{ item.walking_level }}/3</a-tag>
                      </div>

                      <p class="attraction-desc">{{ item.description || '暂无描述' }}</p>
                    </a-card>
                  </a-list-item>
                </template>
              </a-list>

              <div v-if="day.hotel" class="hotel-block">
                <div class="block-title">住宿建议</div>
                <div class="hotel-card">
                  <div>
                    <div class="hotel-name">{{ day.hotel.name }}</div>
                    <div class="hotel-meta">{{ day.hotel.tier }} · {{ day.hotel.area }}</div>
                  </div>
                  <div class="hotel-price">¥{{ day.hotel.price_per_night }}<span>/晚</span></div>
                </div>
              </div>

              <div class="meal-block">
                <div class="block-title">餐饮安排</div>
                <div class="meal-grid">
                  <div v-for="meal in day.meals" :key="`${meal.type}-${meal.restaurant_id}`" class="meal-item">
                    <div class="meal-type">{{ mealLabel(meal.type) }}</div>
                    <div class="meal-name">{{ meal.name }}</div>
                    <div class="meal-meta">{{ meal.area }} · 约 ¥{{ meal.avg_price }}</div>
                  </div>
                </div>
              </div>
            </a-collapse-panel>
          </a-collapse>
        </a-card>
      </div>
    </div>

    <a-empty v-else description="没有找到行程数据">
      <template #description>
        <span class="empty-text">暂无行程，请先回首页生成一份镇江计划</span>
      </template>
      <a-button type="primary" @click="goBack">返回首页</a-button>
    </a-empty>

    <a-back-top :visibility-height="300">
      <div class="back-top">↑</div>
    </a-back-top>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { DownOutlined } from '@ant-design/icons-vue'
import AMapLoader from '@amap/amap-jsapi-loader'
import html2canvas from 'html2canvas'
import BudgetPanel from '@/components/BudgetPanel.vue'
import TraceTimeline from '@/components/TraceTimeline.vue'
import { API_BASE_URL, createShareLink, fetchSharedTrip, recalculateTrip, saveTrip } from '@/services/api'
import type {
  RecalculatePlan,
  SharedTripResponse,
  TripPlanResponse,
  TripResult,
  ValidationIssue
} from '@/types'

interface TripMeta {
  trip_id: string
  request_id: string
  cached: boolean
  message: string
}

const router = useRouter()
const route = useRoute()
const tripData = ref<TripResult | null>(null)
const meta = ref<TripMeta | null>(null)
const isDemo = ref(false)
const editMode = ref(false)
const recalculating = ref(false)
const originalPlan = ref<TripResult | null>(null)
const activeSection = ref('overview')
const activeDays = ref<(string | number)[]>([0])
let map: any = null

// 只读分享：路由是 /t/:id 时，隐藏编辑/保存/追踪，只保留看和导出
const readonly = computed(() => route.path.startsWith('/t/'))
const savedTripId = ref('')

// 分享页不允许被搜索引擎收录：链接是私发给朋友的，不该进索引
function applyNoindex() {
  if (!readonly.value) return
  let tag = document.querySelector('meta[name="robots"]')
  if (!tag) {
    tag = document.createElement('meta')
    tag.setAttribute('name', 'robots')
    document.head.appendChild(tag)
  }
  tag.setAttribute('content', 'noindex,nofollow')
}

const preferenceText = computed(() => {
  const preferences = tripData.value?.request.preferences ?? []
  return preferences.length ? preferences.join(' / ') : '综合'
})

const blockingIssues = computed<ValidationIssue[]>(() =>
  (tripData.value?.validation.issues ?? []).filter((issue) => issue.severity === 'blocking')
)

const warningIssues = computed<ValidationIssue[]>(() =>
  (tripData.value?.validation.issues ?? []).filter((issue) => issue.severity === 'warning')
)

function issueText(issues: ValidationIssue[]): string {
  return issues.slice(0, 3).map((issue) => issue.message).join('；')
}

// 分享页：凭 URL 里的令牌拉公开数据；失败就提示链接失效，不自动跳首页
async function loadSharedTrip(): Promise<boolean> {
  const tripId = String(route.params.id || '')
  const token = String(route.query.token || '')
  if (!tripId || !token) {
    message.error('分享链接不完整，缺少令牌')
    return false
  }
  try {
    const payload: SharedTripResponse = await fetchSharedTrip(tripId, token)
    tripData.value = payload.data
    meta.value = { trip_id: payload.trip_id, request_id: '', cached: false, message: '只读分享' }
    savedTripId.value = payload.trip_id
    return true
  } catch (error: any) {
    message.error(error?.message || '分享链接无效或已被撤销')
    return false
  }
}

// 生成（或复用）分享链接并复制到剪贴板。
// 快照过期后保存过的行程才有分享入口，所以这里也提示「先保存」
async function shareTrip() {
  const tripId = meta.value?.trip_id || savedTripId.value
  if (!tripId) {
    message.warning('请先生成行程')
    return
  }
  try {
    // 分享的前提是「已经在我的行程里」：先静默保存一次，
    // 已经保存过时后端是幂等的（upsert）；快照过期才会失败，那时 createShareLink 会给准确报错
    try {
      await saveTrip(tripId)
    } catch {
      /* 交给下一步报错 */
    }
    const payload = await createShareLink(tripId)
    const url = `${window.location.origin}${payload.share_path}`
    try {
      await navigator.clipboard.writeText(url)
      message.success('分享链接已复制（只读，任何人可看）')
    } catch {
      // 剪贴板不可用（非 HTTPS / 权限被拒）时至少把链接显示出来
      message.info(`分享链接：${url}`, 10)
    }
  } catch (error: any) {
    message.error(error?.message || '生成分享链接失败，请先保存行程')
  }
}

// 导出走「已保存的行程」：先静默保存（幂等），再让浏览器直接下载。
// 分享页没有 cookie，所以带上 URL 里的令牌。
async function downloadExport(kind: 'ics' | 'csv') {
  const tripId = meta.value?.trip_id || savedTripId.value
  if (!tripId) {
    message.warning('请先生成行程')
    return
  }
  if (!readonly.value) {
    try {
      await saveTrip(tripId)
    } catch (error: any) {
      // 快照过期（超过 1 小时）就保存不了，此时下载也一定是 404，直接提示重生成
      message.error(error?.message || '行程已过期，请重新生成后再导出')
      return
    }
  }
  const token = String(route.query.token || '')
  const query = readonly.value && token ? `?token=${encodeURIComponent(token)}` : ''
  window.location.href =
    `${API_BASE_URL}/api/v1/trips/${encodeURIComponent(tripId)}/export.${kind}${query}`
}

// 打印视图：靠 @media print 把导航/地图/执行轨迹藏掉，用户自己「另存为 PDF」
function printTrip() {
  window.print()
}

onMounted(async () => {
  applyNoindex()

  if (readonly.value) {
    const ok = await loadSharedTrip()
    if (!ok) return
  } else {
    let response: TripPlanResponse | null = null
    const raw = sessionStorage.getItem('tripResponse')

    try {
      if (raw) {
        response = JSON.parse(raw) as TripPlanResponse
      } else if (route.query.demo === '1') {
        const demoResponse = await fetch(`${import.meta.env.BASE_URL}demo-trip.json`)
        if (demoResponse.ok) {
          response = (await demoResponse.json()) as TripPlanResponse
          isDemo.value = true
        }
      }
    } catch (error) {
      console.error('读取行程缓存失败', error)
      message.error('读取行程缓存失败，请回首页重新生成')
      return
    }

    if (!response?.data) return
    tripData.value = response.data
    meta.value = {
      trip_id: response.trip_id,
      request_id: response.request_id,
      cached: response.cached,
      message: response.message
    }
  }

  await nextTick()
  await initMap()
})

onBeforeUnmount(() => {
  if (map) {
    map.destroy()
    map = null
  }
})

function goBack() {
  router.push('/')
}

function scrollToSection({ key }: { key: string }) {
  activeSection.value = key
  const element = document.getElementById(key)
  if (element) element.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function toggleEdit() {
  if (!tripData.value) return
  editMode.value = true
  originalPlan.value = JSON.parse(JSON.stringify(tripData.value))
  message.info('编辑模式：可以删除景点，保存时会重新校验并重算预算')
}

function cancelEdit() {
  if (originalPlan.value) {
    tripData.value = JSON.parse(JSON.stringify(originalPlan.value))
  }
  editMode.value = false
  message.info('已取消编辑')
}

function deleteAttraction(dayIndex: number, attrIndex: number) {
  if (!tripData.value) return
  const day = tripData.value.days[dayIndex]
  if (!day) return
  if (day.attractions.length <= 1) {
    message.warning('每天至少保留一个景点')
    return
  }
  day.attractions.splice(attrIndex, 1)
}

function buildRecalculatePlan(): RecalculatePlan {
  if (!tripData.value) throw new Error('缺少行程数据')
  return {
    days: tripData.value.days.map((day) => {
      return {
        date: day.date,
        attraction_ids: day.attractions.map((item) => item.id),
        // 1 天行程没有酒店，这里传 null；多日行程后端会用 HOTEL_REQUIRED_FOR_NIGHTS 拦下
        hotel_id: day.hotel?.id ?? null,
        meals: day.meals.map((meal) => ({
          type: meal.type,
          restaurant_id: meal.restaurant_id
        })),
        transport_mode: day.transport_mode,
        theme: day.theme
      }
    }),
    notes: tripData.value.notes
  }
}

async function saveAndRecalculate() {
  if (!tripData.value || !meta.value) {
    message.error('缺少行程记录，请回首页重新生成')
    return
  }

  recalculating.value = true
  try {
    const response = await recalculateTrip(meta.value.trip_id, buildRecalculatePlan())
    if (!response.success || !response.data) {
      throw new Error(response.message || '重算失败')
    }
    tripData.value = response.data
    meta.value = {
      trip_id: response.trip_id,
      request_id: response.request_id,
      cached: response.cached,
      message: response.message
    }
    sessionStorage.setItem('tripResponse', JSON.stringify(response))
    editMode.value = false
    originalPlan.value = null
    await nextTick()
    await initMap()
    message.success(`预算已重算：¥${response.data.budget.total}`)
  } catch (error: any) {
    message.error(error?.message || '重算失败')
  } finally {
    recalculating.value = false
  }
}

function mealLabel(type: string): string {
  return {
    breakfast: '早餐',
    lunch: '午餐',
    dinner: '晚餐'
  }[type] || type
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

// 配图直接用后端给的 photo_url（高德实景图直链，随行程一起返回，不再单独请求）。
// 没有图就走渐变占位：宁可显示占位，也不挂一张别处的图。
function getAttractionImage(name: string, index: number): string {
  const colors = [
    ['#667eea', '#764ba2'],
    ['#f093fb', '#f5576c'],
    ['#4facfe', '#00f2fe'],
    ['#43e97b', '#38f9d7'],
    ['#fa709a', '#fee140']
  ]
  const [start, end] = colors[index % colors.length]
  const safeName = escapeHtml(name)
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="480" height="300">
    <defs>
      <linearGradient id="g${index}" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stop-color="${start}" />
        <stop offset="100%" stop-color="${end}" />
      </linearGradient>
    </defs>
    <rect width="480" height="300" fill="url(#g${index})" />
    <text x="50%" y="50%" dominant-baseline="middle" text-anchor="middle"
      font-family="sans-serif" font-size="26" font-weight="700" fill="white">${safeName}</text>
  </svg>`
  return `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`
}

function handleImageError(event: Event) {
  const image = event.target as HTMLImageElement
  image.src =
    'data:image/svg+xml;charset=UTF-8,' +
    encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" width="480" height="300"><rect width="480" height="300" fill="#f0f0f0"/><text x="50%" y="50%" dominant-baseline="middle" text-anchor="middle" font-family="sans-serif" font-size="18" fill="#999">图片加载失败</text></svg>'
    )
}

function formatDistance(distance: number): string {
  if (!Number.isFinite(distance) || distance <= 0) return '距离未知'
  return distance < 1000 ? `${Math.round(distance)} 米` : `${(distance / 1000).toFixed(1)} 公里`
}

function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '耗时未知'
  const minutes = Math.max(1, Math.round(seconds / 60))
  if (minutes < 60) return `${minutes} 分钟`
  return `${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分`
}

function routeModeLabel(mode: string): string {
  if (mode === '公共交通') return '公交'
  if (mode === '打车' || mode === '自驾') return '驾车'
  if (mode === '步行') return '步行'
  return '步行参考'
}

function normalizeRoutePath(path: any[]): [number, number][] {
  const points = (path || [])
    .filter((point) => point && Number.isFinite(point.lng) && Number.isFinite(point.lat))
    .map((point) => [point.lng, point.lat] as [number, number])
  return points.filter(
    (point, index) =>
      index === 0 ||
      point[0] !== points[index - 1][0] ||
      point[1] !== points[index - 1][1]
  )
}

function transferRoutePath(plan: any): [number, number][] {
  const raw: any[] = []
  for (const segment of plan?.segments || []) {
    if (segment.transit?.path) raw.push(...segment.transit.path)
    for (const step of segment.walking?.steps || []) {
      if (step.path) raw.push(...step.path)
    }
  }
  return normalizeRoutePath(raw)
}

function planSegment(
  AMap: any,
  mode: string,
  from: [number, number],
  to: [number, number],
  fromName = '',
  toName = ''
): Promise<{ path: [number, number][]; distance: number; time: number } | null> {
  const plugin: Record<string, string> = {
    步行: 'Walking',
    打车: 'Driving',
    自驾: 'Driving',
    公共交通: 'Transfer',
    混合: 'Walking'
  }
  const pluginName = plugin[mode] || 'Walking'

  return new Promise((resolve) => {
    try {
      if (pluginName === 'Transfer') {
        const transfer = new AMap.Transfer({
          city: '镇江市',
          cityd: '镇江市',
          hideMarkers: true
        })
        const start = fromName
          ? { keyword: fromName, city: '镇江市' }
          : new AMap.LngLat(from[0], from[1])
        const end = toName
          ? { keyword: toName, city: '镇江市' }
          : new AMap.LngLat(to[0], to[1])
        transfer.search([start, end], (status: string, result: any) => {
            if (status !== 'complete' || !result?.plans?.length) {
              resolve(null)
              return
            }
            const plan = result.plans[0]
            const path = transferRoutePath(plan)
            if (path.length < 2) {
              resolve(null)
              return
            }
            resolve({
              path,
              distance: Number(plan.distance) || 0,
              time: Number(plan.time) || 0
            })
          }
        )
        return
      }

      const Router = AMap[pluginName]
      if (!Router) {
        resolve(null)
        return
      }
      const router = new Router({ hideMarkers: true })
      router.search(
        [new AMap.LngLat(from[0], from[1]), new AMap.LngLat(to[0], to[1])],
        (status: string, result: any) => {
          if (status !== 'complete' || !result?.routes?.length) {
            resolve(null)
            return
          }
          const route = result.routes[0]
          const path = normalizeRoutePath(
            (route.steps || []).flatMap((step: any) => step.path || [])
          )
          if (path.length < 2) {
            resolve(null)
            return
          }
          resolve({
            path,
            distance: Number(route.distance) || 0,
            time: Number(route.time) || 0
          })
        }
      )
    } catch (error) {
      console.error('路线规划失败', error)
      resolve(null)
    }
  })
}

async function initMap() {
  if (!tripData.value) return
  const key = import.meta.env.VITE_AMAP_WEB_JS_KEY
  if (!key) {
    message.warning('未配置 VITE_AMAP_WEB_JS_KEY，地图暂不可用')
    return
  }

  try {
    // AMap JS API 2.0 的 Web 服务（路线规划/POI 等）需要安全密钥，
    // 且必须在 JS API 脚本加载前设置。
    const securityJsCode = import.meta.env.VITE_AMAP_SECURITY_JS_CODE
    if (securityJsCode) {
      ;(window as any)._AMapSecurityConfig = { securityJsCode }
    } else {
      console.warn('未配置 VITE_AMAP_SECURITY_JS_CODE，AMap 路径规划可能失败')
      message.warning('未配置高德安全密钥，路径规划可能失败')
    }

    const AMap = await AMapLoader.load({
      key,
      version: '2.0',
      plugins: [
        'AMap.Marker',
        'AMap.Polyline',
        'AMap.InfoWindow',
        'AMap.Text',
        'AMap.Walking',
        'AMap.Driving',
        'AMap.Transfer'
      ]
    })

    if (map) map.destroy()
    const allAttractions = tripData.value.days.flatMap((day) =>
      day.attractions.map((attraction) => ({ ...attraction, day_index: day.day_index }))
    )
    const first = allAttractions[0]
    const center = first ? [first.lng, first.lat] : [119.44, 32.2]

    map = new AMap.Map('amap-container', {
      zoom: 12,
      center,
      viewMode: '3D'
    })

    const markers: any[] = []
    allAttractions.forEach((attraction, index) => {
      if (!attraction.lat || !attraction.lng) return
      const marker = new AMap.Marker({
        position: [attraction.lng, attraction.lat],
        title: attraction.name,
        label: {
          content: `<div class="amap-label">${index + 1}</div>`,
          offset: new AMap.Pixel(0, -28)
        }
      })
      const content = `
        <div class="amap-info">
          <h4>${escapeHtml(attraction.name)}</h4>
          <p>${escapeHtml(attraction.area)} · ¥${attraction.ticket_price} · ${attraction.duration_min} 分钟</p>
          <p>${escapeHtml(attraction.description || '')}</p>
          <p class="amap-info-day">第 ${attraction.day_index + 1} 天</p>
        </div>`
      const infoWindow = new AMap.InfoWindow({ content, offset: new AMap.Pixel(0, -30) })
      marker.on('click', () => infoWindow.open(map, marker.getPosition()))
      markers.push(marker)
    })
    map.add(markers)
    if (markers.length) map.setFitView(markers)

    const dayColors = ['#667eea', '#e67e22', '#27ae60', '#8e44ad', '#16a085', '#d35400', '#2c3e50']
    for (const [dayIndex, day] of tripData.value.days.entries()) {
      const waypoints = day.attractions
        .filter((item) => item.lat && item.lng)
        .map((item) => ({
          point: [item.lng, item.lat] as [number, number],
          name: item.name
        }))
      if (waypoints.length < 2) continue

      const color = dayColors[dayIndex % dayColors.length]
      for (let index = 0; index < waypoints.length - 1; index += 1) {
        const from = waypoints[index].point
        const to = waypoints[index + 1].point
        // Serial on purpose: the JS route plugins share a QPS budget.
        const route = await planSegment(
          AMap,
          day.transport_mode,
          from,
          to,
          waypoints[index].name,
          waypoints[index + 1].name
        )
        const path = route?.path?.length ? route.path : [from, to]
        const hasRoute = Boolean(route?.path?.length)

        const polyline = new AMap.Polyline({
          path,
          strokeColor: color,
          strokeWeight: 4,
          strokeOpacity: hasRoute ? 0.85 : 0.55,
          strokeStyle: hasRoute ? 'solid' : 'dashed',
          strokeDasharray: hasRoute ? undefined : [6, 6],
          showDir: true
        })
        map.add(polyline)

        const mid = path[Math.floor(path.length / 2)]
        const modeLabel = routeModeLabel(day.transport_mode)
        const labelText = hasRoute && route
          ? `${modeLabel} ${formatDistance(route.distance)} · ${formatDuration(route.time)}`
          : '路线规划失败 · 直线示意'
        const label = new AMap.Text({
          text: labelText,
          position: mid,
          anchor: 'center',
          zIndex: 150,
          style: {
            'background-color': 'rgba(255,255,255,0.94)',
            'border': '1px solid #d9d9e3',
            'border-radius': '6px',
            'padding': '2px 6px',
            'font-size': '11px',
            'color': '#4b4b5a',
            'box-shadow': '0 2px 6px rgba(0,0,0,0.08)'
          }
        })
        map.add(label)
      }
    }
  } catch (error) {
    console.error('地图加载失败', error)
    message.warning('地图加载失败，行程文字内容仍可正常使用')
  }
}

async function createExportCanvas(): Promise<HTMLCanvasElement> {
  const element = document.querySelector('.main-content') as HTMLElement | null
  if (!element) throw new Error('未找到内容区域')

  const container = document.createElement('div')
  container.style.width = `${element.offsetWidth}px`
  container.style.backgroundColor = '#f5f7fa'
  container.style.padding = '20px'
  container.innerHTML = element.innerHTML

  const mapCanvas = document.querySelector('#amap-container canvas') as HTMLCanvasElement | null
  if (mapCanvas) {
    try {
      const snapshot = mapCanvas.toDataURL('image/png')
      const target = container.querySelector('#amap-container')
      if (target) {
        target.innerHTML = `<img src="${snapshot}" style="width:100%;height:100%;object-fit:cover;" />`
      }
    } catch {
      // Tainted canvas is not fatal; export without the map.
    }
  }

  container.style.position = 'absolute'
  container.style.left = '-10000px'
  container.style.top = '0'
  document.body.appendChild(container)
  try {
    return await html2canvas(container, {
      backgroundColor: '#f5f7fa',
      scale: 2,
      logging: false,
      useCORS: true
    })
  } finally {
    document.body.removeChild(container)
  }
}

async function exportAsImage() {
  try {
    message.loading({ content: '正在生成图片…', key: 'export', duration: 0 })
    const canvas = await createExportCanvas()
    const link = document.createElement('a')
    link.download = `镇江行程_${Date.now()}.png`
    link.href = canvas.toDataURL('image/png')
    link.click()
    message.success({ content: '图片已导出', key: 'export' })
  } catch (error: any) {
    message.error({ content: `导出失败：${error?.message || error}`, key: 'export' })
  }
}
</script>

<style scoped>
.result-container {
  min-height: 100vh;
  padding: 28px 20px 60px;
  background: linear-gradient(135deg, #f4f6fb 0%, #dfe5f3 100%);
}

.page-header {
  max-width: 1400px;
  margin: 0 auto 22px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.back-button {
  border-radius: 10px;
  font-weight: 500;
}

.content-wrapper {
  max-width: 1400px;
  margin: 0 auto;
  display: flex;
  gap: 22px;
  align-items: flex-start;
}

.side-nav {
  width: 220px;
  flex-shrink: 0;
}

.side-nav :deep(.ant-menu) {
  border-radius: 14px;
  box-shadow: 0 6px 18px rgba(38, 50, 90, 0.08);
}

.side-nav :deep(.ant-menu-item) {
  margin: 4px 8px;
  border-radius: 8px;
}

.side-nav :deep(.ant-menu-item-selected) {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: #fff;
}

.main-content {
  flex: 1;
  min-width: 0;
}

.top-alert {
  margin-bottom: 16px;
  border-radius: 12px;
}

.top-info-section {
  display: flex;
  gap: 18px;
  align-items: stretch;
}

.left-info {
  flex: 0 0 420px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.right-map {
  flex: 1;
  min-width: 0;
}

.overview-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.overview-row {
  display: flex;
  gap: 12px;
  color: #333;
  font-size: 14px;
  line-height: 1.6;
}

.overview-label {
  flex-shrink: 0;
  color: #8c8c8c;
  min-width: 62px;
}

.meta-row {
  padding-top: 8px;
  border-top: 1px dashed #eee;
}

.mono {
  color: #8c8c8c;
  font-family: Consolas, Monaco, monospace;
  font-size: 12px;
  word-break: break-all;
}

.map-card {
  height: 100%;
  min-height: 520px;
}

.map-card :deep(.ant-card-body) {
  height: calc(100% - 57px);
  padding: 0;
  display: flex;
  flex-direction: column;
}

#amap-container {
  flex: 1;
  min-height: 460px;
  width: 100%;
}

.map-note {
  margin: 0;
  padding: 8px 14px;
  color: #999;
  font-size: 12px;
  border-top: 1px solid #f0f0f0;
}

.attraction-list {
  margin-top: 8px;
}

.attraction-card {
  height: 100%;
  overflow: hidden;
}

.attraction-image-wrapper {
  position: relative;
  margin: -4px -4px 12px;
  overflow: hidden;
  border-radius: 10px;
}

.attraction-image {
  width: 100%;
  height: 180px;
  object-fit: cover;
  transition: transform 0.3s ease;
}

.attraction-card:hover .attraction-image {
  transform: scale(1.04);
}

.attraction-index {
  position: absolute;
  top: 10px;
  left: 10px;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, #667eea, #764ba2);
  color: #fff;
  font-weight: 700;
}

.must-see-badge {
  position: absolute;
  top: 10px;
  right: 10px;
  padding: 3px 9px;
  border-radius: 999px;
  background: rgba(255, 77, 79, 0.92);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
}

.attraction-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}

.attraction-tags :deep(.ant-tag) {
  margin: 0;
}

.attraction-desc {
  margin: 0;
  color: #595959;
  font-size: 13px;
  line-height: 1.7;
}

.hotel-block,
.meal-block {
  margin-top: 18px;
}

.block-title {
  margin-bottom: 10px;
  color: #333;
  font-weight: 600;
}

.hotel-card {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 14px;
  padding: 14px 16px;
  border: 1px solid #dbe4ff;
  border-radius: 12px;
  background: linear-gradient(135deg, #f2f6ff 0%, #ffffff 100%);
}

.hotel-name {
  color: #1d39c4;
  font-weight: 600;
}

.hotel-meta {
  margin-top: 4px;
  color: #8c8c8c;
  font-size: 12px;
}

.hotel-price {
  color: #1d39c4;
  font-size: 22px;
  font-weight: 700;
}

.hotel-price span {
  font-size: 12px;
  font-weight: 400;
  color: #8c8c8c;
}

.meal-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
}

.meal-item {
  padding: 12px;
  border: 1px solid #f0f0f0;
  border-radius: 10px;
  background: #fff;
}

.meal-type {
  color: #fa8c16;
  font-size: 12px;
  font-weight: 600;
}

.meal-name {
  margin-top: 4px;
  color: #333;
  font-size: 14px;
}

.meal-meta {
  margin-top: 4px;
  color: #999;
  font-size: 12px;
}

.weather-section {
  margin-top: 20px;
}

.weather-card {
  padding: 14px;
  border-radius: 12px;
  background: linear-gradient(135deg, #f0f9ff 0%, #e6f7ff 100%);
  border: 1px solid #d6ecff;
}

.weather-date {
  color: #00796b;
  font-weight: 600;
  text-align: center;
}

.weather-main {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 12px;
  margin-top: 10px;
}

.weather-icon {
  font-size: 30px;
}

.weather-day {
  color: #005f56;
  font-weight: 600;
}

.weather-night {
  margin-top: 4px;
  color: #5c8f89;
  font-size: 12px;
}

.weather-rain {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed #b7e4e0;
  color: #5c8f89;
  font-size: 12px;
  text-align: center;
}

.day-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  width: 100%;
}

.day-title {
  margin-right: 10px;
  color: #333;
  font-size: 17px;
  font-weight: 600;
}

.day-date {
  color: #999;
  font-size: 13px;
}

.day-header-right {
  display: flex;
  gap: 6px;
}

.days-card {
  margin-top: 20px;
}

.empty-text {
  color: #999;
}

.back-top {
  width: 46px;
  height: 46px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, #667eea, #764ba2);
  color: #fff;
  font-size: 22px;
  box-shadow: 0 6px 18px rgba(102, 126, 234, 0.4);
}

:deep(.ant-card) {
  border-radius: 14px;
  box-shadow: 0 6px 18px rgba(38, 50, 90, 0.06);
}

:deep(.ant-card-head) {
  background: linear-gradient(135deg, #667eea, #764ba2);
  color: #fff;
  border-radius: 14px 14px 0 0;
}

:deep(.ant-card-head-title) {
  color: #fff;
}

:deep(.ant-card-head-title span) {
  color: #fff;
}

:deep(.ant-collapse) {
  border: none;
  background: transparent;
}

:deep(.ant-collapse-item) {
  margin-bottom: 14px;
  border: 1px solid #ececf4;
  border-radius: 12px;
  overflow: hidden;
}

:deep(.ant-collapse-header) {
  background: #fafbff;
  padding: 14px 18px !important;
}

:deep(.ant-collapse-content-box) {
  padding: 18px;
}

:deep(.amap-label) {
  padding: 3px 8px;
  border-radius: 4px;
  background: #667eea;
  color: #fff;
  font-size: 12px;
  font-weight: 600;
}

:deep(.amap-info h4) {
  margin: 0 0 8px;
}

:deep(.amap-info p) {
  margin: 4px 0;
  font-size: 12px;
}

:deep(.amap-info-day) {
  color: #667eea;
  font-weight: 600;
}

@media (max-width: 1100px) {
  .top-info-section {
    flex-direction: column;
  }

  .left-info {
    flex-basis: auto;
    width: 100%;
  }

  .map-card {
    min-height: 420px;
  }

  #amap-container {
    min-height: 360px;
  }
}

@media (max-width: 900px) {
  .content-wrapper {
    flex-direction: column;
  }

  .side-nav {
    display: none;
  }

  .main-content {
    width: 100%;
  }
}

@media (max-width: 768px) {
  .result-container {
    padding: 18px 10px 40px;
  }

  .attraction-list :deep(.ant-list-item) {
    width: 100% !important;
  }

  .meal-grid {
    grid-template-columns: 1fr;
  }

  .page-header {
    align-items: flex-start;
  }
}
/* ── paper journal skin ───────────────────────────────────────────── */
.result-container {
  min-height: 100vh;
  padding: 30px 24px 64px;
  background:
    radial-gradient(circle at 8% 4%, rgba(177, 139, 82, 0.1), transparent 28%),
    radial-gradient(circle at 92% 8%, rgba(47, 90, 74, 0.07), transparent 24%),
    var(--paper);
  color: var(--ink);
}

.page-header {
  max-width: 1400px;
  margin: 0 auto 24px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--line);
}

.back-button {
  border-color: var(--line) !important;
  border-radius: 2px !important;
  background: transparent !important;
  color: var(--ink-soft) !important;
  font-size: 12px;
}

.page-header :deep(.ant-btn) {
  border-color: var(--line);
  border-radius: 2px;
  background: transparent;
  color: var(--ink-soft);
  box-shadow: none;
}

.page-header :deep(.ant-btn-primary) {
  border-color: var(--pine);
  background: var(--pine);
  color: var(--surface);
}

.page-header :deep(.ant-btn-primary:hover) {
  background: var(--pine-deep);
}

.page-header :deep(.ant-tag) {
  border-color: var(--line);
  border-radius: 1px;
  background: var(--surface-soft);
  color: var(--ink-soft);
  font-size: 10px;
  letter-spacing: 0.06em;
}

.content-wrapper {
  gap: 28px;
}

.side-nav {
  width: 190px;
}

.side-nav :deep(.ant-menu) {
  padding: 8px 0;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--surface);
  box-shadow: none;
}

.side-nav :deep(.ant-menu-item),
.side-nav :deep(.ant-menu-submenu-title) {
  margin: 2px 8px;
  border-radius: 2px;
  color: var(--ink-soft);
  font-size: 12px;
  letter-spacing: 0.04em;
}

.side-nav :deep(.ant-menu-item-selected) {
  background: var(--pine) !important;
  color: var(--surface) !important;
}

.side-nav :deep(.ant-menu-submenu-selected > .ant-menu-submenu-title) {
  color: var(--pine);
}

.side-nav :deep(.ant-menu-sub) {
  background: transparent;
}

.side-nav :deep(.ant-menu-sub .ant-menu-item) {
  padding-left: 28px !important;
  font-size: 11px;
}

.main-content {
  min-width: 0;
}

.top-info-section {
  gap: 20px;
}

.left-info {
  flex: 0 0 390px;
  gap: 20px;
}

.top-alert {
  border: 1px solid var(--line);
  border-radius: 3px;
  background: var(--surface-soft);
}

.top-info-section :deep(.ant-card),
.weather-section,
.days-card {
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--surface);
  box-shadow: none;
}

.top-info-section :deep(.ant-card-head),
.weather-section :deep(.ant-card-head),
.days-card :deep(.ant-card-head) {
  min-height: 52px;
  padding: 0 20px;
  border-bottom: 1px solid var(--line-soft);
  background: transparent !important;
}

.top-info-section :deep(.ant-card-head-title),
.weather-section :deep(.ant-card-head-title),
.days-card :deep(.ant-card-head-title) {
  color: var(--ink) !important;
  font-family: var(--serif);
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

.top-info-section :deep(.ant-card-body),
.weather-section :deep(.ant-card-body),
.days-card :deep(.ant-card-body) {
  padding: 20px;
}

.overview-card {
  position: relative;
}

.overview-card::after {
  content: '镇';
  position: absolute;
  right: 14px;
  bottom: 4px;
  color: rgba(47, 90, 74, 0.04);
  font-family: var(--serif);
  font-size: 92px;
  line-height: 1;
  pointer-events: none;
}

.overview-list {
  position: relative;
  z-index: 1;
  gap: 0;
}

.overview-row {
  align-items: baseline;
  padding: 9px 0;
  border-bottom: 1px dotted var(--line-soft);
  color: var(--ink-soft);
  font-size: 13px;
  line-height: 1.6;
}

.overview-row:last-child {
  border-bottom: 0;
}

.overview-label {
  min-width: 42px;
  color: var(--muted);
  font-size: 10px;
  letter-spacing: 0.12em;
}

.meta-row {
  border-top: 0;
}

.mono {
  color: var(--muted);
  font-size: 10px;
}

.map-card {
  min-height: 540px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--surface);
  box-shadow: none;
}

.map-card :deep(.ant-card-body) {
  padding: 0;
}

#amap-container {
  min-height: 480px;
  background: #e9e4d9;
}

.map-note {
  padding: 9px 16px;
  border-top: 1px solid var(--line-soft);
  background: var(--surface-soft);
  color: var(--muted);
  font-size: 10px;
  letter-spacing: 0.03em;
}

.attraction-list {
  margin-top: 2px;
}

.attraction-list :deep(.ant-list-item) {
  padding: 2px;
}

.attraction-card {
  border: 1px solid var(--line-soft);
  border-radius: 3px;
  background: var(--surface);
  box-shadow: none;
}

.attraction-card :deep(.ant-card-head) {
  min-height: 48px;
  padding: 0 15px;
  border-bottom: 1px solid var(--line-soft);
  background: transparent;
}

.attraction-card :deep(.ant-card-head-title) {
  color: var(--ink);
  font-family: var(--serif);
  font-size: 17px;
  letter-spacing: 0.06em;
}

.attraction-card :deep(.ant-card-body) {
  padding: 12px 15px 15px;
}

.attraction-image-wrapper {
  margin: 0 0 12px;
  border-radius: 2px;
}

.attraction-image {
  height: 185px;
  filter: saturate(0.82) contrast(0.96);
}

.attraction-index {
  top: 9px;
  left: 9px;
  width: 26px;
  height: 26px;
  border-radius: 1px;
  background: var(--cinnabar);
  font-family: var(--serif);
  font-size: 12px;
}

.must-see-badge {
  border-radius: 1px;
  background: var(--cinnabar);
  font-size: 10px;
  letter-spacing: 0.08em;
}

.attraction-tags {
  gap: 4px;
  margin-bottom: 9px;
}

.attraction-tags :deep(.ant-tag) {
  margin: 0;
  border-color: var(--line-soft);
  border-radius: 1px;
  background: var(--surface-soft);
  color: var(--ink-soft);
  font-size: 10px;
}

.attraction-desc {
  color: var(--ink-soft);
  font-size: 12px;
  line-height: 1.75;
}

.hotel-block,
.meal-block {
  margin-top: 16px;
}

.block-title {
  margin-bottom: 8px;
  color: var(--muted);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.16em;
}

.hotel-card {
  padding: 13px 15px;
  border: 1px solid var(--line-soft);
  border-radius: 2px;
  background: var(--surface-soft);
}

.hotel-name {
  color: var(--pine-deep);
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
}

.hotel-meta {
  color: var(--muted);
  font-size: 11px;
}

.hotel-price {
  color: var(--cinnabar);
  font-family: var(--serif);
  font-size: 20px;
}

.hotel-price span {
  color: var(--muted);
}

.meal-grid {
  gap: 8px;
}

.meal-item {
  padding: 11px 13px;
  border: 1px solid var(--line-soft);
  border-radius: 2px;
  background: var(--surface-soft);
}

.meal-type {
  color: var(--cinnabar);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.1em;
}

.meal-name {
  color: var(--ink);
  font-family: var(--serif);
  font-size: 14px;
}

.meal-meta {
  color: var(--muted);
  font-size: 10px;
}

.weather-section {
  margin-top: 20px;
}

.weather-card {
  height: 100%;
  padding: 15px;
  border: 1px solid var(--line-soft);
  border-radius: 2px;
  background: var(--surface-soft);
}

.weather-date {
  color: var(--muted);
  font-size: 10px;
  font-weight: 400;
  letter-spacing: 0.08em;
}

.weather-icon {
  font-size: 25px;
  filter: grayscale(0.35);
}

.weather-day {
  color: var(--ink);
  font-family: var(--serif);
  font-size: 16px;
}

.weather-night,
.weather-rain {
  color: var(--muted);
  font-size: 10px;
}

.weather-rain {
  border-top: 1px dotted var(--line);
}

.day-header {
  align-items: baseline;
}

.day-title {
  color: var(--ink);
  font-family: var(--serif);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.06em;
}

.day-date {
  color: var(--muted);
  font-size: 11px;
}

.day-header :deep(.ant-tag) {
  border-color: var(--line);
  border-radius: 1px;
  background: var(--surface-soft);
  color: var(--ink-soft);
  font-size: 10px;
}

.days-card :deep(.ant-collapse) {
  border: 0;
  background: transparent;
}

.days-card :deep(.ant-collapse-item) {
  margin-bottom: 12px;
  border: 1px solid var(--line-soft);
  border-radius: 2px;
  overflow: hidden;
  background: var(--surface);
}

.days-card :deep(.ant-collapse-item:last-child) {
  margin-bottom: 0;
}

.days-card :deep(.ant-collapse-header) {
  padding: 14px 16px !important;
  background: var(--surface-soft);
}

.days-card :deep(.ant-collapse-content-box) {
  padding: 16px;
}

.days-card :deep(.ant-collapse-expand-icon) {
  color: var(--pine);
}

.back-top {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  background: var(--pine);
  box-shadow: none;
  font-family: var(--serif);
  font-size: 18px;
}

.empty-text {
  color: var(--muted);
}

@media (max-width: 1100px) {
  .left-info {
    flex-basis: auto;
    width: 100%;
  }

  .map-card {
    min-height: 440px;
  }

  #amap-container {
    min-height: 380px;
  }
}

@media (max-width: 768px) {
  .result-container {
    padding: 18px 12px 44px;
  }

  .top-info-section :deep(.ant-card-body),
  .weather-section :deep(.ant-card-body),
  .days-card :deep(.ant-card-body) {
    padding: 14px;
  }

  .meal-grid {
    grid-template-columns: 1fr;
  }

  .day-header {
    align-items: flex-start;
  }

  .day-header-right {
    flex-wrap: wrap;
  }
}
.result-container :deep(.ant-card-head-title),
.result-container :deep(.ant-card-head-title span) {
  color: var(--ink) !important;
  font-family: var(--serif);
}

:deep(.amap-label) {
  border-radius: 1px;
  background: var(--cinnabar);
  font-family: var(--serif);
}

:deep(.amap-info h4) {
  font-family: var(--serif);
  color: var(--ink);
}

:deep(.amap-info-day) {
  color: var(--cinnabar);
}

/* 预算修复明细：每步一行，字号小一点，别抢行程本身的注意力 */
.repair-steps {
  font-size: 13px;
  line-height: 1.7;
}

.repair-note {
  margin-top: 6px;
  color: #8c8c8c;
  font-size: 12px;
}

/* 打印视图：PDF 走系统打印，比截图清晰、文字可选中，也不用引后端 PDF 库。
   把导航、地图、执行轨迹这些「屏幕上才有意义」的东西藏掉。 */
@media print {
  .page-header,
  .side-nav,
  .right-map,
  .back-button,
  #trace {
    display: none !important;
  }
  .result-container {
    background: #fff !important;
    padding: 0 !important;
  }
  .content-wrapper,
  .main-content {
    display: block !important;
    padding: 0 !important;
    margin: 0 !important;
  }
  :deep(.ant-card) {
    break-inside: avoid;
    box-shadow: none !important;
    border: 1px solid #e5e5e5 !important;
  }
}
</style>
