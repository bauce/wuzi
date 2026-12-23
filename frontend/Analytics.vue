<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElOption, ElSelect } from "element-plus";
import { Download, Search } from "@element-plus/icons-vue";
import ItemBatchPicker from "./ItemBatchPicker.vue";
import { downloadFile } from "./fileHelpers";

type Row = Record<string, any>;

const props = defineProps<{
  data: Row;
  api: (path: string, body?: Row) => Promise<any>;
}>();

const todayStr = () => new Date(Date.now() + 28800000).toISOString().slice(0, 10);
const startDate = ref(todayStr().slice(0, 7) + "-01");
const endDate = ref(todayStr());
const warehouseId = ref<number>(0);
const categoryId = ref<number>(0);
const direction = ref("ALL");
const kind = ref("ALL");
const itemKw = ref("");
const pickedItems = ref<Row[]>([]);
const pickerOpen = ref(false);
const activeTab = ref<"time" | "item">("time");
const loading = ref(false);
const result = ref<Row | null>(null);
const selectedItemIds = ref<Set<number>>(new Set());

const warehouses = computed<Row[]>(() => props.data.warehouses || []);
const categories = computed<Row[]>(() => props.data.categories || []);

function buildQuery(forExportItem = false) {
  const qs = new URLSearchParams();
  if (startDate.value) qs.set("start_date", startDate.value);
  if (endDate.value) qs.set("end_date", endDate.value);
  if (warehouseId.value) qs.set("warehouse_id", String(warehouseId.value));
  if (categoryId.value) qs.set("category_id", String(categoryId.value));
  if (direction.value !== "ALL") qs.set("direction", direction.value);
  if (kind.value !== "ALL") qs.set("kind", kind.value);
  if (itemKw.value.trim()) qs.set("item_kw", itemKw.value.trim());
  const ids = forExportItem && selectedItemIds.value.size
    ? [...selectedItemIds.value]
    : pickedItems.value.map((x) => x.id);
  if (ids.length) qs.set("item_ids", ids.join(","));
  return qs.toString();
}

async function fetchAnalytics() {
  loading.value = true;
  try {
    result.value = await props.api(`analytics?${buildQuery()}`);
  } finally {
    loading.value = false;
  }
}

function setPreset(mode: "month" | "last_month" | "last30" | "last60" | "all") {
  const now = new Date(Date.now() + 28800000);
  if (mode === "month") {
    startDate.value = todayStr().slice(0, 7) + "-01";
    endDate.value = todayStr();
  } else if (mode === "last_month") {
    const first = new Date(now.getUTCFullYear(), now.getUTCMonth() - 1, 1);
    const last = new Date(now.getUTCFullYear(), now.getUTCMonth(), 0);
    startDate.value = first.toISOString().slice(0, 10);
    endDate.value = last.toISOString().slice(0, 10);
  } else if (mode === "last30" || mode === "last60") {
    const days = mode === "last30" ? 30 : 60;
    startDate.value = new Date(Date.now() + 28800000 - days * 86400000).toISOString().slice(0, 10);
    endDate.value = todayStr();
  } else {
    startDate.value = "";
    endDate.value = "";
  }
  fetchAnalytics();
}

function onPickedItems(arr: Row[]) {
  pickedItems.value = arr;
  fetchAnalytics();
}

function toggleItemSel(id: number, on: boolean) {
  const next = new Set(selectedItemIds.value);
  if (on) next.add(id);
  else next.delete(id);
  selectedItemIds.value = next;
}

const maxTrend = computed(() => {
  const arr = (result.value?.trend || []) as Row[];
  return Math.max(1, ...arr.flatMap((t) => [Number(t.in_qty || 0), Number(t.out_qty || 0)]));
});

const maxCat = computed(() => {
  const arr = (result.value?.category_stats || []) as Row[];
  return Math.max(1, ...arr.map((x) => Number(x.out_amt || x.out_qty || 0)));
});

const fmt = (v: any) => {
  const n = Number(v || 0);
  return Number.isFinite(n) ? n.toFixed(2).replace(/\.00$/, "") : "0";
};

onMounted(fetchAnalytics);
</script>

