<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Refresh, Close } from "@element-plus/icons-vue";

type Row = Record<string, any>;

const props = defineProps<{
  data: Row;
  available: Row[];
  maps: Record<string, Map<number, Row>>;
  any: (a: string) => boolean;
  money: string;
}>();

const emit = defineEmits(["close", "reload", "detail", "navigate"]);

function jump(payload: Record<string, any>) {
  if (document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  }
  emit("navigate", payload);
}

const rootEl = ref<HTMLElement>();
const paused = ref(false);
const nowStr = ref("");
const freshIds = ref<number[]>([]);
const freshIn = ref(false);
const freshOut = ref(false);

let clockTimer: number | undefined;
let pollTimer: number | undefined;
let freshTimer: number | undefined;

function updateClock() {
  nowStr.value = new Date(Date.now() + 28800000)
    .toISOString()
    .replace("T", " ")
    .slice(0, 19);
}

const catalog = computed(
  () => new Map<number, Row>(props.data.items.map((r: Row) => [r.id, r])),
);
const rooms = computed(
  () => new Map<number, string>(props.data.warehouses.map((r: Row) => [r.id, r.name])),
);

const recentEntries = computed<Row[]>(() =>
  (props.data.entries as Row[]).slice(0, 18),
);

const inboundCount = computed(
  () =>
    recentEntries.value.filter((r) => ["期初", "入库", "移入"].includes(r.kind))
      .length,
);
const outboundCount = computed(
  () => recentEntries.value.filter((r) => ["领用", "移出"].includes(r.kind)).length,
);

function todayStr() {
  return new Date(Date.now() + 28800000).toISOString().slice(0, 10);
}
function daysBetween(expiry: string, today: string) {
  return Math.round(
    (Date.parse(expiry + "T00:00:00Z") - Date.parse(today + "T00:00:00Z")) /
      86400000,
  );
}

const alerts = computed(() => {
  const today = todayStr();
  return (props.data.balances as Row[])
    .filter((r) => r.expiry)
    .map(
      (r) =>
        ({
          ...r,
          item: catalog.value.get(r.item_id),
          room: rooms.value.get(r.warehouse_id),
          days: daysBetween(r.expiry, today),
        }) as Row,
    )
    .filter((r) => r.days <= 30)
    .sort((a, b) => a.days - b.days);
});

const warehouseStats = computed(() => {
  const list = (props.data.warehouses as Row[])
    .filter((w) => props.available.some((s) => s.warehouse_id === w.id))
    .map((w) => {
      const rows = (props.data.balances as Row[]).filter(
        (b) => b.warehouse_id === w.id,
      );
      const cents = rows.reduce((s, r) => {
        if (!r.amount) return s;
        const [a = "0", b = ""] = String(r.amount).split(".");
        return s + BigInt(a + b.padEnd(2, "0").slice(0, 2));
      }, 0n);
      return {
        id: w.id,
        name: w.name,
        count: rows.length,
        skus: new Set(rows.map((r) => r.item_id)).size,
        cents,
      };
    });
  const totalCount = list.reduce((s, w) => s + w.count, 0) || 1;
  const totalCents = list.reduce((s, w) => s + w.cents, 0n);
  const useAmt = props.any("amount") && totalCents > 0n;
  return list.map((w) => {
    const pct = useAmt
      ? Number((w.cents * 1000n) / totalCents) / 10
      : Math.round((w.count * 1000) / totalCount) / 10;
    const amtText =
      "¥ " +
      (w.cents / 100n).toLocaleString("zh-CN") +
      "." +
      String(w.cents % 100n).padStart(2, "0");
    return { ...w, pct, amtText, useAmt };
  });
});

watch(
  () => (props.data.entries as Row[]).map((r) => r.id),
  (next, prev) => {
    if (!prev?.length) return;
    const prevSet = new Set(prev);
    const added = next.filter((id) => !prevSet.has(id));
    if (added.length) {
      const addedRows = (props.data.entries as Row[]).filter((r) =>
        added.includes(r.id),
      );
      freshIds.value = added;
      freshIn.value = addedRows.some((r) => Number(r.qty) > 0);
      freshOut.value = addedRows.some((r) => Number(r.qty) < 0);
      if (freshTimer) window.clearTimeout(freshTimer);
      freshTimer = window.setTimeout(() => {
        freshIds.value = [];
        freshIn.value = false;
        freshOut.value = false;
      }, 4000);
    }
  },
);

function onKeydown(e: KeyboardEvent) {
  if (e.key === "Escape") emit("close");
}

