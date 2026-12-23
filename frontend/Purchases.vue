<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import {
  ElDialog,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElSelect,
} from "element-plus";
import {
  Plus,
  Refresh,
  Search,
  Setting,
  DocumentChecked,
  Box,
  Download,
  Upload,
} from "@element-plus/icons-vue";
import ItemBatchPicker from "./ItemBatchPicker.vue";
import { downloadFile, uploadSpreadsheet } from "./fileHelpers";

type Row = Record<string, any>;

const props = defineProps<{
  data: Row;
  can: (a: string, w?: number, s?: number) => boolean;
  any: (a: string) => boolean;
  api: (path: string, body?: Row) => Promise<any>;
  focusId?: number | null;
}>();

const emit = defineEmits(["reload", "focused", "openDelivery"]);

const list = ref<Row[]>([]);
const loading = ref(false);
const busy = ref(false);
const statusFilter = ref("全部");
const query = ref("");
const threshold = ref(String(props.data.purchase_threshold || "2000.00"));
const requireVice = ref<boolean>(props.data.purchase_require_vice !== false);
const selectedIds = ref<Set<number>>(new Set());
const batchPickerOpen = ref(false);

const formDialog = ref(false);
const editingId = ref<number | null>(null);
const form = ref<Row>({});

const detailDialog = ref(false);
const detail = ref<Row | null>(null);
const approveComment = ref("");
const rejectReason = ref("");
const approveMap = ref<Record<number, string>>({});
const dispatchDeptId = ref<number | undefined>();

const settingsDialog = ref(false);
const thresholdInput = ref("2000.00");
const requireViceInput = ref(true);

const decideDialog = ref(false);
const decideTarget = ref<Row | null>(null);
const decideMode = ref<"new" | "existing" | "skip">("new");
const decideForm = ref<Row>({});

const toDelDialog = ref(false);
const toDelForm = ref<Row>({});

const directDialog = ref(false);
const directForm = ref<Row>({});

const isAdmin = computed(() => props.data.user.role === "admin");
const canCreate = computed(() => props.can("purchase"));
const canEditThreshold = computed(
  () => isAdmin.value || props.can("purchase_final"),
);
const catalog = computed(
  () => new Map<number, Row>((props.data.items || []).map((r: Row) => [r.id, r])),
);
const catList = computed(() => (props.data.categories || []) as Row[]);
const receiveShelves = computed(() =>
  ((props.data.shelves || []) as Row[]).filter(
    (s) => s.active && props.can("receive", s.warehouse_id, s.id),
  ),
);
const receiveWarehouses = computed(() => {
  const ids = new Set(receiveShelves.value.map((s) => s.warehouse_id));
  return ((props.data.warehouses || []) as Row[]).filter((w) => ids.has(w.id));
});

const itemStockMap = computed(() => {
  const map = new Map<number, number>();
  for (const b of (props.data.balances || []) as Row[]) {
    map.set(b.item_id, (map.get(b.item_id) || 0) + Number(b.qty || 0));
  }
  return map;
});

function nowBeijing(sliceLen = 16) {
  return new Date(Date.now() + 28800000).toISOString().slice(0, sliceLen);
}
function randChars(n: number) {
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const arr = new Uint8Array(n);
  crypto.getRandomValues(arr);
  return Array.from(arr, (v) => chars[v % chars.length]).join("");
}
function genPurchaseDoc() {
  const iso = nowBeijing(19);
  return `SG-${iso.slice(0, 10).replace(/-/g, "")}-${iso.slice(11, 19).replace(/:/g, "")}-${randChars(2)}`;
}
function genDeliveryDoc() {
  const iso = nowBeijing(19);
  return `SH-${iso.slice(0, 10).replace(/-/g, "")}-${iso.slice(11, 19).replace(/:/g, "")}-${randChars(2)}`;
}
function genInboundDoc() {
  const iso = nowBeijing(19);
  return `RK-${iso.slice(0, 10).replace(/-/g, "")}-${iso.slice(11, 19).replace(/:/g, "")}-${randChars(2)}`;
}
function genBatch(itemId?: number) {
  const day = nowBeijing(10).replace(/-/g, "");
  const code = catalog.value.get(itemId!)?.code || "";
  const tag = String(code).replace(/[^A-Za-z0-9]/g, "").slice(-4).toUpperCase();
  return tag ? `LOT-${day}-${tag}-${randChars(3)}` : `LOT-${day}-${randChars(4)}`;
}

function itemLabel(itemId?: number | null) {
  if (!itemId) return "";
  const it = catalog.value.get(itemId);
  if (!it) return "物资 #" + itemId;
  return [it.code, it.name, it.brand, it.model, it.spec].filter(Boolean).join(" · ");
}

function lineTitle(l: Row) {
  if (l.item_id) return itemLabel(l.item_id);
  return [l.temp_name, l.temp_spec].filter(Boolean).join(" · ");
}

function lineUnit(l: Row) {
  if (l.item_id) return catalog.value.get(l.item_id)?.unit || "";
  return l.temp_unit || "件";
}

function blankFormLine(): Row {
  return {
    mode: "catalog",
    item_id: undefined,
    temp_name: "",
    temp_spec: "",
    temp_unit: "件",
    requested_qty: "",
    est_cost: "0",
    remark: "",
  };
}

async function fetchList() {
  loading.value = true;
  try {
    const [rows, cfg] = await Promise.all([
      props.api("purchases"),
      props.api("purchases/settings").catch(() => null),
    ]);
    list.value = rows;
    if (cfg?.final_threshold !== undefined) {
      threshold.value = cfg.final_threshold;
    }
    if (cfg?.require_vice !== undefined) {
      requireVice.value = !!cfg.require_vice;
    }
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  fetchList();
  if (props.focusId) {
    openDetail(props.focusId);
    emit("focused");
  }
});

watch(
  () => props.focusId,
  (id) => {
    if (id) {
      openDetail(id);
      emit("focused");
    }
  },
);

const statusTabs = [
  "全部",
  "待初审",
  "待分管审核",
  "待终审",
  "已批准",
  "部分入库",
  "已完成",
  "已驳回",
  "已取消",
];
const counts = computed(() => {
  const m: Record<string, number> = { 全部: list.value.length };
  for (const s of statusTabs.slice(1)) m[s] = 0;
  for (const r of list.value) m[r.status] = (m[r.status] || 0) + 1;
  return m;
});

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase();
  return list.value.filter((r) => {
    if (statusFilter.value !== "全部" && r.status !== statusFilter.value) return false;
    if (!q) return true;
    const text = [
      r.document,
      r.requester_name,
      r.department_name,
      r.supplier_name,
      r.reason,
      ...r.lines.map((l: Row) => lineTitle(l)),
    ]
      .join(" ")
      .toLowerCase();
    return text.includes(q);
  });
});