<template>
  <div class="bar">
    <h1>数据分析</h1>
    <div class="head-actions">
      <button type="button" @click="downloadFile(`/api/export/analytics/by-time?${buildQuery()}`, '出入库分析_按时间.xlsx')">
        <Download />按时间导出出入库内容
      </button>
      <button type="button" class="primary" @click="downloadFile(`/api/export/analytics/by-item?${buildQuery(true)}`, '出入库分析_按品名.xlsx')">
        <Download />按品名导出出入情况{{ selectedItemIds.size ? ` (${selectedItemIds.size})` : "" }}
      </button>
    </div>
  </div>

  <section class="panel an-panel">
    <div class="an-filters">
      <input v-model="startDate" type="date" class="ctl" />
      <span class="sep">至</span>
      <input v-model="endDate" type="date" class="ctl" />
      <button type="button" class="chip" @click="setPreset('month')">本月</button>
      <button type="button" class="chip" @click="setPreset('last_month')">上月</button>
      <button type="button" class="chip" @click="setPreset('last30')">近30天</button>
      <button type="button" class="chip" @click="setPreset('last60')">近60天</button>
      <button type="button" class="chip" @click="setPreset('all')">全部</button>

      <ElSelect v-model="warehouseId" placeholder="全部库房" style="width: 150px">
        <ElOption :value="0" label="全部库房" />
        <ElOption v-for="w in warehouses" :key="w.id" :label="w.name" :value="w.id" />
      </ElSelect>
      <ElSelect v-model="categoryId" filterable placeholder="全部分类" style="width: 170px">
        <ElOption :value="0" label="全部分类" />
        <ElOption v-for="c in categories" :key="c.id" :label="c.path" :value="c.id" />
      </ElSelect>
      <select v-model="direction" class="ctl">
        <option value="ALL">全部方向</option>
        <option value="IN">仅入库</option>
        <option value="OUT">仅出库</option>
      </select>
      <select v-model="kind" class="ctl">
        <option value="ALL">全部类型</option>
        <option v-for="k in ['期初', '入库', '领用', '移出', '移入', '盘盈', '盘亏', '报废']" :key="k">{{ k }}</option>
      </select>
      <input v-model="itemKw" placeholder="品名/编码关键词" class="ctl" style="width: 150px" @keyup.enter="fetchAnalytics" />
      <button type="button" @click="pickerOpen = true">
        指定品名{{ pickedItems.length ? ` (${pickedItems.length})` : "" }}
      </button>
      <button v-if="pickedItems.length" type="button" class="chip" @click="pickedItems = []; fetchAnalytics()">清空品名</button>
      <button type="button" class="primary" :disabled="loading" @click="fetchAnalytics">
        <Search />查询分析
      </button>
    </div>

    <template v-if="result">
      <div class="kpi-grid contain-region">
        <div class="kpi">
          <span class="k-label">流水笔数 / 涉及品名</span>
          <strong class="k-val">{{ result.kpi.tx_count }} / {{ result.kpi.item_count }}</strong>
          <small>{{ result.filter_desc }}</small>
        </div>
        <div class="kpi ok">
          <span class="k-label">区间入库总量</span>
          <strong class="k-val">{{ fmt(result.kpi.in_qty) }}</strong>
          <small v-if="result.has_amount">金额 ¥{{ Number(result.kpi.in_amount || 0).toFixed(2) }}</small>
        </div>
        <div class="kpi warn">
          <span class="k-label">区间出库总量</span>
          <strong class="k-val">{{ fmt(result.kpi.out_qty) }}</strong>
          <small v-if="result.has_amount">金额 ¥{{ Number(result.kpi.out_amount || 0).toFixed(2) }}</small>
        </div>
        <div class="kpi acc">
          <span class="k-label">净变动数量</span>
          <strong class="k-val">{{ result.kpi.net_qty >= 0 ? "+" : "" }}{{ fmt(result.kpi.net_qty) }}</strong>
          <small>入库 − 出库</small>
        </div>
      </div>

      <div class="chart-grid contain-region">
        <div class="chart-card">
          <h3>出入库数量日趋势</h3>
          <div v-if="result.trend.length" class="bar-chart">
            <div v-for="t in result.trend.slice(-24)" :key="t.date" class="col" :title="`${t.date} 入:${t.in_qty} 出:${t.out_qty}`">
              <div class="pair">
                <i class="in" :style="{ height: `${Math.round((t.in_qty / maxTrend) * 100)}%` }"></i>
                <i class="out" :style="{ height: `${Math.round((t.out_qty / maxTrend) * 100)}%` }"></i>
              </div>
              <span>{{ t.date.slice(5) }}</span>
            </div>
          </div>
          <p v-else class="empty-sm">暂无趋势数据</p>
          <div class="legend">
            <span><i class="in"></i>入库</span>
            <span><i class="out"></i>出库</span>
          </div>
        </div>

        <div class="chart-card">
          <h3>各部门 / 分类消耗排行</h3>
          <div v-if="result.category_stats.length" class="rank-list">
            <div v-for="c in result.category_stats.slice(0, 8)" :key="c.name" class="rank-row">
              <span class="r-name" :title="c.name">{{ c.name }}</span>
              <div class="r-track">
                <i :style="{ width: `${Math.round(((c.out_amt || c.out_qty) / maxCat) * 100)}%` }"></i>
              </div>
              <span class="r-val">{{ result.has_amount ? `¥${Number(c.out_amt || 0).toFixed(2)}` : fmt(c.out_qty) }}</span>
            </div>
          </div>
          <p v-else class="empty-sm">暂无消耗数据</p>
        </div>
      </div>

      <div class="tabs sub-tabs">
        <button :class="{ current: activeTab === 'time' }" @click="activeTab = 'time'">
          按出入库时间明细（{{ result.details.length }}）
        </button>
        <button :class="{ current: activeTab === 'item' }" @click="activeTab = 'item'">
          按品名出入汇总（{{ result.item_summary.length }}）
        </button>
      </div>

      <div v-if="activeTab === 'time'" tabindex="0" role="region" aria-label="按时间出入库明细" class="table-wrapper">
        <table class="tbl">
          <thead>
            <tr>
              <th>时间</th><th>单据编号</th><th>类型</th><th>库房</th><th>品名</th><th>规格</th>
              <th class="num">变动量</th>
              <th v-if="result.has_amount" class="num">单价</th>
              <th v-if="result.has_amount" class="num">金额</th>
              <th>领用/经办人</th><th>用途/备注</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in result.details.slice(0, 300)" :key="m.id">
              <td class="mono">{{ m.time }}</td>
              <td class="mono">{{ m.document }}</td>
              <td><span class="kind-pill" :class="m.qty >= 0 ? 'kp-in' : 'kp-out'">{{ m.kind }}</span></td>
              <td>{{ m.warehouse_name }}</td>
              <td><b>{{ m.name }}</b></td>
              <td>{{ m.spec }}</td>
              <td class="num" :class="m.qty >= 0 ? 'txt-in' : 'txt-out'">{{ m.qty > 0 ? "+" : "" }}{{ fmt(m.qty) }}</td>
              <td v-if="result.has_amount" class="num">{{ Number(m.cost || 0).toFixed(2) }}</td>
              <td v-if="result.has_amount" class="num">{{ Number(m.abs_amount || 0).toFixed(2) }}</td>
              <td>{{ m.recipient || m.operator }}</td>
              <td class="clip" :title="m.purpose || m.note">{{ m.purpose || m.note || "—" }}</td>
            </tr>
            <tr v-if="!result.details.length"><td colspan="11" class="empty-sm">无匹配流水</td></tr>
          </tbody>
        </table>
      </div>

      <div v-else tabindex="0" role="region" aria-label="按品名出入库汇总" class="table-wrapper">
        <table class="tbl">
          <thead>
            <tr>
              <th style="width: 38px">选</th>
              <th>编码</th><th>品名</th><th>规格型号</th><th>单位</th><th>部门/分类</th>
              <th class="num">入库量</th>
              <th v-if="result.has_amount" class="num">入库额</th>
              <th class="num">出库量</th>
              <th v-if="result.has_amount" class="num">出库额</th>
              <th class="num">净变动</th>
              <th class="num">当前库存</th>
              <th class="num">笔数</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in result.item_summary" :key="s.item_id">
              <td>
                <input
                  type="checkbox"
                  :checked="selectedItemIds.has(s.item_id)"
                  @change="toggleItemSel(s.item_id, ($event.target as HTMLInputElement).checked)"
                />
              </td>
              <td class="mono">{{ s.code }}</td>
              <td><b>{{ s.name }}</b></td>
              <td>{{ s.spec }}</td>
              <td>{{ s.unit }}</td>
              <td>{{ s.dept_name || s.category_name }}</td>
              <td class="num txt-in">{{ fmt(s.in_qty) }}</td>
              <td v-if="result.has_amount" class="num">¥{{ Number(s.in_amount || 0).toFixed(2) }}</td>
              <td class="num txt-out">{{ fmt(s.out_qty) }}</td>
              <td v-if="result.has_amount" class="num">¥{{ Number(s.out_amount || 0).toFixed(2) }}</td>
              <td class="num">{{ s.net_qty >= 0 ? "+" : "" }}{{ fmt(s.net_qty) }}</td>
              <td class="num">{{ fmt(s.current_stock) }}</td>
              <td class="num">{{ s.tx_count }}</td>
            </tr>
            <tr v-if="!result.item_summary.length"><td colspan="13" class="empty-sm">无匹配汇总数据</td></tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>

  <ItemBatchPicker
    v-model="pickerOpen"
    title="指定分析品名（可多选）"
    :items="data.items || []"
    :categories="categories"
    :balances="data.balances || []"
    :preselected-ids="pickedItems.map((x) => x.id)"
    @confirm="onPickedItems"
  />
