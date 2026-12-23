<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElDialog, ElMessage, ElOption, ElSelect } from "element-plus";
import { Download, Plus, Refresh, Upload } from "@element-plus/icons-vue";
import ItemBatchPicker from "./ItemBatchPicker.vue";
import { downloadFile, uploadSpreadsheet } from "./fileHelpers";

type Row = Record<string, any>;

const props = defineProps<{
  data: Row;
  can: (a: string, w?: number, s?: number) => boolean;
  any: (a: string) => boolean;
  api: (path: string, body?: Row) => Promise<any>;
}>();

const emit = defineEmits(["reload"]);

const isAdmin = computed(() => props.data.user.role === "admin");
const warehouses = computed<Row[]>(() => props.data.warehouses || []);
const categories = computed<Row[]>(() => props.data.categories || []);

const availableTabs = computed(() => {
  const list = [];
  if (
    isAdmin.value ||
    props.any("count") ||
    props.can("count_supervise") ||
    props.can("adjust")
  ) {
    list.push({ key: "stocktake", label: "盘库管理（盘点表）" });
  }
  if (
    isAdmin.value ||
    props.any("balances") ||
    props.any("entries") ||
    props.any("count") ||
    props.can("count_supervise") ||
    props.can("adjust") ||
    props.can("export")
  ) {
    list.push({ key: "monthly", label: "月末出入汇总（42列）" });
  }
  if (
    isAdmin.value ||
    [
      "scrap_apply",
      "scrap_property",
      "scrap_verify",
      "scrap_vice",
      "scrap_director",
      "scrap_dispose",
    ].some((p) => props.can(p))
  ) {
    list.push({ key: "scrap", label: "报废处置申请单" });
  }
  return list;
});

const tab = ref<string>(availableTabs.value[0]?.key || "stocktake");
watch(availableTabs, (v) => {
  if (v.length && !v.some((t) => t.key === tab.value)) tab.value = v[0]!.key;
});

const busy = ref(false);
const todayStr = () => new Date(Date.now() + 28800000).toISOString().slice(0, 10);
const thisMonth = () => todayStr().slice(0, 7);

// ---- Tab 1: Stocktake (Sheet 5) ----
const invWh = ref<number>(warehouses.value[0]?.id || 0);
const invDate = ref(todayStr());
const invUnit = ref("");
const invNote = ref("");
const invDraft = ref<Row[]>([]);
const invDocs = ref<Row[]>([]);
const invDetailOpen = ref(false);
const invDetail = ref<Row | null>(null);
const invComment = ref("");

const canCountCurrent = computed(
  () =>
    isAdmin.value ||
    (props.data.user.grants || []).some(
      (g: Row) =>
        g.actions.includes("count") &&
        (g.warehouse_id == null || g.warehouse_id === invWh.value),
    ),
);