function statusClass(st: string) {
  return (
    {
      待初审: "st-wait",
      待分管审核: "st-final",
      待终审: "st-final",
      已批准: "st-approved",
      部分入库: "st-part",
      已完成: "st-done",
      已驳回: "st-rej",
      已取消: "st-off",
    }[st] || "st-wait"
  );
}

const formTotal = computed(() => {
  const sum = ((form.value.lines || []) as Row[]).reduce((acc, l) => {
    const q = Number(l.requested_qty || 0);
    const c = Number(l.est_cost || 0);
    return acc + (Number.isFinite(q * c) ? q * c : 0);
  }, 0);
  return sum.toFixed(2);
});

const formExceedsThreshold = computed(
  () => Number(formTotal.value) > Number(threshold.value || 0),
);

function openCreate(existing?: Row) {
  if (existing) {
    editingId.value = existing.id;
    form.value = {
      document: existing.document,
      dept_label: existing.dept_label || existing.department_name || "",
      urgency: existing.urgency || "常规",
      needed_by: existing.needed_by || "",
      supplier_dept_id: existing.supplier_dept_id ?? undefined,
      supplier_name: existing.supplier_name || "",
      reason: existing.reason || "",
      lines: existing.lines.map((l: Row) => ({
        mode: l.item_id ? "catalog" : "temp",
        item_id: l.item_id ?? undefined,
        temp_name: l.temp_name || "",
        temp_spec: l.temp_spec || "",
        temp_unit: l.temp_unit || "件",
        requested_qty: l.requested_qty,
        list_price: l.list_price || l.est_cost || "0",
        est_cost: l.est_cost,
        remark: l.remark || "",
      })),
    };
  } else {
    editingId.value = null;
    form.value = {
      document: genPurchaseDoc(),
      dept_label: "",
      urgency: "常规",
      needed_by: "",
      supplier_dept_id: undefined,
      supplier_name: "",
      reason: "",
      lines: [blankFormLine()],
    };
  }
  formDialog.value = true;
}

function toggleSel(id: number, on: boolean) {
  const next = new Set(selectedIds.value);
  if (on) next.add(id);
  else next.delete(id);
  selectedIds.value = next;
}

function exportPurchases() {
  const ids = [...selectedIds.value].join(",");
  downloadFile(
    `/api/purchases/export${ids ? "?ids=" + ids : ""}`,
    "低值易耗品申购表.xlsx",
  );
}

async function onImportPurchase(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  busy.value = true;
  try {
    const res = await uploadSpreadsheet("/api/purchases/import", file);
    editingId.value = null;
    form.value = {
      document: genPurchaseDoc(),
      dept_label: res.dept_label || "",
      urgency: "常规",
      needed_by: "",
      supplier_dept_id: undefined,
      supplier_name: "",
      reason: res.reason || "",
      lines: (res.lines || []).map((l: Row) => ({
        mode: l.item_id ? "catalog" : "temp",
        item_id: l.item_id ?? undefined,
        temp_name: l.temp_name || "",
        temp_spec: l.temp_spec || "",
        temp_unit: l.temp_unit || "件",
        requested_qty: l.requested_qty,
        list_price: l.list_price || l.est_cost || "0",
        est_cost: l.est_cost || "0",
        remark: l.remark || "",
      })),
    };
    formDialog.value = true;
    ElMessage.success(`已从表格解析 ${form.value.lines.length} 行申购明细，核对后点击提交`);
  } catch (err) {
    ElMessage.error((err as Error).message);
  } finally {
    busy.value = false;
  }
}

function onBatchPickConfirm(picked: Row[]) {
  const curLines = (form.value.lines || []).filter(
    (l: Row) => l.item_id || l.temp_name,
  );
  for (const it of picked) {
    if (curLines.some((l: Row) => l.item_id === it.id)) continue;
    curLines.push({
      mode: "catalog",
      item_id: it.id,
      temp_name: "",
      temp_spec: "",
      temp_unit: "件",
      requested_qty: "10",
      list_price: String(it.list_price || it.discount_price || 0),
      est_cost: String(it.discount_price || it.list_price || 0),
      remark: "",
    });
  }
  form.value.lines = curLines.length ? curLines : [blankFormLine()];
}