</template>

<style scoped>
.head-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.head-actions button svg { width: 15px; }
.an-panel { padding: 18px 20px; }
.an-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 16px;
}
.ctl { min-height: 36px; padding: 5px 10px; margin-top: 0; font-size: 13px; }
.sep { color: #698183; font-size: 13px; }
.chip {
  background: #eff5f4;
  color: #1f4f4a;
  padding: 6px 10px;
  font-size: 12.5px;
  min-height: 34px;
}
.contain-region {
  content-visibility: auto;
  contain-intrinsic-size: auto 260px;
}
@supports not (content-visibility: auto) {
  .contain-region { contain: layout style paint; }
}
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
.kpi {
  background: #f5f9f8;
  border: 1px solid #d9e6e4;
  border-radius: 12px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.kpi.ok { background: #effaf3; border-color: #c5ebd4; }
.kpi.warn { background: #fff7eb; border-color: #f4deb8; }
.kpi.acc { background: #eef4ff; border-color: #cddcf7; }
.k-label { font-size: 12.5px; color: #536e70; }
.k-val { font-size: 24px; color: #12363a; font-variant-numeric: tabular-nums; }
.kpi small { font-size: 11.5px; color: #6b8487; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chart-grid {
  display: grid;
  grid-template-columns: 1.25fr 1fr;
  gap: 14px;
  margin-bottom: 16px;
}
.chart-card {
  border: 1px solid #dbe7e5;
  border-radius: 12px;
  padding: 14px 16px;
  background: #ffffff;
}
.chart-card h3 { margin: 0 0 12px; font-size: 14.5px; color: #1a3e42; }
.bar-chart {
  height: 170px;
  display: flex;
  align-items: flex-end;
  gap: 6px;
  padding: 6px 2px 0;
  overflow-x: auto;
}
.col {
  flex: 1 0 26px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  height: 100%;
  justify-content: flex-end;
}
.pair {
  height: 140px;
  width: 100%;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  gap: 3px;
}
.pair i { display: block; width: 9px; border-radius: 3px 3px 0 0; min-height: 2px; }
.pair .in, .legend .in { background: #1c7a41; }
.pair .out, .legend .out { background: #0f3d74; }
.col span { font-size: 10.5px; color: #6c8284; }
.legend { display: flex; gap: 14px; margin-top: 8px; font-size: 12px; color: #4c6668; }
.legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; }
.rank-list { display: grid; gap: 9px; }
.rank-row { display: grid; grid-template-columns: 92px 1fr 82px; gap: 8px; align-items: center; font-size: 12.5px; }
.r-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #2b4a4d; }
.r-track { height: 10px; background: #edf3f2; border-radius: 999px; overflow: hidden; }
.r-track i { display: block; height: 100%; background: linear-gradient(90deg, #0b7d6d, #25a58d); border-radius: 999px; }
.r-val { text-align: right; font-variant-numeric: tabular-nums; color: #193e41; font-weight: 600; }
.sub-tabs { margin: 8px 0 12px; }
.table-wrapper {
  overflow: auto;
  max-inline-size: 100%;
  max-block-size: min(500px, 60vh);
  border: 1px solid #d7e4e2;
  border-radius: 10px;
  container-type: inline-size;
}
.tbl { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 12.5px; }
.tbl thead { position: sticky; inset-block-start: 0; z-index: 2; }
.tbl th { background: #f1f6f5; color: #214346; padding: 9px 10px; border-bottom: 1px solid #d7e4e2; text-align: left; white-space: nowrap; }
.tbl td { padding: 8px 10px; border-bottom: 1px solid #edf2f1; }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; white-space: nowrap; }
.txt-in { color: #167947; font-weight: 600; }
.txt-out { color: #b42318; font-weight: 600; }
.kind-pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11.5px; font-weight: 600; }
.kp-in { background: #e6f6ed; color: #167947; }
.kp-out { background: #fdecec; color: #b42318; }
.clip { max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.empty-sm { text-align: center; padding: 24px; color: #7b9193; }
@media (max-width: 900px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .chart-grid { grid-template-columns: 1fr; }
}
@media (max-width: 560px) {
  .kpi-grid { grid-template-columns: 1fr; }
}
</style>