function onFullscreenChange() {
  // Keep overlay open even if browser exits native fullscreen via Esc unless user clicks close
}

onMounted(async () => {
  updateClock();
  clockTimer = window.setInterval(updateClock, 1000);
  pollTimer = window.setInterval(() => {
    if (!paused.value) emit("reload");
  }, 6000);
  window.addEventListener("keydown", onKeydown);
  document.addEventListener("fullscreenchange", onFullscreenChange);
  try {
    if (rootEl.value?.requestFullscreen && !document.fullscreenElement) {
      await rootEl.value.requestFullscreen();
    }
  } catch {
    // Fallback to fixed viewport overlay when fullscreen is blocked
  }
});

onBeforeUnmount(() => {
  window.clearInterval(clockTimer);
  window.clearInterval(pollTimer);
  window.clearTimeout(freshTimer);
  window.removeEventListener("keydown", onKeydown);
  document.removeEventListener("fullscreenchange", onFullscreenChange);
  if (document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  }
});

function closeScreen() {
  if (document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  }
  emit("close");
}
</script>

<template>
  <div
    ref="rootEl"
    class="bigscreen"
    :class="{ paused }"
    role="dialog"
    aria-modal="true"
    aria-label="智慧仓储实时大屏"
  >
    <header class="bs-head">
      <div class="bs-title">
        <span class="live-dot" aria-hidden="true" />
        <div>
          <h1>JQ 智慧仓储实时运行看板</h1>
          <small>每 6 秒自动同步最新出入库与库存态势</small>
        </div>
      </div>

      <div class="bs-controls">
        <time class="bs-clock">{{ nowStr }} (北京)</time>
        <button type="button" class="bs-btn" @click="paused = !paused">
          {{ paused ? "继续轮询" : "暂停轮询" }}
        </button>
        <button type="button" class="bs-btn" @click="emit('reload')">
          <Refresh />立即刷新
        </button>
        <button type="button" class="bs-btn exit" @click="closeScreen">
          <Close />退出大屏
        </button>
      </div>
    </header>

    <section class="bs-kpis" aria-label="核心库存指标">
      <div class="kpi">
        <span>物资档案</span>
        <strong>{{ data.items.length }}</strong>
      </div>
      <div class="kpi">
        <span>在库库房</span>
        <strong>{{ warehouseStats.length }}</strong>
      </div>
      <div class="kpi">
        <span>在库明细</span>
        <strong>{{ data.balances.length }}</strong>
      </div>
      <div class="kpi">
        <span>近期流水</span>
        <strong>{{ data.entries.length }}</strong>
      </div>
      <div class="kpi" v-if="any('amount')">
        <span>{{ data.balances.some((r: Row) => r.amount === undefined) ? "可见金额" : "库存总额" }}</span>
        <strong>{{ money }}</strong>
      </div>
      <div class="kpi warn">
        <span>有效期预警</span>
        <strong>{{ alerts.length }}</strong>
      </div>
    </section>

    <div class="bs-grid">
      <!-- 左侧：实时出入库流动画廊 -->
      <section class="bs-card stream-card" aria-label="实时出入库动态">
        <div class="card-head">
          <h2>实时出入库动态流</h2>
          <div class="card-head-right">
            <div class="flow-legend">
              <span class="in-pill">入库 / 期初 / 移入 ({{ inboundCount }})</span>
              <span class="out-pill">领用 / 移出 ({{ outboundCount }})</span>
            </div>
            <button
              v-if="any('entries')"
              type="button"
              class="card-detail-btn"
              @click="jump({ target: 'flows' })"
            >
              详情 →
            </button>
          </div>
        </div>

        <div class="lanes" aria-hidden="true">
          <div class="lane lane-in" :class="{ active: freshIn }">
            <span class="lane-tag">INBOUND →</span>
            <div class="track">
              <span class="packet" />
              <span class="packet p2" />
              <span class="packet p3" />
            </div>
            <span class="lane-dest">入库上架</span>
          </div>
          <div class="lane lane-out" :class="{ active: freshOut }">
            <span class="lane-dest">领用 / 调出</span>
            <div class="track">
              <span class="packet" />
              <span class="packet p2" />
              <span class="packet p3" />
            </div>
            <span class="lane-tag">← OUTBOUND</span>
          </div>
        </div>

        <div class="feed" role="region" aria-label="实时流水列表" tabindex="0">
          <TransitionGroup name="feed-slide" tag="div" class="feed-list">
            <div
              v-for="r in recentEntries"
              :key="r.id"
              class="feed-row"
              :class="{
                is_in: Number(r.qty) > 0,
                is_out: Number(r.qty) < 0,
                fresh: freshIds.includes(r.id),
                clickable: any('entries'),
              }"
              @click="
                any('entries') &&
                  jump({ target: 'flows', search: r.document || 'QC-' + r.id })
              "
            >
              <span class="kind-badge">{{ r.kind }}</span>
              <div class="feed-main">
                <b>
                  {{ catalog.get(r.item_id)?.name }}
                  <small>{{ catalog.get(r.item_id)?.spec }}</small>
                </b>
                <p>
                  {{ rooms.get(r.warehouse_id) }} / {{ r.location }}
                  <template v-if="r.document"> · {{ r.document }}</template>
                  <template v-if="r.recipient"> · 领用: {{ r.recipient }}</template>
                </p>
              </div>
              <div class="feed-qty">
                <strong>
                  {{ Number(r.qty) > 0 ? "+" : "" }}{{ Number(r.qty) }}
                  {{ catalog.get(r.item_id)?.unit }}
                </strong>
                <small>{{ (r.occurred || r.created).replace("T", " ").slice(5, 16) }}</small>
              </div>
            </div>
          </TransitionGroup>
        </div>
      </section>

      <!-- 右侧：分仓占比 & 有效期雷达 -->
      <div class="bs-side">
        <section class="bs-card wh-card">
          <div class="card-head">
            <h2>分仓实时占比</h2>
            <div class="card-head-right">
              <small>{{ warehouseStats.length }} 个库房</small>
              <button
                type="button"
                class="card-detail-btn"
                @click="jump({ target: 'balances' })"
              >
                详情 →
              </button>
            </div>
          </div>
          <div class="wh-bars">
            <button
              type="button"
              v-for="w in warehouseStats"
              :key="w.id"
              class="wh-row"
              @click="jump({ target: 'balances', warehouseId: w.id })"
            >
              <div class="wh-meta">
                <b>{{ w.name }}</b>
                <span>
                  {{ w.count }} 条 · {{ w.skus }} 种
                  <template v-if="w.useAmt"> · {{ w.amtText }}</template>
                </span>
              </div>
              <div class="wh-track">
                <div
                  class="wh-fill"
                  :style="{ width: Math.max(w.pct > 0 ? 4 : 0, w.pct) + '%' }"
                />
              </div>
            </button>
          </div>
        </section>

        <section class="bs-card alert-card">
          <div class="card-head">
            <h2>有效期风险预警（30天内 / 已过期）</h2>
            <div class="card-head-right">
              <small>{{ alerts.length }} 项</small>
              <button
                type="button"
                class="card-detail-btn"
                @click="jump({ target: 'balances', health: 'risk' })"
              >
                详情 →
              </button>
            </div>
          </div>
          <div class="alert-list" v-if="alerts.length">
            <button
              type="button"
              v-for="a in alerts"
              :key="a.id"
              class="alert-row"
              @click="emit('detail', a)"
            >
              <div>
                <b>{{ a.item?.name }}</b>
                <small>{{ a.room }} / {{ a.location }} · 批号 {{ a.batch || "—" }}</small>
              </div>
              <span :class="a.days < 0 ? 'exp-tag' : 'near-tag'">
                {{ a.days < 0 ? "已过期 " + Math.abs(a.days) + "天" : "剩余 " + a.days + "天" }}
              </span>
            </button>
          </div>
          <p v-else class="bs-empty">当前无 30 天内临期或过期批次</p>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.bigscreen {
  position: fixed;
  inset: 0;
  z-index: 2000;
  background: radial-gradient(circle at 12% 10%, #134e4a 0%, #0b2428 45%, #07171b 100%);
  color: #e6f6f4;
  display: flex;
  flex-direction: column;
  padding: 18px 24px;
  gap: 16px;
  overflow: auto;
}
.bs-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(140, 225, 184, 0.22);
  border-radius: 14px;
  padding: 12px 18px;
}
.bs-title {
  display: flex;
  align-items: center;
  gap: 12px;
}
.bs-title h1 {
  color: white;
  font-size: 20px;
  margin: 0;
}
.bs-title small {
  color: #9ed3cb;
}
.live-dot {
  width: 12px;
  height: 12px;
  border-radius: 999px;
  background: #34d399;
  box-shadow: 0 0 0 4px rgba(52, 211, 153, 0.22);
}
@media (prefers-reduced-motion: no-preference) {
  .bigscreen:not(.paused) .live-dot {
    animation: pulse-dot 2s ease-in-out infinite;
  }
}
@keyframes pulse-dot {
  0%, 100% {
    transform: scale(1);
    opacity: 1;
  }
  50% {
    transform: scale(1.22);
    opacity: 0.7;
  }
}
.bs-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.bs-clock {
  font-variant-numeric: tabular-nums;
  background: rgba(0, 0, 0, 0.28);
  padding: 7px 12px;
  border-radius: 8px;
  color: #a7f3d0;
  font-weight: 600;
}
.bs-btn {
  background: rgba(255, 255, 255, 0.11);
  color: white;
  border: 1px solid rgba(255, 255, 255, 0.2);
  padding: 8px 13px;
}
.bs-btn:hover {
  background: rgba(255, 255, 255, 0.2);
}
.bs-btn.exit {
  background: rgba(239, 68, 68, 0.2);
  border-color: rgba(248, 113, 113, 0.45);
}
.bs-kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
}
.kpi {
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(140, 225, 184, 0.18);
  border-radius: 12px;
  padding: 12px 16px;
}
.kpi span {
  font-size: 12px;
  color: #9ecfc8;
}
.kpi strong {
  color: #5eead4;
  font-size: 24px;
  margin-top: 4px;
}
.kpi.warn strong {
  color: #fbbf24;
}
.bs-grid {
  display: grid;
  grid-template-columns: 1.4fr 1fr;
  gap: 16px;
  flex: 1;
  min-height: 0;
}
.bs-side {
  display: grid;
  grid-template-rows: minmax(0, 0.98fr) minmax(0, 1.02fr);
  gap: 14px;
  min-height: 0;
  overflow: hidden;
}
.bs-card {
  background: rgba(255, 255, 255, 0.055);
  border: 1px solid rgba(140, 225, 184, 0.18);
  border-radius: 14px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.card-head h2 {
  margin: 0;
  font-size: 16px;
  color: white;
}
.card-head-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.card-detail-btn {
  padding: 3px 10px;
  font-size: 12px;
  font-weight: 500;
  border-radius: 999px;
  background: rgba(45, 212, 191, 0.14);
  color: #5eead4;
  border: 1px solid rgba(94, 234, 212, 0.35);
  white-space: nowrap;
  flex: none;
}
.card-detail-btn:hover {
  background: rgba(45, 212, 191, 0.28);
  color: #ffffff;
  border-color: rgba(153, 246, 228, 0.65);
}
.card-head small {
  color: #98cbc4;
}
.flow-legend {
  display: flex;
  gap: 8px;
  font-size: 12px;
}
.in-pill {
  background: rgba(16, 185, 129, 0.2);
  color: #6ee7b7;
  padding: 3px 9px;
  border-radius: 999px;
}
.out-pill {
  background: rgba(245, 158, 11, 0.2);
  color: #fcd34d;
  padding: 3px 9px;
  border-radius: 999px;
}
.lanes {
  display: grid;
  gap: 8px;
  margin-bottom: 12px;
}
.lane {
  display: flex;
  align-items: center;
  gap: 10px;
  background: rgba(0, 0, 0, 0.24);
  border-radius: 10px;
  padding: 8px 12px;
  font-size: 12px;
}
.lane-tag {
  font-weight: 700;
  letter-spacing: 0.5px;
  flex: none;
}
.lane-in .lane-tag {
  color: #34d399;
}
.lane-out .lane-tag {
  color: #fbbf24;
}
.lane-dest {
  color: #b7ded8;
  flex: none;
}
.track {
  flex: 1;
  height: 8px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.08);
  position: relative;
  overflow: hidden;
}
.packet {
  position: absolute;
  top: 1px;
  width: 36px;
  height: 6px;
  border-radius: 999px;
  opacity: 0.85;
}
.lane-in .packet {
  background: linear-gradient(90deg, transparent, #34d399);
  left: -40px;
}
.lane-out .packet {
  background: linear-gradient(270deg, transparent, #fbbf24);
  right: -40px;
}
@media (prefers-reduced-motion: no-preference) {
  .bigscreen:not(.paused) .lane-in.active .packet {
    animation: flow-right 1.6s linear infinite;
  }
  .bigscreen:not(.paused) .lane-out.active .packet {
    animation: flow-left 1.6s linear infinite;
  }
  .bigscreen:not(.paused) .lane.active .packet.p2 {
    animation-delay: 0.5s;
  }
  .bigscreen:not(.paused) .lane.active .packet.p3 {
    animation-delay: 1s;
  }
  .bigscreen:not(.paused) .feed-row.fresh {
    animation: flash-new 1.3s ease-in-out 2;
  }
}
@keyframes flash-new {
  0%, 100% {
    background: rgba(16, 185, 129, 0.24);
    border-color: #34d399;
  }
  50% {
    background: rgba(45, 212, 191, 0.42);
    border-color: #a7f3d0;
  }
}
@keyframes flow-right {
  0% {
    transform: translateX(0);
    opacity: 0;
  }
  15%, 85% {
    opacity: 1;
  }
  100% {
    transform: translateX(540px);
    opacity: 0;
  }
}
@keyframes flow-left {
  0% {
    transform: translateX(0);
    opacity: 0;
  }
  15%, 85% {
    opacity: 1;
  }
  100% {
    transform: translateX(-540px);
    opacity: 0;
  }
}
.feed {
  flex: 1;
  overflow: auto;
  min-height: 220px;
}
.feed-list {
  display: grid;
  gap: 8px;
}
.feed-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.045);
  border: 1px solid rgba(255, 255, 255, 0.08);
  transition: transform 0.25s ease, background-color 0.25s ease, border-color 0.25s ease;
}
.feed-row.clickable {
  cursor: pointer;
}
.feed-row.clickable:hover {
  background: rgba(255, 255, 255, 0.1);
  border-color: rgba(94, 234, 212, 0.32);
}
.feed-row.fresh {
  border-color: #34d399;
  background: rgba(16, 185, 129, 0.24);
}
.kind-badge {
  flex: none;
  padding: 4px 8px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
}
.is_in .kind-badge {
  background: rgba(16, 185, 129, 0.22);
  color: #6ee7b7;
}
.is_out .kind-badge {
  background: rgba(245, 158, 11, 0.22);
  color: #fcd34d;
}
.feed-main {
  flex: 1;
  min-width: 0;
}
.feed-main b {
  display: block;
  color: white;
  font-size: 14px;
}
.feed-main b small {
  color: #9ecfc8;
  font-weight: 400;
  margin-left: 6px;
}
.feed-main p {
  margin: 2px 0 0;
  font-size: 12px;
  color: #93c1bb;
}
.feed-qty {
  text-align: right;
  flex: none;
}
.feed-qty strong {
  font-size: 15px;
  margin: 0;
  color: #5eead4;
}
.is_out .feed-qty strong {
  color: #fbbf24;
}
.feed-qty small {
  color: #8ab8b2;
  font-size: 11px;
}
.feed-slide-enter-active {
  transition: transform 0.35s ease, opacity 0.35s ease;
}
.feed-slide-enter-from {
  opacity: 0;
  transform: translateY(-10px);
}
.wh-bars {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-width: thin;
  scrollbar-color: rgba(94, 234, 212, 0.35) transparent;
  padding-right: 4px;
}
.wh-row {
  display: block;
  width: 100%;
  text-align: left;
  padding: 4px 8px;
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid transparent;
  color: inherit;
  flex: none;
}
.wh-row:hover {
  background: rgba(255, 255, 255, 0.1);
  border-color: rgba(94, 234, 212, 0.3);
}
.wh-meta {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  margin-bottom: 3px;
  gap: 8px;
}
.wh-meta b {
  color: white;
}
.wh-meta span {
  color: #9ecfc8;
  font-variant-numeric: tabular-nums;
}
.wh-track {
  height: 5px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.1);
  overflow: hidden;
}
.wh-fill {
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #2dd4bf, #38bdf8);
  transition: width 0.35s ease;
}
.alert-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-width: thin;
  scrollbar-color: rgba(94, 234, 212, 0.35) transparent;
  padding-right: 4px;
}
.alert-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  text-align: left;
  padding: 9px 11px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.08);
  color: white;
  flex: none;
}
.alert-row:hover {
  background: rgba(255, 255, 255, 0.12);
}
.alert-row b {
  display: block;
  font-size: 13px;
}
.alert-row small {
  color: #9ecfc8;
  font-size: 12px;
}
.exp-tag,
.near-tag {
  flex: none;
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 6px;
  font-weight: 600;
}
.exp-tag {
  background: rgba(239, 68, 68, 0.25);
  color: #fca5a5;
}
.near-tag {
  background: rgba(245, 158, 11, 0.25);
  color: #fcd34d;
}
.bs-empty {
  color: #9ecfc8;
  text-align: center;
  margin: 18px 0;
}
@media (max-width: 960px) {
  .bs-grid {
    grid-template-columns: 1fr;
  }
  .bs-side {
    display: flex;
    flex-direction: column;
    overflow: visible;
  }
}
</style>