async function submitPurchase() {
  if (busy.value) return;
  busy.value = true;
  try {
    const payload: Row = {
      dept_label: form.value.dept_label || "",
      urgency: form.value.urgency,
      needed_by: form.value.needed_by || null,
      reason: form.value.reason || "",
      supplier_dept_id: form.value.supplier_dept_id || null,
      supplier_name: form.value.supplier_name || "",
      lines: (form.value.lines as Row[]).map((l) => ({
        item_id: l.mode === "catalog" ? l.item_id || null : null,
        temp_name: l.mode === "temp" ? l.temp_name : "",
        temp_spec: l.mode === "temp" ? l.temp_spec : "",
        temp_unit: l.mode === "temp" ? l.temp_unit : "",
        requested_qty: String(l.requested_qty || "").trim(),
        list_price: String(l.list_price || l.est_cost || "0").trim(),
        est_cost: String(l.est_cost || "0").trim(),
        in_catalog: l.mode === "catalog",
        remark: l.remark || "",
      })),
    };
    if (editingId.value) {
      await props.api(`purchases/${editingId.value}/revise`, payload);
      ElMessage.success("申购单已修改并重提初审");
    } else {
      payload.document = form.value.document;
      await props.api("purchases", payload);
      ElMessage.success("申购单已提交，等待部门初审");
    }
    formDialog.value = false;
    await fetchList();
    if (detailDialog.value && detail.value?.id === editingId.value) {
      await openDetail(editingId.value!);
    }
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function openDetail(id: number) {
  try {
    const d = await props.api(`purchases/${id}`);
    detail.value = d;
    approveComment.value = "";
    rejectReason.value = "";
    dispatchDeptId.value = d.supplier_dept_id ?? undefined;
    const amap: Record<number, string> = {};
    for (const l of d.lines) {
      amap[l.id] = String(l.approved_qty ?? l.requested_qty);
    }
    approveMap.value = amap;
    detailDialog.value = true;
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

async function submitApprove(tier: "first" | "vice" | "final") {
  if (!detail.value || busy.value) return;
  busy.value = true;
  try {
    const endpoint =
      tier === "first"
        ? `purchases/${detail.value.id}/first-approve`
        : tier === "vice"
          ? `purchases/${detail.value.id}/vice-approve`
          : `purchases/${detail.value.id}/final-approve`;
    const res = await props.api(endpoint, {
      comment: approveComment.value,
      lines: detail.value.lines.map((l: Row) => ({
        line_id: l.id,
        approved_qty: String(approveMap.value[l.id] || l.requested_qty).trim(),
      })),
    });
    ElMessage.success(
      res.status === "待分管审核"
        ? "部门/物业负责人审批通过，已转中心分管内设部门负责人审核"
        : res.status === "待终审"
          ? "已通过，转中心主要负责人审批"
          : "审批通过，已进入可执行采购状态",
    );
    await fetchList();
    await openDetail(detail.value.id);
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function submitReject() {
  if (!detail.value || busy.value) return;
  if (!rejectReason.value.trim()) {
    ElMessage.error("请填写驳回原因");
    return;
  }
  busy.value = true;
  try {
    await props.api(`purchases/${detail.value.id}/reject`, {
      reason: rejectReason.value.trim(),
    });
    ElMessage.success("申购单已驳回");
    await fetchList();
    await openDetail(detail.value.id);
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function cancelPurchase(row: Row) {
  try {
    await ElMessageBox.confirm(
      `确认取消申购单 ${row.document}？取消后不可恢复。`,
      "取消申购",
      { confirmButtonText: "确认取消", cancelButtonText: "返回" },
    );
  } catch {
    return;
  }
  busy.value = true;
  try {
    await props.api(`purchases/${row.id}/cancel`, {});
    ElMessage.success("申购单已取消");
    detailDialog.value = false;
    await fetchList();
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function fillDecideCode() {
  try {
    const res = await props.api(
      `items/next-code?category_id=${decideForm.value.category_id || ""}`,
    );
    decideForm.value.code = res?.code || "";
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

function openDecide(line: Row) {
  decideTarget.value = line;
  const canArch = detail.value?.can_archive_temp;
  decideMode.value = canArch ? "new" : "skip";
  decideForm.value = {
    existing_item_id: undefined,
    code: "",
    name: line.temp_name || "",
    spec: line.temp_spec || "",
    brand: "",
    model: "",
    unit: line.temp_unit || "件",
    category_id: catList.value[0]?.id,
    expiry_required: false,
    note: "",
  };
  decideDialog.value = true;
}

async function submitDecide() {
  if (!detail.value || !decideTarget.value || busy.value) return;
  busy.value = true;
  try {
    const body: Row =
      decideMode.value === "skip"
        ? { action: "skip", note: decideForm.value.note || "" }
        : decideMode.value === "existing"
          ? {
              action: "archive",
              existing_item_id: decideForm.value.existing_item_id,
              note: decideForm.value.note || "",
            }
          : {
              action: "archive",
              code: decideForm.value.code,
              name: decideForm.value.name,
              spec: decideForm.value.spec,
              brand: decideForm.value.brand || "",
              model: decideForm.value.model || "",
              unit: decideForm.value.unit,
              category_id: decideForm.value.category_id,
              expiry_required: !!decideForm.value.expiry_required,
              note: decideForm.value.note || "",
            };
    await props.api(
      `purchases/${detail.value.id}/lines/${decideTarget.value.id}/decide`,
      body,
    );
    ElMessage.success(
      decideMode.value === "skip" ? "已决定该临时品名不入库" : "已正式建档并纳入入库清单",
    );
    decideDialog.value = false;
    await fetchList();
    await openDetail(detail.value.id);
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function submitDispatch() {
  if (!detail.value || busy.value) return;
  if (!dispatchDeptId.value) {
    ElMessage.error("请选择要派发的供应商部门");
    return;
  }
  busy.value = true;
  try {
    await props.api(`purchases/${detail.value.id}/dispatch`, {
      supplier_dept_id: dispatchDeptId.value,
      supplier_name: "",
    });
    ElMessage.success("已派发至对应供应商，对方可一键转送货交接");
    await fetchList();
    await openDetail(detail.value.id);
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function openToDelivery() {
  if (!detail.value) return;
  const stockable = (detail.value.lines as Row[]).filter(
    (l) => l.stock_decision === "stock" && l.item_id && Number(l.remaining_qty) > 0,
  );
  if (!stockable.length) {
    ElMessage.info("当前无可转送货的已建档待交货明细");
    return;
  }
  toDelForm.value = {
    document: genDeliveryDoc(),
    delivered_at: nowBeijing(16),
    note: `关联申购单：${detail.value.document}`,
    lines: stockable.map((l) => ({
      purchase_line_id: l.id,
      item_id: l.item_id,
      max_qty: l.remaining_qty,
      qty: l.remaining_qty,
      cost: l.est_cost,
      batch: catalog.value.get(l.item_id)?.expiry_required ? genBatch(l.item_id) : "",
      expiry: "",
      remark: "",
    })),
  };
  toDelDialog.value = true;
}

async function submitToDelivery() {
  if (!detail.value || busy.value) return;
  busy.value = true;
  try {
    const res = await props.api(`purchases/${detail.value.id}/to-delivery`, {
      document: toDelForm.value.document,
      delivered_at: toDelForm.value.delivered_at,
      note: toDelForm.value.note || "",
      lines: (toDelForm.value.lines as Row[]).map((l) => ({
        purchase_line_id: l.purchase_line_id,
        qty: String(l.qty).trim(),
        cost: String(l.cost).trim(),
        batch: l.batch || "",
        expiry: l.expiry || null,
        remark: l.remark || "",
      })),
    });
    ElMessage.success(`已转为送货单 ${res.document}，进入库房验收与双签流程`);
    toDelDialog.value = false;
    await fetchList();
    await openDetail(detail.value.id);
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function openDirectReceive() {
  if (!detail.value) return;
  const stockable = (detail.value.lines as Row[]).filter(
    (l) => l.stock_decision === "stock" && l.item_id && Number(l.remaining_qty) > 0,
  );
  if (!stockable.length) {
    ElMessage.info("当前无可入库的已建档待交货明细");
    return;
  }
  const defWh = receiveWarehouses.value[0]?.id;
  const defSh = receiveShelves.value.find((s) => s.warehouse_id === defWh)?.id;
  directForm.value = {
    document: genInboundDoc(),
    lines: stockable.map((l) => ({
      purchase_line_id: l.id,
      item_id: l.item_id,
      max_qty: l.remaining_qty,
      cost: l.est_cost,
      batch: catalog.value.get(l.item_id)?.expiry_required ? genBatch(l.item_id) : "",
      expiry: "",
      places: [{ warehouse_id: defWh, shelf_id: defSh, qty: l.remaining_qty }],
    })),
  };
  directDialog.value = true;
}

async function submitDirectReceive() {
  if (!detail.value || busy.value) return;
  busy.value = true;
  try {
    const res = await props.api(`purchases/${detail.value.id}/direct-receive`, {
      document: directForm.value.document,
      lines: (directForm.value.lines as Row[]).map((l) => ({
        purchase_line_id: l.purchase_line_id,
        cost: String(l.cost).trim(),
        batch: l.batch || "",
        expiry: l.expiry || null,
        places: (l.places as Row[]).map((p) => ({
          warehouse_id: p.warehouse_id,
          shelf_id: p.shelf_id,
          qty: String(p.qty).trim(),
        })),
      })),
    });
    ElMessage.success(`直接入库成功（${res.document} · 申购状态：${res.status}）`);
    directDialog.value = false;
    await fetchList();
    await openDetail(detail.value.id);
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function openSettings() {
  thresholdInput.value = threshold.value;
  requireViceInput.value = requireVice.value;
  settingsDialog.value = true;
}

async function saveSettings() {
  if (busy.value) return;
  busy.value = true;
  try {
    const res = await props.api("purchases/settings", {
      final_threshold: String(thresholdInput.value).trim(),
      require_vice: requireViceInput.value,
    });
    threshold.value = res.final_threshold;
    requireVice.value = !!res.require_vice;
    settingsDialog.value = false;
    ElMessage.success(`审批阈值已更新为 ¥ ${res.final_threshold}`);
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function decisionLabel(d: string) {
  return (
    { stock: "拟入库", pending: "临时待定", skip: "不入库" }[d] || d
  );
}
</script>

<template>
  <div class="bar">
    <div>
      <h1>物资申购</h1>
      <small class="sub-hint">
        部门主管初审 → 超 ¥ {{ threshold }} 转财务/总经理终审 → 派发供应商送货或库管直接入库
      </small>
    </div>
    <div class="bar-right" style="flex-wrap:wrap">
      <button
        v-if="canEditThreshold"
        type="button"
        class="gen-btn"
        @click="openSettings"
      >
        <Setting />阈值 ¥{{ threshold }}
      </button>
      <button v-if="canCreate" type="button" @click="downloadFile('/api/purchases/template', '低值易耗品申购表模板.xlsx')">
        <Download />模板
      </button>
      <label v-if="canCreate" class="gen-btn upload-btn">
        <Upload />导入申购表
        <input type="file" accept=".xlsx,.xls,.csv" @change="onImportPurchase" />
      </label>
      <button type="button" @click="exportPurchases">
        <Download />导出申购表{{ selectedIds.size ? ` (${selectedIds.size})` : "" }}
      </button>
      <button
        v-if="canCreate"
        type="button"
        class="primary"
        @click="openCreate()"
      >
        <Plus />发起申购单
      </button>
    </div>
  </div>

  <section class="panel">
    <div class="tools">
      <div class="status-pills" role="group" aria-label="申购状态筛选">
        <button
          type="button"
          v-for="s in statusTabs"
          :key="s"
          class="pill"
          :class="{ active: statusFilter === s }"
          :aria-pressed="statusFilter === s"
          @click="statusFilter = s"
        >
          {{ s }} {{ counts[s] ?? 0 }}
        </button>
      </div>
      <label class="search">
        <Search />
        <input
          type="search"
          aria-label="搜索申购单"
          placeholder="单号、申请人、部门或物资"
          v-model="query"
        />
      </label>
      <button type="button" aria-label="刷新" @click="fetchList">
        <Refresh />
      </button>
    </div>

    <div class="scroll card-table" tabindex="0" role="region" aria-label="申购单列表">
      <table>
        <thead>
          <tr>
            <th scope="col" style="width:36px">选</th>
            <th scope="col">申购单号</th>
            <th scope="col">申请人 / 部门</th>
            <th scope="col">需求时间</th>
            <th scope="col">明细 / 估算总额</th>
            <th scope="col">审批流向</th>
            <th scope="col">状态</th>
            <th scope="col">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in filtered" :key="r.id">
            <td>
              <input
                type="checkbox"
                :checked="selectedIds.has(r.id)"
                @change="toggleSel(r.id, ($event.target as HTMLInputElement).checked)"
              />
            </td>
            <th scope="row">
              <b>{{ r.document }}</b>
              <span v-if="r.urgency === '紧急'" class="urg-tag">紧急</span>
            </th>
            <td data-label="申请人 / 部门">
              {{ r.requester_name }}
              <small v-if="r.department_name">{{ r.department_name }}</small>
            </td>
            <td data-label="需求时间">
              {{ r.needed_by || "—" }}
              <small>{{ r.created.slice(0, 10) }} 发起</small>
            </td>
            <td data-label="明细 / 估算总额">
              {{ r.lines.length }} 项 · ¥ {{ r.total_amount }}
              <small v-if="r.has_pending_temp" style="color:#b45309">含临时品名待定</small>
            </td>
            <td data-label="审批流向">
              <span>{{ r.needs_final ? "初审+终审" : "主管初审即可" }}</span>
              <small v-if="r.supplier_name">→ {{ r.supplier_name }}</small>
            </td>
            <td data-label="状态">
              <span class="st-tag" :class="statusClass(r.status)">
                {{ r.status }}
              </span>
            </td>
            <td class="actions" data-label="操作">
              <button type="button" @click="openDetail(r.id)">
                {{
                  r.can_first_approve
                    ? "去审批(1)"
                    : r.can_vice_approve
                      ? "去分管审(2)"
                      : r.can_final_approve
                        ? "去终审(3)"
                        : "详情 / 办理"
                }}
              </button>
              <button
                v-if="r.can_edit"
                type="button"
                @click="openCreate(r)"
              >
                修改
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="!filtered.length" class="empty">
      {{ loading ? "正在加载申购单..." : "暂无符合条件的申购单" }}
    </div>
  </section>

  <!-- 发起 / 修改申购单弹窗 -->
  <ElDialog
    v-model="formDialog"
    :title="editingId ? '修改并重提申购单' : '发起物资申购单'"
    width="min(900px,96vw)"
    top="4vh"
    destroy-on-close
    :close-on-click-modal="false"
  >
    <form @submit.prevent="submitPurchase">
      <div class="pair">
        <label>
          申购单号
          <div class="input-with-btn">
            <input
              v-model="form.document"
              required
              maxlength="80"
              :disabled="!!editingId"
              autocorrect="off"
              autocapitalize="none"
              spellcheck="false"
            />
            <button
              v-if="!editingId"
              type="button"
              class="gen-btn"
              @click="form.document = genPurchaseDoc()"
            >
              自动生成
            </button>
          </div>
        </label>
        <label>
          紧急程度
          <select v-model="form.urgency">
            <option value="常规">常规</option>
            <option value="紧急">紧急</option>
          </select>
        </label>
      </div>

      <div class="pair">
        <label>
          期望到货日期
          <input type="date" v-model="form.needed_by" />
        </label>
        <label>
          意向供应商（选填）
          <select v-model="form.supplier_dept_id">
            <option :value="undefined">暂不指定（待批准后派发或直采）</option>
            <option
              v-for="d in data.supplier_depts || []"
              :key="d.id"
              :value="d.id"
            >
              {{ d.name }}
            </option>
          </select>
        </label>
      </div>

      <label>
        申购事由 / 用途说明
        <input v-model="form.reason" maxlength="300" placeholder="例如：五一节前客房备品补货、维修更换" />
      </label>

      <div class="lines-head">
        <div>
          <b>申购明细（估算合计 ¥ {{ formTotal }}）</b>
          <small :style="{ color: formExceedsThreshold ? '#b45309' : '#0f766e' }">
            {{
              formExceedsThreshold
                ? `已超过终审阈值 ¥ ${threshold}，需经过「部门初审 + 财务/总经理终审」`
                : `未超终审阈值 ¥ ${threshold}，部门主管初审通过即可生效`
            }}
          </small>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="primary" @click="batchPickerOpen = true">
            <Plus />批量选择物资
          </button>
          <button type="button" class="gen-btn" @click="form.lines.push(blankFormLine())">
            <Plus />添加明细行
          </button>
        </div>
      </div>

      <div v-for="(l, idx) in form.lines" :key="idx" class="pur-line">
        <div class="mode-row">
          <div class="seg" role="group" aria-label="物资录入方式">
            <button
              type="button"
              :class="{ active: l.mode === 'catalog' }"
              @click="l.mode = 'catalog'"
            >
              选择档案物资
            </button>
            <button
              type="button"
              :class="{ active: l.mode === 'temp' }"
              @click="l.mode = 'temp'"
            >
              填写临时品名备注
            </button>
          </div>
          <button
            type="button"
            class="del-rm"
            :disabled="form.lines.length <= 1"
            @click="form.lines.splice(idx, 1)"
          >
            删除
          </button>
        </div>

        <div v-if="l.mode === 'catalog'" class="pur-grid">
          <label>
            档案物资
            <ElSelect v-model="l.item_id" filterable placeholder="搜索编码、名称、品牌">
              <ElOption
                v-for="it in data.items"
                :key="it.id"
                :value="it.id"
                :label="itemLabel(it.id) + (itemStockMap.has(it.id) ? `（现有 ${itemStockMap.get(it.id)} ${it.unit}）` : '')"
              />
            </ElSelect>
          </label>
          <label>
            申购数量 {{ catalog.get(l.item_id)?.unit || "" }}
            <input v-model="l.requested_qty" required inputmode="decimal" placeholder="正数" />
          </label>
          <label>
            预估单价（元）
            <input v-model="l.est_cost" required inputmode="decimal" placeholder="元" />
          </label>
        </div>

        <div v-else class="pur-grid-temp">
          <label>
            临时品名 *
            <input v-model="l.temp_name" required maxlength="120" placeholder="如：定制中秋月饼礼盒" />
          </label>
          <label>
            规格 / 型号备注
            <input v-model="l.temp_spec" maxlength="120" placeholder="如：8枚装 / 定制LOGO" />
          </label>
          <label>
            单位
            <input v-model="l.temp_unit" maxlength="16" placeholder="件/套/箱" />
          </label>
          <label>
            申购数量
            <input v-model="l.requested_qty" required inputmode="decimal" placeholder="正数" />
          </label>
          <label>
            预估单价（元）
            <input v-model="l.est_cost" required inputmode="decimal" placeholder="元" />
          </label>
        </div>

        <label style="margin-top:8px">
          行备注
          <input v-model="l.remark" maxlength="200" placeholder="紧急原因、质量要求或用途说明（选填）" />
        </label>
      </div>

      <div class="end">
        <button type="button" @click="formDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">
          {{ editingId ? "提交修改版" : "提交申购单" }}
        </button>
      </div>
    </form>
  </ElDialog>

  <!-- 申购详情 / 两级审批 / 临时品名入库决策 / 双路径履约弹窗 -->
  <ElDialog
    v-model="detailDialog"
    class="purchase-detail-dialog"
    :title="detail ? `申购单详情 · ${detail.document} (v${detail.version})` : '申购详情'"
    width="min(1280px,96vw)"
    top="3vh"
    destroy-on-close
    :close-on-click-modal="false"
  >
    <div v-if="detail" class="receipt-sheet">
      <div class="steps-bar">
        <span class="done">1. 发起申购</span>
        <span
          :class="{
            done: ['待分管审核', '待终审', '已批准', '部分入库', '已完成'].includes(detail.status),
            active: detail.status === '待初审',
          }"
        >
          2. 内设部门/物业负责人
        </span>
        <span
          :class="{
            done: ['待终审', '已批准', '部分入库', '已完成'].includes(detail.status),
            active: detail.status === '待分管审核',
          }"
        >
          3. 中心分管内设部门负责人
        </span>
        <span
          :class="{
            done: ['已批准', '部分入库', '已完成'].includes(detail.status),
            active: detail.status === '待终审',
          }"
        >
          4. {{ detail.needs_final ? "中心主要负责人" : "未超阈值(免终审)" }}
        </span>
        <span
          :class="{
            done: detail.status === '已完成',
            active: ['已批准', '部分入库'].includes(detail.status),
          }"
        >
          5. 送货或入库
        </span>
      </div>

      <div class="meta-box">
        <div><span>申请人 / 部门</span><b>{{ detail.requester_name }} · {{ detail.department_name || "未分部门" }}</b></div>
        <div><span>当前状态</span><b class="st-tag" :class="statusClass(detail.status)">{{ detail.status }}</b></div>
        <div><span>估算合计 / 阈值</span><b>¥ {{ detail.total_amount }} / ¥ {{ detail.threshold_snapshot }}</b></div>
        <div><span>期望到货 / 供应商</span><b>{{ detail.needed_by || "未指定" }} · {{ detail.supplier_name || "待定" }}</b></div>
      </div>

      <p v-if="detail.reason" class="note-line">申购事由：{{ detail.reason }}</p>
      <div v-if="detail.reject_reason" class="reject-banner" role="alert">
        <b>驳回原因：</b>{{ detail.reject_reason }}
      </div>
      <div v-if="detail.first_approver_name" class="approve-trail">
        <b>中心内设部门负责人（物业公司负责人）：</b>{{ detail.first_approver_name }}（{{ detail.first_approved_at?.replace("T", " ") }}）
        <span v-if="detail.first_comment"> · 意见：{{ detail.first_comment }}</span>
      </div>
      <div v-if="detail.vice_approver_name" class="approve-trail">
        <b>中心分管内设部门负责人：</b>{{ detail.vice_approver_name }}（{{ detail.vice_approved_at?.replace("T", " ") }}）
        <span v-if="detail.vice_comment"> · 意见：{{ detail.vice_comment }}</span>
      </div>
      <div v-if="detail.final_approver_name" class="approve-trail">
        <b>中心主要负责人：</b>{{ detail.final_approver_name }}（{{ detail.final_approved_at?.replace("T", " ") }}）
        <span v-if="detail.final_comment"> · 意见：{{ detail.final_comment }}</span>
      </div>

      <div class="scroll card-table detail-scroll" tabindex="0" role="region" aria-label="申购明细">
        <table class="detail-table">
          <thead>
            <tr>
              <th scope="col">物资 / 临时品名</th>
              <th scope="col">当前库存</th>
              <th scope="col">申购 / 核定数量</th>
              <th scope="col">已入库 / 待入库</th>
              <th scope="col">单价 / 小计</th>
              <th scope="col">入库决策</th>
              <th scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="l in detail.lines" :key="l.id">
              <th scope="row">
                {{ lineTitle(l) }}
                <small v-if="!l.item_id" style="color:#b45309">【临时品名备注】</small>
                <small v-if="l.remark">{{ l.remark }}</small>
              </th>
              <td data-label="当前库存">
                {{ l.current_stock !== null ? `${l.current_stock} ${lineUnit(l)}` : "未建档" }}
              </td>
              <td data-label="申购 / 核定数量" class="cell-ctrl">
                <template v-if="detail.can_first_approve || detail.can_final_approve">
                  <input
                    v-model="approveMap[l.id]"
                    inputmode="decimal"
                    style="max-width:110px"
                    aria-label="核定数量"
                  />
                  <small>原申购 {{ l.requested_qty }} {{ lineUnit(l) }}</small>
                </template>
                <template v-else>
                  <b>{{ l.effective_qty }} {{ lineUnit(l) }}</b>
                  <small v-if="l.approved_qty && l.approved_qty !== l.requested_qty">
                    原报 {{ l.requested_qty }}
                  </small>
                </template>
              </td>
              <td data-label="已入库 / 待入库">
                <span v-if="l.stock_decision === 'skip'">不入库</span>
                <template v-else>
                  {{ l.received_qty }} / <b>{{ l.remaining_qty }}</b> {{ lineUnit(l) }}
                  <small v-if="Number(l.in_transit_qty) > 0">在途 {{ l.in_transit_qty }}</small>
                </template>
              </td>
              <td data-label="单价 / 小计">¥ {{ l.est_cost }}<small>小计 ¥ {{ l.amount }}</small></td>
              <td data-label="入库决策">
                <span
                  class="dec-tag"
                  :class="`dec-${l.stock_decision}`"
                >
                  {{ decisionLabel(l.stock_decision) }}
                </span>
                <small v-if="l.decision_note">{{ l.decision_note }}</small>
              </td>
              <td class="actions" data-label="操作">
                <button
                  v-if="
                    !['已完成', '已取消'].includes(detail.status) &&
                    Number(l.received_qty) === 0 &&
                    ((l.stock_decision === 'pending' && (detail.can_archive_temp || detail.can_skip_temp)) ||
                      (!l.item_id && (detail.can_archive_temp || detail.can_skip_temp)))
                  "
                  type="button"
                  @click="openDecide(l)"
                >
                  决定是否入库
                </button>
                <span v-else>—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 三级审批操作区 -->
      <div v-if="detail.can_first_approve || detail.can_vice_approve || detail.can_final_approve" class="action-box">
        <div class="pair">
          <label>
            审批意见（选填）
            <input v-model="approveComment" maxlength="300" placeholder="如：同意采购、已核减部分数量" />
          </label>
          <label>
            驳回原因（仅驳回时必填）
            <input v-model="rejectReason" maxlength="300" placeholder="如：库存尚足、单价偏高" />
          </label>
        </div>
        <div class="end" style="margin-top:12px">
          <button type="button" class="warn-btn" :disabled="busy" @click="submitReject">
            驳回申购
          </button>
          <button
            type="button"
            class="primary"
            :disabled="busy"
            @click="
              submitApprove(
                detail.can_first_approve
                  ? 'first'
                  : detail.can_vice_approve
                    ? 'vice'
                    : 'final',
              )
            "
          >
            {{
              detail.can_first_approve
                ? "内设部门/物业负责人审批通过"
                : detail.can_vice_approve
                  ? "分管负责人审核通过"
                  : "中心主要负责人终审通过"
            }}
          </button>
        </div>
      </div>

      <!-- 双路径履约操作区 -->
      <div
        v-if="['已批准', '部分入库'].includes(detail.status)"
        class="fulfill-box"
      >
        <div class="fulfill-head">
          <b>采购执行与入库路径（双路径并行支持）</b>
          <small v-if="detail.has_pending_temp" style="color:#b45309">
            提示：尚有临时品名待管理员点击上方「决定是否入库」建档或标记不入库
          </small>
        </div>

        <div class="fulfill-grid">
          <div v-if="detail.can_dispatch" class="fulfill-card">
            <b>路径 ① 派发供应商 → 转「送货交接」</b>
            <div class="dispatch-row">
              <select v-model="dispatchDeptId">
                <option :value="undefined">选择供应商部门</option>
                <option
                  v-for="d in data.supplier_depts || []"
                  :key="d.id"
                  :value="d.id"
                >
                  {{ d.name }}
                </option>
              </select>
              <button type="button" class="gen-btn" :disabled="busy" @click="submitDispatch">
                派发 / 改派
              </button>
            </div>
            <button
              v-if="detail.can_to_delivery"
              type="button"
              class="primary"
              style="margin-top:8px"
              @click="openToDelivery"
            >
              <DocumentChecked />一键转为送货单
            </button>
          </div>
          <div v-else-if="detail.can_to_delivery" class="fulfill-card">
            <b>供应商送货交接</b>
            <p style="margin:6px 0 10px;font-size:13px">
              核对以下物资与批准数量后，可直接生成送货单并进入库房双签流程。
            </p>
            <button type="button" class="primary" @click="openToDelivery">
              <DocumentChecked />一键转为送货单
            </button>
          </div>

          <div v-if="detail.can_direct_receive" class="fulfill-card">
            <b>路径 ② 库管直接转「入库登记」</b>
            <p style="margin:6px 0 10px;font-size:13px">
              适用于自采/零星到货直接上架，过账后自动回写申购单已入库数量。
            </p>
            <button type="button" class="primary" @click="openDirectReceive">
              <Box />直接分仓入库登记
            </button>
          </div>
        </div>
      </div>

      <!-- 关联送货交接单列表 -->
      <div v-if="detail.linked_deliveries?.length" class="linked-box">
        <b>关联的送货交接单（{{ detail.linked_deliveries.length }} 笔）</b>
        <div class="linked-list">
          <div v-for="d in detail.linked_deliveries" :key="d.id" class="linked-item">
            <span>
              <b>{{ d.document }}</b> · {{ d.supplier_name }} ·
              <em class="st-tag">{{ d.status }}</em>
            </span>
            <button
              type="button"
              class="gen-btn"
              @click="detailDialog = false; emit('openDelivery', d.id)"
            >
              前往送货交接查看
            </button>
          </div>
        </div>
      </div>

      <div class="end">
        <button
          type="button"
          class="gen-btn"
          @click="downloadFile(`/api/purchases/export?ids=${detail.id}`, `申购表_${detail.document}.xlsx`)"
        >
          <Download />导出申购表(Excel)
        </button>
        <button
          v-if="detail.can_edit"
          type="button"
          class="primary"
          @click="detailDialog = false; openCreate(detail)"
        >
          修改申购单
        </button>
        <button
          v-if="detail.can_cancel"
          type="button"
          class="warn-btn"
          :disabled="busy"
          @click="cancelPurchase(detail)"
        >
          取消申购单
        </button>
        <button type="button" @click="detailDialog = false">关闭</button>
      </div>
    </div>
  </ElDialog>

  <!-- 临时品名入库决策弹窗 -->
  <ElDialog
    v-model="decideDialog"
    title="临时品名入库决策"
    width="min(560px,96vw)"
    destroy-on-close
  >
    <form v-if="decideTarget" @submit.prevent="submitDecide">
      <p>
        临时申报：<b>{{ lineTitle(decideTarget) }}</b>（{{ decideTarget.requested_qty }} {{ lineUnit(decideTarget) }}）
      </p>
      <div class="seg" style="margin:12px 0">
        <button
          v-if="detail?.can_archive_temp"
          type="button"
          :class="{ active: decideMode === 'new' }"
          @click="decideMode = 'new'"
        >
          新建正式物资建档
        </button>
        <button
          v-if="detail?.can_archive_temp"
          type="button"
          :class="{ active: decideMode === 'existing' }"
          @click="decideMode = 'existing'"
        >
          关联已有档案物资
        </button>
        <button
          type="button"
          :class="{ active: decideMode === 'skip' }"
          @click="decideMode = 'skip'"
        >
          不入库（零星直接消耗）
        </button>
      </div>

      <template v-if="decideMode === 'new'">
        <label>
          物资编码
          <div class="input-with-btn">
            <input
              v-model="decideForm.code"
              maxlength="80"
              placeholder="留空自动生成"
              autocorrect="off"
              autocapitalize="none"
              spellcheck="false"
            />
            <button
              type="button"
              class="gen-btn"
              :disabled="busy"
              @click="fillDecideCode"
            >
              自动生成
            </button>
          </div>
        </label>
        <label>所属分类 *
          <select v-model="decideForm.category_id" required>
            <option v-for="c in catList" :key="c.id" :value="c.id">{{ c.path }}</option>
          </select>
        </label>
        <div class="pair">
          <label>物资名称 *<input v-model="decideForm.name" required maxlength="80" /></label>
          <label>规格 *<input v-model="decideForm.spec" required maxlength="80" /></label>
        </div>
        <div class="pair">
          <label>品牌<input v-model="decideForm.brand" maxlength="80" /></label>
          <label>基本单位 *<input v-model="decideForm.unit" required maxlength="16" /></label>
        </div>
        <label style="display:flex;align-items:center;gap:8px">
          <input type="checkbox" v-model="decideForm.expiry_required" />
          启用效期管理（入库/送货必填批号与到期日）
        </label>
      </template>

      <label v-else-if="decideMode === 'existing'">
        选择已有档案物资 *
        <ElSelect v-model="decideForm.existing_item_id" filterable placeholder="搜索编码或名称">
          <ElOption v-for="it in data.items" :key="it.id" :value="it.id" :label="itemLabel(it.id)" />
        </ElSelect>
      </label>

      <label>
        决策说明（选填）
        <input v-model="decideForm.note" maxlength="200" placeholder="如：一次性宣传印刷品不纳入库房台账" />
      </label>

      <div class="end">
        <button type="button" @click="decideDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">确认决策</button>
      </div>
    </form>
  </ElDialog>

  <!-- 路径 ①：一键转送货交接单弹窗 -->
  <ElDialog
    v-model="toDelDialog"
    title="由申购单生成供应商送货单"
    width="min(760px,96vw)"
    destroy-on-close
  >
    <form @submit.prevent="submitToDelivery">
      <div class="pair">
        <label>
          送货单号
          <div class="input-with-btn">
            <input v-model="toDelForm.document" required maxlength="80" />
            <button type="button" class="gen-btn" @click="toDelForm.document = genDeliveryDoc()">自动生成</button>
          </div>
        </label>
        <label>送货时间（北京）<input type="datetime-local" v-model="toDelForm.delivered_at" required /></label>
      </div>
      <label>送货备注<input v-model="toDelForm.note" maxlength="300" /></label>
      <div v-for="l in toDelForm.lines" :key="l.purchase_line_id" class="pur-line">
        <b>{{ itemLabel(l.item_id) }}（剩余待交货 {{ l.max_qty }}）</b>
        <div class="pair">
          <label>本次送货数<input v-model="l.qty" required inputmode="decimal" /></label>
          <label>供货单价（元）<input v-model="l.cost" required inputmode="decimal" /></label>
        </div>
        <div class="pair">
          <label>
            批号{{ catalog.get(l.item_id)?.expiry_required ? " *" : "" }}
            <div class="input-with-btn">
              <input v-model="l.batch" :required="!!catalog.get(l.item_id)?.expiry_required" />
              <button type="button" class="gen-btn" @click="l.batch = genBatch(l.item_id)">生成</button>
            </div>
          </label>
          <label>
            到期日{{ catalog.get(l.item_id)?.expiry_required ? " *" : "" }}
            <input type="date" v-model="l.expiry" :required="!!catalog.get(l.item_id)?.expiry_required" />
          </label>
        </div>
      </div>
      <div class="end">
        <button type="button" @click="toDelDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">生成送货单并推送验收</button>
      </div>
    </form>
  </ElDialog>

  <!-- 路径 ②：库管直接转入库登记弹窗 -->
  <ElDialog
    v-model="directDialog"
    title="由申购单直接分仓入库"
    width="min(780px,96vw)"
    destroy-on-close
  >
    <form @submit.prevent="submitDirectReceive">
      <label>
        入库单号
        <div class="input-with-btn">
          <input v-model="directForm.document" required maxlength="80" />
          <button type="button" class="gen-btn" @click="directForm.document = genInboundDoc()">自动生成</button>
        </div>
      </label>
      <div v-for="l in directForm.lines" :key="l.purchase_line_id" class="pur-line">
        <b>{{ itemLabel(l.item_id) }}（剩余待入库 {{ l.max_qty }}）</b>
        <div class="pair">
          <label>单位成本（元）<input v-model="l.cost" required inputmode="decimal" /></label>
          <label>
            批号{{ catalog.get(l.item_id)?.expiry_required ? " *" : "" }}
            <div class="input-with-btn">
              <input v-model="l.batch" :required="!!catalog.get(l.item_id)?.expiry_required" />
              <button type="button" class="gen-btn" @click="l.batch = genBatch(l.item_id)">生成</button>
            </div>
          </label>
        </div>
        <label v-if="catalog.get(l.item_id)?.expiry_required">
          到期日 *<input type="date" v-model="l.expiry" required />
        </label>
        <div v-for="(p, pi) in l.places" :key="pi" class="pair" style="margin-top:8px">
          <label>
            入库库房
            <select
              v-model="p.warehouse_id"
              required
              @change="p.shelf_id = receiveShelves.find((s) => s.warehouse_id === p.warehouse_id)?.id"
            >
              <option v-for="w in receiveWarehouses" :key="w.id" :value="w.id">{{ w.name }}</option>
            </select>
          </label>
          <label>
            入库货架 / 数量
            <div class="input-with-btn">
              <select v-model="p.shelf_id" required>
                <option v-for="s in receiveShelves.filter((s) => s.warehouse_id === p.warehouse_id)" :key="s.id" :value="s.id">
                  {{ s.name }}
                </option>
              </select>
              <input v-model="p.qty" required inputmode="decimal" style="max-width:110px" />
            </div>
          </label>
        </div>
      </div>
      <div class="end">
        <button type="button" @click="directDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">确认入库并回写申购单</button>
      </div>
    </form>
  </ElDialog>

  <!-- 终审金额阈值配置弹窗 -->
  <ElDialog v-model="settingsDialog" title="设置两级审批金额阈值" width="min(420px,94vw)">
    <form @submit.prevent="saveSettings">
      <p>申购估算总额<strong>大于</strong>此阈值时，部门主管初审通过后将流转至「财务/总经理终审」；小于或等于此金额则初审直接生效。</p>
      <label>
        终审金额阈值（元）
        <input v-model="thresholdInput" required inputmode="decimal" />
      </label>
      <label style="display:flex;align-items:center;gap:8px;margin-top:10px">
        <input type="checkbox" v-model="requireViceInput" />
        超阈值时启用「中心分管内设部门负责人」二级审核（对齐《申购表》3 级签字栏）
      </label>
      <div class="end">
        <button type="button" @click="settingsDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">保存设置</button>
      </div>
    </form>
  </ElDialog>

  <ItemBatchPicker
    v-model="batchPickerOpen"
    title="批量选择申购物资"
    :items="data.items || []"
    :categories="catList"
    :balances="data.balances || []"
    @confirm="onBatchPickConfirm"
  />
</template>

<style scoped>
small {
  display: block;
  margin-top: 2px;
  color: #5b7876;
}
:deep(.card-table th),
:deep(.card-table td) {
  padding: 11px 12px;
}
.sub-hint {
  display: block;
  color: #5b7876;
  margin-top: 2px;
}
.status-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.pill {
  padding: 5px 11px;
  font-size: 13px;
  border-radius: 999px;
  background: #f1f6f5;
  color: #466865;
}
.pill.active {
  background: #0d9488;
  color: white;
  font-weight: 600;
}
.urg-tag {
  margin-left: 6px;
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 5px;
  background: #fee2e2;
  color: #b91c1c;
}
.st-tag {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  font-style: normal;
}
.st-wait { background: #e0f2fe; color: #0369a1; }
.st-final { background: #ede9fe; color: #6d28d9; }
.st-approved { background: #dcfce7; color: #15803d; }
.st-part { background: #fef3c7; color: #b45309; }
.st-done { background: #d1fae5; color: #065f46; }
.st-rej { background: #fee2e2; color: #b91c1c; }
.st-off { background: #f1f5f9; color: #64748b; }

.dec-tag {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 5px;
  font-size: 12px;
  font-weight: 600;
}
.dec-stock { background: #dcfce7; color: #15803d; }
.dec-pending { background: #fef3c7; color: #b45309; }
.dec-skip { background: #f1f5f9; color: #64748b; }

.lines-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin: 18px 0 8px;
}
.pur-line {
  background: #f6faf9;
  border: 1px solid #dcebe7;
  border-radius: 10px;
  padding: 12px;
  margin-top: 10px;
}
.pur-line label {
  margin: 4px 0 0;
  font-size: 13px;
}
.mode-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.seg {
  display: inline-flex;
  background: #e6f0ee;
  padding: 3px;
  border-radius: 8px;
  gap: 2px;
}
.seg button {
  padding: 5px 10px;
  font-size: 12px;
  border-radius: 6px;
  color: #466865;
}
.seg button.active {
  background: white;
  color: #0b7a6f;
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(11, 58, 52, 0.12);
}
.pur-grid {
  display: grid;
  grid-template-columns: 2fr 1fr 1fr;
  gap: 10px;
}
.pur-grid-temp {
  display: grid;
  grid-template-columns: 1.5fr 1.2fr 0.7fr 0.8fr 0.9fr;
  gap: 10px;
}
.del-rm {
  color: #b91c1c;
  background: #fee2e2;
  padding: 5px 10px;
  font-size: 12px;
}
.warn-btn {
  background: #fef3c7;
  color: #b45309;
  border: 1px solid #fcd34d;
  white-space: nowrap;
}
.upload-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 9px 14px;
  margin: 0;
  border-radius: 9px;
  cursor: pointer;
  position: relative;
  overflow: hidden;
  white-space: nowrap;
  font-size: inherit;
  line-height: inherit;
}
.upload-btn svg {
  width: 18px;
  height: 18px;
  flex: none;
}
.upload-btn input[type="file"] {
  position: absolute;
  inset: 0;
  opacity: 0;
  cursor: pointer;
  margin: 0;
}
.steps-bar {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 8px;
  margin-bottom: 14px;
}
.steps-bar span {
  text-align: center;
  padding: 8px 6px;
  border-radius: 8px;
  font-size: 13px;
  background: #f1f5f4;
  color: #647a78;
}
.steps-bar span.active { background: #e0f2fe; color: #0369a1; font-weight: 600; }
.steps-bar span.done { background: #dcfce7; color: #15803d; font-weight: 600; }
.meta-box {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  background: #f7fbfa;
  border: 1px solid #dfece9;
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 14px;
}
.meta-box span { display: block; font-size: 12px; color: #5b7876; margin-bottom: 2px; }
.meta-box b { color: #143b39; font-size: 14px; overflow-wrap: anywhere; }
.detail-scroll {
  max-height: 52vh;
}
.detail-table th,
.detail-table td {
  padding: 11px 12px;
  font-size: 13.5px;
}
.detail-table tbody th[scope="row"] {
  white-space: normal;
  min-width: 190px;
}
.detail-table td.actions {
  white-space: nowrap;
}
@media (max-width: 900px) {
  .meta-box {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 560px) {
  .meta-box {
    grid-template-columns: 1fr;
  }
}
.note-line,
.approve-trail {
  margin: 6px 0;
  font-size: 13px;
  color: #2f5452;
}
.reject-banner {
  background: #fef3c7;
  border: 1px solid #fcd34d;
  color: #92400e;
  padding: 10px 14px;
  border-radius: 9px;
  margin: 8px 0 12px;
}
.action-box,
.fulfill-box,
.linked-box {
  margin-top: 14px;
  border: 1px solid #dcebe7;
  border-radius: 12px;
  padding: 12px 14px;
  background: #fbfefd;
}
.fulfill-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.fulfill-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
  gap: 12px;
}
.fulfill-card {
  border: 1px solid #e1ecea;
  border-radius: 10px;
  padding: 12px;
  background: white;
}
.dispatch-row {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
.dispatch-row select {
  flex: 1;
  min-width: 0;
}
.linked-list {
  display: grid;
  gap: 8px;
  margin-top: 8px;
}
.linked-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 8px 10px;
  background: white;
  border: 1px solid #e1ecea;
  border-radius: 8px;
}
@media (max-width: 720px) {
  .pur-grid,
  .pur-grid-temp,
  .fulfill-grid {
    grid-template-columns: 1fr;
  }
  .steps-bar {
    grid-template-columns: 1fr 1fr;
    gap: 6px;
  }
  .dispatch-row {
    flex-direction: column;
  }
}
</style>