async function fetchStocktakes() {
  if (!availableTabs.value.some((t) => t.key === "stocktake")) return;
  try {
    invDocs.value = await props.api("stocktakes");
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

async function generateSnapshot() {
  if (!invWh.value) {
    ElMessage.warning("请先选择盘点库房");
    return;
  }
  busy.value = true;
  try {
    const res = await props.api(`stocktakes/snapshot?warehouse_id=${invWh.value}`);
    invDraft.value = res.rows || [];
    if (!invUnit.value) invUnit.value = res.warehouse_name || "";
    ElMessage.success(`已载入 ${invDraft.value.length} 项物资账面数据`);
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function onImportStocktake(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  if (!invWh.value) {
    ElMessage.warning("请先选择导入目标库房");
    return;
  }
  busy.value = true;
  try {
    const res = await uploadSpreadsheet(
      `/api/stocktakes/import?warehouse_id=${invWh.value}`,
      file,
    );
    invDraft.value = res.lines || [];
    const diffs = invDraft.value.filter(
      (x) => Number(x.actual_qty) !== Number(x.book_qty),
    ).length;
    ElMessage.success(
      `已导入 ${invDraft.value.length} 项盘点记录（账实差异 ${diffs} 项）`,
    );
  } catch (err) {
    ElMessage.error((err as Error).message);
  } finally {
    busy.value = false;
  }
}

const invDiffCount = computed(
  () =>
    invDraft.value.filter(
      (x) => Number(x.actual_qty || 0) !== Number(x.book_qty || 0),
    ).length,
);

async function submitStocktake() {
  if (!invDraft.value.length || !invWh.value) return;
  busy.value = true;
  try {
    const res = await props.api("stocktakes", {
      warehouse_id: invWh.value,
      unit_name: invUnit.value,
      check_date: invDate.value,
      note: invNote.value,
      submit: true,
      lines: invDraft.value.map((l) => ({
        item_id: l.item_id,
        dept_name: l.dept_name || "",
        location_label: l.location_label || "",
        category_name: l.category_name || "",
        asset_code: l.asset_code || l.code || "",
        book_qty: String(l.book_qty || 0),
        actual_qty: String(l.actual_qty || 0),
        stock_status: l.stock_status || "正常",
        note: l.note || "",
      })),
    });
    ElMessage.success(`盘库单已提交：${res.document}`);
    invDraft.value = [];
    invNote.value = "";
    await fetchStocktakes();
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function runStocktakeAction(kind: "supervise" | "approve" | "reject") {
  if (!invDetail.value) return;
  busy.value = true;
  try {
    const body =
      kind === "reject"
        ? { reason: invComment.value.trim() || "盘点数据需复核" }
        : { comment: invComment.value.trim() };
    await props.api(`stocktakes/${invDetail.value.id}/${kind}`, body);
    ElMessage.success("操作成功");
    await fetchStocktakes();
    const updated = invDocs.value.find((d) => d.id === invDetail.value?.id);
    if (updated) invDetail.value = updated;
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

// ---- Tab 2: Monthly Summary (Sheet 2 · 42 cols) ----
const msMonth = ref(thisMonth());
const msWh = ref<number>(0);
const msCat = ref<number>(0);
const msKw = ref("");
const msOnlyTx = ref(true);
const msDate = ref(todayStr());
const msChecker = ref(props.data.user.name || props.data.user.username || "");
const msSupervisor = ref("");
const msRows = ref<Row[]>([]);
const msLoading = ref(false);
const canSaveMonthly = computed(
  () =>
    isAdmin.value ||
    props.any("count") ||
    props.can("count_supervise") ||
    props.can("adjust"),
);

async function fetchMonthly() {
  if (!availableTabs.value.some((t) => t.key === "monthly")) return;
  msLoading.value = true;
  try {
    const qs = new URLSearchParams({
      month: msMonth.value,
      warehouse_id: String(msWh.value || 0),
      category_id: String(msCat.value || 0),
      kw: msKw.value.trim(),
      only_tx: msOnlyTx.value ? "true" : "false",
    });
    const res = await props.api(`monthly-summary?${qs.toString()}`);
    msRows.value = res.data || [];
    if (res.meta?.checker) msChecker.value = res.meta.checker;
    if (res.meta?.supervisor) msSupervisor.value = res.meta.supervisor;
    if (res.meta?.check_date) msDate.value = res.meta.check_date;
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    msLoading.value = false;
  }
}

async function saveMonthlyActual() {
  const entries = msRows.value
    .filter((r) => r.actual_qty !== "" && r.actual_qty !== null || (r.diff_reason || "").trim())
    .map((r) => ({
      item_id: r.item_id,
      actual_qty: r.actual_qty === "" || r.actual_qty === null ? null : String(r.actual_qty),
      diff_reason: String(r.diff_reason || "").trim(),
    }));
  if (!entries.length) {
    ElMessage.warning("请先填写至少一条实盘数量或差异原因");
    return;
  }
  busy.value = true;
  try {
    const res = await props.api("monthly-summary/actual", {
      year_month: msMonth.value,
      warehouse_id: msWh.value || 0,
      checker: msChecker.value.trim(),
      supervisor: msSupervisor.value.trim(),
      check_date: msDate.value,
      entries,
    });
    ElMessage.success(`已保存 ${res.saved} 条实盘与差异记录`);
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function exportMonthly() {
  const qs = new URLSearchParams({
    month: msMonth.value,
    warehouse_id: String(msWh.value || 0),
    category_id: String(msCat.value || 0),
    kw: msKw.value.trim(),
    only_tx: msOnlyTx.value ? "true" : "false",
    check_date: msDate.value,
    checker: msChecker.value.trim(),
    supervisor: msSupervisor.value.trim(),
  });
  downloadFile(
    `/api/export/monthly-summary?${qs.toString()}`,
    `月度出入库汇总表_${msMonth.value}.xlsx`,
  );
}

// ---- Tab 3: Scrap Disposal (Sheet 3) ----
const scrapDocs = ref<Row[]>([]);
const scrapSel = ref<Set<number>>(new Set());
const scrapCreateOpen = ref(false);
const scrapPickerOpen = ref(false);
const scrapForm = ref<Row>({});
const scrapLines = ref<Row[]>([]);
const scrapDetailOpen = ref(false);
const scrapDetail = ref<Row | null>(null);
const scrapComment = ref("");

async function fetchScraps() {
  if (!availableTabs.value.some((t) => t.key === "scrap")) return;
  try {
    scrapDocs.value = await props.api("scraps");
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

function openScrapCreate() {
  scrapForm.value = {
    warehouse_id: warehouses.value[0]?.id,
    dept_name: "",
    reason: "",
    dispose_method: "有回收价值物资统一回收",
  };
  scrapLines.value = [];
  scrapCreateOpen.value = true;
}

function onScrapPicked(picked: Row[]) {
  for (const it of picked) {
    if (scrapLines.value.some((l) => l.item_id === it.id)) continue;
    scrapLines.value.push({
      item_id: it.id,
      code: it.code,
      name: it.name,
      spec: [it.brand, it.model, it.spec].filter(Boolean).join(" "),
      unit: it.unit,
      qty: "1",
      purchase_date: "",
      reason: scrapForm.value.reason || "",
      note: "",
    });
  }
}

async function submitScrap() {
  if (!scrapForm.value.warehouse_id || !scrapLines.value.length) {
    ElMessage.warning("请选择库房并至少添加一项待报废物资");
    return;
  }
  busy.value = true;
  try {
    const res = await props.api("scraps", {
      warehouse_id: scrapForm.value.warehouse_id,
      dept_name: scrapForm.value.dept_name || "",
      reason: scrapForm.value.reason || "",
      dispose_method: scrapForm.value.dispose_method || "",
      lines: scrapLines.value.map((l) => ({
        item_id: l.item_id,
        qty: String(l.qty || 1),
        purchase_date: l.purchase_date || "",
        reason: l.reason || scrapForm.value.reason || "",
        note: l.note || "",
      })),
    });
    ElMessage.success(`报废处置申请单已提交：${res.document}`);
    scrapCreateOpen.value = false;
    await fetchScraps();
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function runScrapAction(action: "approve" | "reject") {
  if (!scrapDetail.value) return;
  busy.value = true;
  try {
    await props.api(`scraps/${scrapDetail.value.id}/action`, {
      action,
      comment: scrapComment.value.trim(),
    });
    ElMessage.success("操作成功");
    await fetchScraps();
    const updated = scrapDocs.value.find((d) => d.id === scrapDetail.value?.id);
    if (updated) scrapDetail.value = updated;
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function toggleScrapSel(id: number, on: boolean) {
  const next = new Set(scrapSel.value);
  if (on) next.add(id);
  else next.delete(id);
  scrapSel.value = next;
}

function exportScraps() {
  const ids = [...scrapSel.value].join(",");
  downloadFile(
    `/api/scraps/export${ids ? "?ids=" + ids : ""}`,
    "报废处置申请单.xlsx",
  );
}

function fmtNum(v: any) {
  const n = Number(v || 0);
  return Number.isFinite(n) ? n.toFixed(2).replace(/\.00$/, "") : "0";
}

onMounted(() => {
  if (!invWh.value && warehouses.value.length) invWh.value = warehouses.value[0]!.id;
  fetchStocktakes();
  fetchMonthly();
  fetchScraps();
});
</script>

<template>
  <div class="bar">
    <h1>盘库与汇总</h1>
  </div>

  <section class="panel">
    <div class="tabs">
      <button
        v-for="t in availableTabs"
        :key="t.key"
        :class="{ current: tab === t.key }"
        @click="tab = t.key"
      >
        {{ t.label }}
      </button>
    </div>

    <!-- ===== TAB 1: 盘库管理 (Sheet 5) ===== -->
    <div v-if="tab === 'stocktake'" class="tab-body contain-region">
      <div class="toolbar">
        <ElSelect v-model="invWh" placeholder="选择库房" style="width: 180px">
          <ElOption v-for="w in warehouses" :key="w.id" :label="w.name" :value="w.id" />
        </ElSelect>
        <input v-model="invDate" type="date" class="ctl" />
        <input v-model="invUnit" placeholder="单位/盘点范围说明（可选）" class="ctl" style="width: 190px" />
        <button v-if="canCountCurrent" type="button" class="primary" :disabled="busy" @click="generateSnapshot">
          生成在线盘库表
        </button>
        <label v-if="canCountCurrent" class="upload-btn">
          <Upload />导入盘点表
          <input type="file" accept=".xlsx,.xls,.csv" @change="onImportStocktake" :disabled="busy" />
        </label>
        <button
          type="button"
          class="ml-auto"
          @click="downloadFile(`/api/export/inventory-detail?warehouse_id=${invWh || 0}`, '低值易耗品库存明细表.xlsx')"
        >
          <Download />导出盘点表(Excel)
        </button>
      </div>

      <div v-if="invDraft.length" class="draft-card">
        <div class="draft-head">
          <span>
            当前盘点草稿：<b>{{ invDraft.length }}</b> 项，其中账实差异
            <b :class="{ 'txt-bad': invDiffCount > 0 }">{{ invDiffCount }}</b> 项
          </span>
          <input v-model="invNote" placeholder="盘库说明备注（可选）" class="ctl" style="width: 240px" />
          <button type="button" class="primary" :disabled="busy" @click="submitStocktake">
            提交盘库单（待监盘复核）
          </button>
          <button type="button" @click="invDraft = []">清空</button>
        </div>
        <div tabindex="0" role="region" aria-label="在线盘库明细表" class="table-wrapper">
          <table class="tbl tbl-navy">
            <thead>
              <tr>
                <th>序号</th>
                <th>归口部门</th>
                <th>存放地点</th>
                <th>资产类别</th>
                <th>物资编号</th>
                <th>物资名称</th>
                <th>规格型号</th>
                <th>单位</th>
                <th class="num">账面数量</th>
                <th style="width: 96px">实盘数量</th>
                <th class="num">差异</th>
                <th style="width: 98px">库存状态</th>
                <th style="width: 140px">备注</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(l, i) in invDraft" :key="l.item_id">
                <td>{{ i + 1 }}</td>
                <td>{{ l.dept_name }}</td>
                <td>{{ l.location_label }}</td>
                <td>{{ l.category_name }}</td>
                <td class="mono">{{ l.asset_code || l.code }}</td>
                <td><b>{{ l.name }}</b></td>
                <td>{{ l.spec }}</td>
                <td>{{ l.unit }}</td>
                <td class="num">{{ fmtNum(l.book_qty) }}</td>
                <td><input v-model="l.actual_qty" type="number" min="0" step="any" class="cell-inp" /></td>
                <td
                  class="num"
                  :class="
                    Number(l.actual_qty) - Number(l.book_qty) > 0
                      ? 'txt-ok'
                      : Number(l.actual_qty) - Number(l.book_qty) < 0
                        ? 'txt-bad'
                        : ''
                  "
                >
                  {{ fmtNum(Number(l.actual_qty || 0) - Number(l.book_qty || 0)) }}
                </td>
                <td>
                  <select v-model="l.stock_status" class="cell-inp">
                    <option v-for="st in ['正常', '闲置', '损毁', '报废']" :key="st">{{ st }}</option>
                  </select>
                </td>
                <td><input v-model="l.note" class="cell-inp" /></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <h3 class="sub-h">
        历史盘库单与审批记录
        <button type="button" class="mini-btn" @click="fetchStocktakes"><Refresh />刷新</button>
      </h3>
      <div tabindex="0" role="region" aria-label="历史盘库单列表" class="table-wrapper">
        <table class="tbl">
          <thead>
            <tr>
              <th>盘库单号</th>
              <th>库房</th>
              <th>盘点日期</th>
              <th>盘点人</th>
              <th>监盘人</th>
              <th>品项/差异</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in invDocs" :key="d.id">
              <td class="mono">{{ d.document }}</td>
              <td>{{ d.warehouse_name }}</td>
              <td class="mono">{{ d.check_date }}</td>
              <td>{{ d.checker_name }}</td>
              <td>{{ d.supervisor_name || "—" }}</td>
              <td>{{ d.item_count }} 项 / <b :class="{ 'txt-bad': d.diff_count > 0 }">{{ d.diff_count }} 差异</b></td>
              <td><span class="st-tag">{{ d.status }}</span></td>
              <td>
                <button type="button" class="link-btn" @click="invDetail = d; invComment = ''; invDetailOpen = true">
                  查看/处理
                </button>
              </td>
            </tr>
            <tr v-if="!invDocs.length">
              <td colspan="8" class="empty">暂无盘库单记录</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ===== TAB 2: 月末出入汇总 (Sheet 2 · 42 cols) ===== -->
    <div v-else-if="tab === 'monthly'" class="tab-body contain-region">
      <div class="toolbar">
        <input v-model="msMonth" type="month" class="ctl" @change="fetchMonthly" />
        <ElSelect v-model="msWh" placeholder="全部库房" style="width: 170px" @change="fetchMonthly">
          <ElOption :value="0" label="全部库房" />
          <ElOption v-for="w in warehouses" :key="w.id" :label="w.name" :value="w.id" />
        </ElSelect>
        <ElSelect v-model="msCat" filterable placeholder="全部分类" style="width: 180px" @change="fetchMonthly">
          <ElOption :value="0" label="全部分类" />
          <ElOption v-for="c in categories" :key="c.id" :label="c.path" :value="c.id" />
        </ElSelect>
        <input v-model="msKw" placeholder="搜索品名 / 规格" class="ctl" style="width: 150px" @keyup.enter="fetchMonthly" />
        <label class="chk-inline"><input v-model="msOnlyTx" type="checkbox" @change="fetchMonthly" /> 仅看本月有出入库</label>
        <button type="button" class="primary" :disabled="msLoading" @click="fetchMonthly">查询</button>
        <button v-if="canSaveMonthly" type="button" :disabled="busy" @click="saveMonthlyActual">保存实盘与差异</button>
        <button type="button" class="ml-auto" @click="exportMonthly"><Download />导出月度出入汇总(Excel)</button>
      </div>

      <div class="meta-inline">
        <label>盘点日期 <input v-model="msDate" type="date" class="ctl" /></label>
        <label>盘点人 <input v-model="msChecker" class="ctl" /></label>
        <label>监盘人 <input v-model="msSupervisor" placeholder="填写监盘人姓名" class="ctl" /></label>
      </div>

      <div tabindex="0" role="region" aria-label="月度出入库汇总表（42列）" class="table-wrapper wide-wrap">
        <table class="tbl-wide">
          <thead>
            <tr>
              <th class="st1" rowspan="2">序号</th>
              <th class="st2" rowspan="2">名称</th>
              <th class="st3" rowspan="2">规格型号</th>
              <th class="st4" rowspan="2">单位</th>
              <th class="st5" rowspan="2">单价</th>
              <th rowspan="2">本月入库</th>
              <th rowspan="2">上月结余</th>
              <th rowspan="2">总数</th>
              <th colspan="31">本月出库数量（1日 ～ 31日）</th>
              <th rowspan="2">结余</th>
              <th rowspan="2" style="min-width: 84px">实盘数量</th>
              <th rowspan="2" style="min-width: 140px">差异原因</th>
            </tr>
            <tr>
              <th v-for="d in 31" :key="d" class="day-th">{{ d }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(r, i) in msRows" :key="r.item_id">
              <td class="st1">{{ i + 1 }}</td>
              <td class="st2" :title="r.name"><b>{{ r.name }}</b></td>
              <td class="st3" :title="r.spec">{{ r.spec }}</td>
              <td class="st4">{{ r.unit }}</td>
              <td class="st5 num">{{ Number(r.price || 0).toFixed(2) }}</td>
              <td class="num txt-ok">{{ fmtNum(r.in_qty) }}</td>
              <td class="num">{{ fmtNum(r.prev_balance) }}</td>
              <td class="num"><b>{{ fmtNum(r.total_qty) }}</b></td>
              <td
                v-for="(dv, di) in r.daily_out"
                :key="di"
                class="day-td"
                :class="{ 'day-hit': dv > 0 }"
              >
                {{ dv > 0 ? fmtNum(dv) : "" }}
              </td>
              <td class="num"><b>{{ fmtNum(r.balance) }}</b></td>
              <td><input v-model="r.actual_qty" type="number" min="0" step="any" class="cell-inp" /></td>
              <td><input v-model="r.diff_reason" class="cell-inp" /></td>
            </tr>
            <tr v-if="!msRows.length && !msLoading">
              <td colspan="42" class="empty">该月份/筛选条件下暂无汇总数据，可取消勾选「仅看本月有出入库」查看全部物资</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ===== TAB 3: 报废处置 (Sheet 3) ===== -->
    <div v-else-if="tab === 'scrap'" class="tab-body contain-region">
      <div class="toolbar">
        <button v-if="isAdmin || can('scrap_apply')" type="button" class="primary" @click="openScrapCreate">
          <Plus />批量选择发起报废
        </button>
        <button type="button" @click="exportScraps">
          <Download />导出处置申请单{{ scrapSel.size ? ` (${scrapSel.size})` : "" }}
        </button>
        <button type="button" @click="fetchScraps"><Refresh />刷新</button>
        <span class="hint">4 级签字流：物业核实 → 归口/财务核验 → 分管审核 → 主要领导审批 → 处置核销</span>
      </div>

      <div tabindex="0" role="region" aria-label="报废处置申请单列表" class="table-wrapper">
        <table class="tbl">
          <thead>
            <tr>
              <th style="width: 38px">选</th>
              <th>单号</th>
              <th>库房/部门</th>
              <th>申请人</th>
              <th>品项</th>
              <th>原因</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in scrapDocs" :key="d.id">
              <td>
                <input
                  type="checkbox"
                  :checked="scrapSel.has(d.id)"
                  @change="toggleScrapSel(d.id, ($event.target as HTMLInputElement).checked)"
                />
              </td>
              <td class="mono">{{ d.document }}</td>
              <td>{{ d.dept_name || d.warehouse_name }}</td>
              <td>{{ d.requester_name }}</td>
              <td>{{ d.lines.length }} 项</td>
              <td class="clip">{{ d.reason || "—" }}</td>
              <td><span class="st-tag">{{ d.status }}</span></td>
              <td>
                <button type="button" class="link-btn" @click="scrapDetail = d; scrapComment = ''; scrapDetailOpen = true">
                  查看/处理
                </button>
              </td>
            </tr>
            <tr v-if="!scrapDocs.length">
              <td colspan="8" class="empty">暂无报废处置申请单</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- 盘库单详情弹窗 -->
  <ElDialog v-model="invDetailOpen" :title="`盘库单 · ${invDetail?.document || ''}`" width="min(1120px, 96vw)">
    <template v-if="invDetail">
      <div class="meta-strip">
        <div><span>库房</span><b>{{ invDetail.warehouse_name }}</b></div>
        <div><span>盘点日期</span><b>{{ invDetail.check_date }}</b></div>
        <div><span>盘点人</span><b>{{ invDetail.checker_name }}</b></div>
        <div><span>状态</span><span class="st-tag">{{ invDetail.status }}</span></div>
      </div>
      <div tabindex="0" role="region" aria-label="盘库明细" class="table-wrapper" style="margin: 12px 0">
        <table class="tbl tbl-navy">
          <thead>
            <tr>
              <th>序号</th><th>物资编号</th><th>物资名称</th><th>规格</th><th>单位</th>
              <th class="num">账面</th><th class="num">实盘</th><th class="num">差异</th><th>状态</th><th>备注</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(l, idx) in invDetail.lines" :key="l.id">
              <td>{{ Number(idx) + 1 }}</td>
              <td class="mono">{{ l.asset_code }}</td>
              <td><b>{{ l.name }}</b></td>
              <td>{{ l.spec }}</td>
              <td>{{ l.unit }}</td>
              <td class="num">{{ fmtNum(l.book_qty) }}</td>
              <td class="num">{{ fmtNum(l.actual_qty) }}</td>
              <td class="num" :class="Number(l.diff_qty) > 0 ? 'txt-ok' : Number(l.diff_qty) < 0 ? 'txt-bad' : ''">
                {{ fmtNum(l.diff_qty) }}
              </td>
              <td>{{ l.stock_status }}</td>
              <td>{{ l.note }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="invDetail.can_supervise || invDetail.can_approve || invDetail.can_reject" class="act-row">
        <input v-model="invComment" placeholder="监盘意见 / 平账审批意见或驳回原因" />
        <button v-if="invDetail.can_supervise" type="button" class="primary" :disabled="busy" @click="runStocktakeAction('supervise')">
          监盘复核通过
        </button>
        <button v-if="invDetail.can_approve" type="button" class="primary" :disabled="busy" @click="runStocktakeAction('approve')">
          审批通过并自动平账
        </button>
        <button v-if="invDetail.can_reject" type="button" class="danger-btn" :disabled="busy" @click="runStocktakeAction('reject')">
          驳回
        </button>
      </div>
      <div class="dlg-end">
        <button type="button" @click="downloadFile(`/api/export/inventory-detail?stocktake_id=${invDetail.id}`, `盘点表_${invDetail.document}.xlsx`)">
          <Download />导出该盘点表
        </button>
        <button type="button" @click="invDetailOpen = false">关闭</button>
      </div>
    </template>
  </ElDialog>

  <!-- 发起报废弹窗 -->
  <ElDialog v-model="scrapCreateOpen" title="新建报废处置申请单" width="min(980px, 96vw)">
    <div class="form-grid">
      <label>库房 *
        <ElSelect v-model="scrapForm.warehouse_id">
          <ElOption v-for="w in warehouses" :key="w.id" :label="w.name" :value="w.id" />
        </ElSelect>
      </label>
      <label>申请部门 <input v-model="scrapForm.dept_name" placeholder="例如：工程部" /></label>
      <label>处置方式 <input v-model="scrapForm.dispose_method" /></label>
      <label class="span-3">报废原因 <input v-model="scrapForm.reason" placeholder="老化损坏、无修复价值等" /></label>
    </div>
    <div style="margin: 10px 0">
      <button type="button" class="primary" @click="scrapPickerOpen = true"><Plus />批量选择待报废物资</button>
    </div>
    <div tabindex="0" role="region" aria-label="报废物资明细" class="table-wrapper">
      <table class="tbl">
        <thead>
          <tr><th>品名</th><th>规格</th><th>单位</th><th style="width: 90px">数量</th><th style="width: 130px">购置时间</th><th>报废原因</th><th style="width: 48px">删</th></tr>
        </thead>
        <tbody>
          <tr v-for="(l, idx) in scrapLines" :key="l.item_id">
            <td><b>{{ l.name }}</b></td><td>{{ l.spec }}</td><td>{{ l.unit }}</td>
            <td><input v-model="l.qty" type="number" min="0.0001" step="any" class="cell-inp" /></td>
            <td><input v-model="l.purchase_date" type="date" class="cell-inp" /></td>
            <td><input v-model="l.reason" class="cell-inp" /></td>
            <td><button type="button" class="link-btn txt-bad" @click="scrapLines.splice(idx, 1)">×</button></td>
          </tr>
          <tr v-if="!scrapLines.length"><td colspan="7" class="empty">请点击「批量选择待报废物资」</td></tr>
        </tbody>
      </table>
    </div>
    <div class="dlg-end">
      <button type="button" @click="scrapCreateOpen = false">取消</button>
      <button type="button" class="primary" :disabled="busy" @click="submitScrap">提交处置申请</button>
    </div>
  </ElDialog>

  <!-- 报废详情与 4 级审批弹窗 -->
  <ElDialog v-model="scrapDetailOpen" :title="`报废处置申请单 · ${scrapDetail?.document || ''}`" width="min(980px, 96vw)">
    <template v-if="scrapDetail">
      <div class="meta-strip">
        <div><span>申请部门</span><b>{{ scrapDetail.dept_name || scrapDetail.warehouse_name }}</b></div>
        <div><span>申请人</span><b>{{ scrapDetail.requester_name }}</b></div>
        <div><span>处置方式</span><b>{{ scrapDetail.dispose_method || "—" }}</b></div>
        <div><span>状态</span><span class="st-tag">{{ scrapDetail.status }}</span></div>
      </div>
      <div tabindex="0" role="region" aria-label="报废明细" class="table-wrapper" style="margin: 12px 0">
        <table class="tbl">
          <thead>
            <tr><th>序号</th><th>物资品名</th><th>规格型号</th><th>单位</th><th class="num">数量</th><th>购置时间</th><th>报废原因</th></tr>
          </thead>
          <tbody>
            <tr v-for="(l, idx) in scrapDetail.lines" :key="l.id">
              <td>{{ Number(idx) + 1 }}</td><td><b>{{ l.name }}</b></td><td>{{ l.spec }}</td><td>{{ l.unit }}</td>
              <td class="num">{{ fmtNum(l.qty) }}</td><td class="mono">{{ l.purchase_date || "—" }}</td><td>{{ l.reason }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="sig-list">
        <div><b>物业负责人核实意见：</b>{{ scrapDetail.property_approver_name ? `${scrapDetail.property_approver_name} ${scrapDetail.property_comment} (${scrapDetail.property_approved_at?.slice(0,10)})` : "待处理" }}</div>
        <div><b>中心归口部门、财务资产部核验意见：</b>{{ scrapDetail.verify_approver_name ? `${scrapDetail.verify_approver_name} ${scrapDetail.verify_comment} (${scrapDetail.verify_approved_at?.slice(0,10)})` : "待处理" }}</div>
        <div><b>中心分管领导审核意见：</b>{{ scrapDetail.vice_approver_name ? `${scrapDetail.vice_approver_name} ${scrapDetail.vice_comment} (${scrapDetail.vice_approved_at?.slice(0,10)})` : "待处理" }}</div>
        <div><b>中心主要领导审批意见：</b>{{ scrapDetail.director_approver_name ? `${scrapDetail.director_approver_name} ${scrapDetail.director_comment} (${scrapDetail.director_approved_at?.slice(0,10)})` : "待处理" }}</div>
        <div><b>处置结果记录：</b>{{ scrapDetail.dispose_result || "待处置核销" }}</div>
      </div>
      <div v-if="scrapDetail.can_operate" class="act-row">
        <input v-model="scrapComment" placeholder="填写审核意见、处置结果记录或驳回原因" />
        <button type="button" class="primary" :disabled="busy" @click="runScrapAction('approve')">
          {{ scrapDetail.status === "待处置核销" ? "记录处置结果并核销库存" : "审核通过" }}
        </button>
        <button type="button" class="danger-btn" :disabled="busy" @click="runScrapAction('reject')">驳回</button>
      </div>
      <div class="dlg-end">
        <button type="button" @click="downloadFile(`/api/scraps/export?ids=${scrapDetail.id}`, `处置申请单_${scrapDetail.document}.xlsx`)">
          <Download />导出 Excel
        </button>
        <button type="button" @click="scrapDetailOpen = false">关闭</button>
      </div>
    </template>
  </ElDialog>

  <ItemBatchPicker
    v-model="scrapPickerOpen"
    title="批量选择待报废物资"
    :items="data.items || []"
    :categories="categories"
    :balances="data.balances || []"
    :warehouse-id="scrapForm.warehouse_id"
    :preselected-ids="scrapLines.map((l) => l.item_id)"
    @confirm="onScrapPicked"
  />
</template>

<style scoped>
.tab-body {
  padding: 16px 20px 20px;
}
.contain-region {
  content-visibility: auto;
  contain-intrinsic-size: auto 420px;
}
@supports not (content-visibility: auto) {
  .contain-region {
    contain: layout style paint;
  }
}
.toolbar,
.meta-inline,
.draft-head {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}
.meta-inline label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #365255;
}
.ctl {
  min-height: 36px;
  padding: 6px 10px;
  margin-top: 0;
  font-size: 13px;
}
.ml-auto { margin-left: auto; }
.hint { margin-left: auto; font-size: 12.5px; color: #5f777a; }
.chk-inline { display: inline-flex; align-items: center; gap: 5px; font-size: 13px; color: #365255; }
.upload-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: #e9f6f3;
  color: #067566;
  border: 1px solid #bfe0d8;
  border-radius: 6px;
  padding: 0 12px;
  margin: 0;
  min-height: 36px;
  font-size: 13px;
  cursor: pointer;
  position: relative;
  overflow: hidden;
  white-space: nowrap;
}
.upload-btn input { position: absolute; inset: 0; opacity: 0; cursor: pointer; margin: 0; }
.upload-btn svg { width: 16px; height: 16px; flex: none; }
.draft-card {
  background: #f8fbfb;
  border: 1px solid #cfe0dd;
  border-radius: 10px;
  padding: 12px;
  margin-bottom: 18px;
}
.sub-h {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 10px 0;
  font-size: 15px;
  color: #1c3e42;
}
.mini-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  font-size: 12px;
}
.mini-btn svg { width: 14px; }
.table-wrapper {
  overflow: auto;
  max-inline-size: 100%;
  max-block-size: min(520px, 64vh);
  border: 1px solid #d7e4e2;
  border-radius: 10px;
  container-type: inline-size;
}
.tbl,
.tbl-wide {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 12.5px;
}
.tbl thead,
.tbl-wide thead {
  position: sticky;
  inset-block-start: 0;
  z-index: 3;
}
.tbl th {
  background: #f1f6f5;
  color: #214346;
  padding: 8px 9px;
  border-bottom: 1px solid #d7e4e2;
  white-space: nowrap;
  text-align: left;
}
.tbl-navy th {
  background: #003366;
  color: #ffffff;
  border-bottom: 1px solid #002244;
}
.tbl td {
  padding: 7px 9px;
  border-bottom: 1px solid #edf2f1;
}
.tbl-wide th,
.tbl-wide td {
  padding: 6px 6px;
  border-right: 1px solid #e3eceb;
  border-bottom: 1px solid #e3eceb;
  white-space: nowrap;
}
.tbl-wide th {
  background: #e8eff7;
  color: #09284f;
  text-align: center;
  font-weight: 600;
}
.tbl-wide .day-th { min-width: 34px; font-size: 11.5px; }
.tbl-wide .day-td { text-align: center; min-width: 34px; }
.tbl-wide .day-hit { background: #fff8e6; color: #8c5200; font-weight: 700; }
.tbl-wide .st1,
.tbl-wide .st2,
.tbl-wide .st3,
.tbl-wide .st4,
.tbl-wide .st5 {
  position: sticky;
  background: #ffffff;
  z-index: 1;
}
.tbl-wide thead .st1,
.tbl-wide thead .st2,
.tbl-wide thead .st3,
.tbl-wide thead .st4,
.tbl-wide thead .st5 {
  background: #e8eff7;
  z-index: 4;
}
.tbl-wide .st1 { inset-inline-start: 0; min-width: 44px; text-align: center; }
.tbl-wide .st2 { inset-inline-start: 44px; min-width: 140px; max-width: 180px; overflow: hidden; text-overflow: ellipsis; }
.tbl-wide .st3 { inset-inline-start: 184px; min-width: 110px; max-width: 150px; overflow: hidden; text-overflow: ellipsis; }
.tbl-wide .st4 { inset-inline-start: 294px; min-width: 48px; text-align: center; }
.tbl-wide .st5 { inset-inline-start: 342px; min-width: 68px; border-right: 2px solid #b9cdd9; }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; white-space: nowrap; }
.txt-ok { color: #167947; font-weight: 600; }
.txt-bad { color: #b42318; font-weight: 600; }
.cell-inp { width: 100%; min-height: 28px; padding: 3px 6px; margin-top: 0; font-size: 12.5px; }
.st-tag {
  display: inline-block;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  background: #e7f1ff;
  color: #1d57a8;
  font-weight: 600;
}
.clip { max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.link-btn { background: transparent; color: #087262; padding: 4px 6px; font-size: 12.5px; }
.danger-btn { background: #fdecec; color: #b42318; border: 1px solid #f5c3c0; }
.meta-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  background: #f4f8f7;
  padding: 10px 14px;
  border-radius: 8px;
}
.meta-strip span { display: block; font-size: 12px; color: #60787b; }
.sig-list {
  display: grid;
  gap: 8px;
  background: #fbfdfd;
  border: 1px dashed #b9cecb;
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 13px;
}
.act-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-top: 12px;
}
.act-row input { flex: 1 1 240px; margin-top: 0; }
.dlg-end {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
}
.form-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px 14px;
}
.form-grid .span-3 { grid-column: span 3; }
.form-grid label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: #365255; }
.empty { text-align: center; padding: 26px; color: #7c9294; }
@media (max-width: 800px) {
  .meta-strip,
  .form-grid { grid-template-columns: 1fr; }
  .form-grid .span-3 { grid-column: span 1; }
}
</style>
