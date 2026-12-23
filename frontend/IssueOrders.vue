<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElDialog, ElMessage, ElOption, ElSelect } from "element-plus";
import { Download, Plus, Refresh } from "@element-plus/icons-vue";
import ItemBatchPicker from "./ItemBatchPicker.vue";
import { downloadFile } from "./fileHelpers";

type Row = Record<string, any>;

const props = defineProps<{
  data: Row;
  can: (a: string, w?: number, s?: number) => boolean;
  api: (path: string, body?: Row) => Promise<any>;
}>();

const emit = defineEmits(["reload"]);

const orders = ref<Row[]>([]);
const loading = ref(false);
const busy = ref(false);
const selectedIds = ref<Set<number>>(new Set());

const createOpen = ref(false);
const pickerOpen = ref(false);
const form = ref<Row>({});
const formLines = ref<Row[]>([]);

const detailOpen = ref(false);
const detail = ref<Row | null>(null);
const actionComment = ref("");

const isAdmin = computed(() => props.data.user.role === "admin");
const canCreate = computed(
  () =>
    isAdmin.value ||
    props.can("apply") ||
    (props.data.user.grants || []).some((g: Row) => g.actions.includes("issue")),
);
const warehouses = computed<Row[]>(() => props.data.warehouses || []);
const recipients = computed<Row[]>(() => props.data.recipients || []);
const stockByWhItem = computed(() => {
  const m = new Map<string, number>();
  for (const b of (props.data.balances || []) as Row[]) {
    if (b.quality !== "合格") continue;
    const k = `${b.warehouse_id}:${b.item_id}`;
    m.set(k, (m.get(k) || 0) + Number(b.qty || 0));
  }
  return m;
});

function nowLocal() {
  return new Date(Date.now() + 28800000).toISOString().slice(0, 16);
}

async function fetchOrders() {
  loading.value = true;
  try {
    orders.value = await props.api("issue-orders");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    loading.value = false;
  }
}

onMounted(fetchOrders);

function openCreate() {
  form.value = {
    warehouse_id: warehouses.value[0]?.id,
    recipient_id: undefined,
    recipient_name: "",
    occurred: nowLocal(),
    purpose: "",
    note: "",
    need_approve: false,
  };
  formLines.value = [];
  createOpen.value = true;
}

function onPickedItems(picked: Row[]) {
  const defName =
    form.value.recipient_name ||
    recipients.value.find((u) => u.id === form.value.recipient_id)?.name ||
    "";
  const defTime = String(form.value.occurred || nowLocal()).replace("T", " ");
  for (const it of picked) {
    if (formLines.value.some((l) => l.item_id === it.id)) continue;
    formLines.value.push({
      item_id: it.id,
      code: it.code,
      name: it.name,
      spec: [it.brand, it.model, it.spec].filter(Boolean).join(" "),
      unit: it.unit,
      qty: "1",
      recipient_name: defName,
      use_time: defTime,
      purpose: form.value.purpose || "",
      note: "",
    });
  }
}

function applyDefaultsToAll() {
  const recName =
    form.value.recipient_name ||
    recipients.value.find((u) => u.id === form.value.recipient_id)?.name ||
    "";
  const tm = String(form.value.occurred || nowLocal()).replace("T", " ");
  const purp = form.value.purpose || "";
  for (const l of formLines.value) {
    if (recName) l.recipient_name = recName;
    if (tm) l.use_time = tm;
    if (purp) l.purpose = purp;
  }
  ElMessage.success("已填充默认领用信息至全部明细行");
}

async function submitCreate() {
  if (!form.value.warehouse_id) {
    ElMessage.warning("请选择出库库房");
    return;
  }
  const validLines = formLines.value.filter((l) => Number(l.qty) > 0);
  if (!validLines.length) {
    ElMessage.warning("请至少选择一项物资并填写大于 0 的数量");
    return;
  }
  busy.value = true;
  try {
    const recUser = recipients.value.find((u) => u.id === form.value.recipient_id);
    const res = await props.api("issue-orders", {
      warehouse_id: form.value.warehouse_id,
      recipient_id: form.value.recipient_id || null,
      recipient_name: form.value.recipient_name || recUser?.name || recUser?.username || "",
      occurred: form.value.occurred || nowLocal(),
      purpose: form.value.purpose || "",
      note: form.value.note || "",
      need_approve: !!form.value.need_approve,
      lines: validLines.map((l) => ({
        item_id: l.item_id,
        qty: String(l.qty),
        recipient_name: l.recipient_name || "",
        use_time: l.use_time || "",
        purpose: l.purpose || "",
        note: l.note || "",
      })),
    });
    ElMessage.success(`批量领用单已提交：${res.document}（${res.status}）`);
    createOpen.value = false;
    await fetchOrders();
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function toggleSel(id: number, on: boolean) {
  const next = new Set(selectedIds.value);
  if (on) next.add(id);
  else next.delete(id);
  selectedIds.value = next;
}

function exportSelected() {
  const ids = [...selectedIds.value].join(",");
  downloadFile(
    `/api/issue-orders/export${ids ? "?ids=" + ids : ""}`,
    "物品领用单.xlsx",
  );
}

function openDetail(row: Row) {
  detail.value = row;
  actionComment.value = "";
  detailOpen.value = true;
}

async function runAction(kind: "approve" | "issue" | "supervise" | "reject" | "cancel") {
  if (!detail.value) return;
  busy.value = true;
  try {
    const body =
      kind === "reject"
        ? { reason: actionComment.value.trim() || "不符合领用要求" }
        : kind === "cancel"
          ? {}
          : { comment: actionComment.value.trim() };
    await props.api(`issue-orders/${detail.value.id}/${kind}`, body);
    ElMessage.success("操作成功");
    await fetchOrders();
    const updated = orders.value.find((x) => x.id === detail.value?.id);
    if (updated) detail.value = updated;
    else detailOpen.value = false;
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function statusClass(s: string) {
  if (s === "已完成") return "st-ok";
  if (s === "待监督确认") return "st-warn";
  if (s === "已驳回" || s === "已取消") return "st-bad";
  return "st-info";
}
</script>

<template>
  <div class="io-wrap">
    <div class="io-bar">
      <button v-if="canCreate" type="button" class="primary" @click="openCreate">
        <Plus />批量选择发起领用
      </button>
      <button type="button" @click="exportSelected">
        <Download />导出物品领用单{{ selectedIds.size ? ` (${selectedIds.size})` : "" }}
      </button>
      <button type="button" @click="fetchOrders">
        <Refresh />刷新
      </button>
      <span class="io-hint">对应《物品领用单》格式与签字权限：审批 → 库管出库 → 监督确认</span>
    </div>

    <div tabindex="0" role="region" aria-label="批量领用单列表" class="table-wrapper">
      <table class="io-tbl">
        <thead>
          <tr>
            <th style="width: 38px">选</th>
            <th>领用单号</th>
            <th>库房</th>
            <th>领用人</th>
            <th>用途</th>
            <th>品项数</th>
            <th>状态</th>
            <th>时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="o in orders" :key="o.id">
            <td>
              <input
                type="checkbox"
                :checked="selectedIds.has(o.id)"
                @change="toggleSel(o.id, ($event.target as HTMLInputElement).checked)"
              />
            </td>
            <td class="mono">{{ o.document }}</td>
            <td>{{ o.warehouse_name }}</td>
            <td>{{ o.recipient_name }}</td>
            <td class="clip" :title="o.purpose">{{ o.purpose || "—" }}</td>
            <td>{{ o.lines.length }} 项</td>
            <td><span class="st-tag" :class="statusClass(o.status)">{{ o.status }}</span></td>
            <td class="mono">{{ o.occurred.replace("T", " ") }}</td>
            <td>
              <button type="button" class="link-btn" @click="openDetail(o)">查看/处理</button>
            </td>
          </tr>
          <tr v-if="!orders.length && !loading">
            <td colspan="9" class="empty">暂无批量领用单，点击「批量选择发起领用」创建</td>
          </tr>
        </tbody>
      </table>
    </div>

    <ElDialog v-model="createOpen" title="新建批量领用单（物品领用单）" width="min(1120px, 96vw)">
      <div class="io-grid">
        <label>
          出库库房 *
          <ElSelect v-model="form.warehouse_id" placeholder="选择库房">
            <ElOption v-for="w in warehouses" :key="w.id" :label="w.name" :value="w.id" />
          </ElSelect>
        </label>
        <label>
          系统领用人（可选）
          <ElSelect v-model="form.recipient_id" clearable filterable placeholder="选择在职人员">
            <ElOption
              v-for="u in recipients"
              :key="u.id"
              :label="`${u.name || u.username} (${u.username})`"
              :value="u.id"
            />
          </ElSelect>
        </label>
        <label>
          默认领用人姓名
          <input v-model="form.recipient_name" placeholder="手动填写姓名（可选）" />
        </label>
        <label>
          默认领用时间
          <input v-model="form.occurred" type="datetime-local" />
        </label>
        <label class="span-2">
          默认领用用途
          <input v-model="form.purpose" placeholder="例如：客房日常耗材补充 / 会议保障" />
        </label>
      </div>

      <div class="io-subbar">
        <button type="button" class="primary" @click="pickerOpen = true">
          <Plus />批量选择物资
        </button>
        <button type="button" :disabled="!formLines.length" @click="applyDefaultsToAll">
          将默认信息填充至全部行
        </button>
        <label class="chk-inline">
          <input v-model="form.need_approve" type="checkbox" /> 强制先走领用审批
        </label>
      </div>

      <div tabindex="0" role="region" aria-label="批量领用明细" class="table-wrapper">
        <table class="io-tbl">
          <thead>
            <tr>
              <th>物资名称</th>
              <th>规格型号</th>
              <th>单位</th>
              <th style="width: 90px">数量 *</th>
              <th style="width: 110px">现存可用</th>
              <th style="width: 110px">领用人</th>
              <th style="width: 150px">领用用途</th>
              <th style="width: 120px">备注</th>
              <th style="width: 52px">删</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(l, idx) in formLines" :key="l.item_id">
              <td><b>{{ l.name }}</b><div class="sub">{{ l.code }}</div></td>
              <td>{{ l.spec }}</td>
              <td>{{ l.unit }}</td>
              <td><input v-model="l.qty" type="number" min="0" step="any" class="cell-inp" /></td>
              <td class="num">{{ (stockByWhItem.get(`${form.warehouse_id}:${l.item_id}`) || 0).toFixed(2).replace(/\.00$/, "") }}</td>
              <td><input v-model="l.recipient_name" class="cell-inp" /></td>
              <td><input v-model="l.purpose" class="cell-inp" /></td>
              <td><input v-model="l.note" class="cell-inp" /></td>
              <td><button type="button" class="link-btn danger" @click="formLines.splice(idx, 1)">×</button></td>
            </tr>
            <tr v-if="!formLines.length">
              <td colspan="9" class="empty">请点击「批量选择物资」勾选领用物品</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="io-end">
        <button type="button" @click="createOpen = false">取消</button>
        <button type="button" class="primary" :disabled="busy" @click="submitCreate">
          提交批量领用单
        </button>
      </div>
    </ElDialog>

    <ElDialog v-model="detailOpen" :title="`物品领用单 · ${detail?.document || ''}`" width="min(980px, 96vw)">
      <template v-if="detail">
        <div class="meta-strip">
          <div><span>库房</span><b>{{ detail.warehouse_name }}</b></div>
          <div><span>发起人</span><b>{{ detail.requester_name }}</b></div>
          <div><span>领用人</span><b>{{ detail.recipient_name }}</b></div>
          <div><span>状态</span><span class="st-tag" :class="statusClass(detail.status)">{{ detail.status }}</span></div>
        </div>
        <div v-if="detail.reject_reason" class="rej-box">驳回原因：{{ detail.reject_reason }}</div>

        <div tabindex="0" role="region" aria-label="领用明细" class="table-wrapper" style="margin: 12px 0">
          <table class="io-tbl">
            <thead>
              <tr>
                <th>物资名称</th>
                <th>规格型号</th>
                <th>单位</th>
                <th class="num">数量</th>
                <th>领用人</th>
                <th>领用时间</th>
                <th>领用用途</th>
                <th>备注</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="l in detail.lines" :key="l.id">
                <td><b>{{ l.name }}</b></td>
                <td>{{ l.spec }}</td>
                <td>{{ l.unit }}</td>
                <td class="num">{{ Number(l.qty) }}</td>
                <td>{{ l.recipient_name }}</td>
                <td class="mono">{{ l.use_time }}</td>
                <td>{{ l.purpose }}</td>
                <td>{{ l.note }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="sig-row">
          <div class="sig-box">
            <span class="sig-title">库管</span>
            <p v-if="detail.keeper_name">{{ detail.keeper_name }} <small>({{ detail.issued_at?.slice(0, 10) }})</small></p>
            <p v-else class="muted">待库管确认出库</p>
            <small v-if="detail.keeper_comment">{{ detail.keeper_comment }}</small>
          </div>
          <div class="sig-box">
            <span class="sig-title">审批</span>
            <p v-if="detail.approver_name">{{ detail.approver_name }} <small>({{ detail.approved_at?.slice(0, 10) }})</small></p>
            <p v-else class="muted">{{ detail.need_approve ? "待审批" : "免审批" }}</p>
            <small v-if="detail.approve_comment">{{ detail.approve_comment }}</small>
          </div>
          <div class="sig-box">
            <span class="sig-title">监督</span>
            <p v-if="detail.supervisor_name">{{ detail.supervisor_name }} <small>({{ detail.supervised_at?.slice(0, 10) }})</small></p>
            <p v-else class="muted">待监督确认</p>
            <small v-if="detail.supervise_comment">{{ detail.supervise_comment }}</small>
          </div>
        </div>

        <div v-if="detail.can_approve || detail.can_issue || detail.can_supervise" class="act-box">
          <input v-model="actionComment" placeholder="审批/出库/监督意见或驳回原因（可选）" />
          <div class="act-btns">
            <button v-if="detail.can_approve" type="button" class="primary" :disabled="busy" @click="runAction('approve')">审批通过</button>
            <button v-if="detail.can_issue" type="button" class="primary" :disabled="busy" @click="runAction('issue')">库管确认出库</button>
            <button v-if="detail.can_supervise" type="button" class="primary" :disabled="busy" @click="runAction('supervise')">监督确认完成</button>
            <button v-if="detail.can_approve || detail.can_issue" type="button" class="danger-btn" :disabled="busy" @click="runAction('reject')">驳回</button>
          </div>
        </div>

        <div class="io-end">
          <button type="button" @click="downloadFile(`/api/issue-orders/export?ids=${detail.id}`, `物品领用单_${detail.document}.xlsx`)">
            <Download />导出 Excel
          </button>
          <button v-if="detail.can_cancel" type="button" class="danger-btn" :disabled="busy" @click="runAction('cancel')">取消单据</button>
          <button type="button" @click="detailOpen = false">关闭</button>
        </div>
      </template>
    </ElDialog>

    <ItemBatchPicker
      v-model="pickerOpen"
      title="批量选择领用物资"
      :items="data.items || []"
      :categories="data.categories || []"
      :balances="data.balances || []"
      :warehouse-id="form.warehouse_id"
      :preselected-ids="formLines.map((l) => l.item_id)"
      @confirm="onPickedItems"
    />
  </div>
</template>

<style scoped>
.io-wrap {
  padding: 16px 20px 20px;
}
.io-bar,
.io-subbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}
.io-hint {
  margin-left: auto;
  font-size: 12.5px;
  color: #5c7578;
}
.io-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px 14px;
  margin-bottom: 12px;
}
.io-grid .span-2 {
  grid-column: span 2;
}
.io-grid label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: #365255;
}
.chk-inline {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #365255;
}
.table-wrapper {
  overflow: auto;
  max-inline-size: 100%;
  max-block-size: min(480px, 60vh);
  border: 1px solid #d9e5e3;
  border-radius: 10px;
  container-type: inline-size;
}
.io-tbl {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 13px;
}
.io-tbl thead {
  position: sticky;
  inset-block-start: 0;
  z-index: 2;
}
.io-tbl th {
  background: #f2f7f6;
  color: #1f4043;
  padding: 9px 10px;
  border-bottom: 1px solid #d9e5e3;
  text-align: left;
  white-space: nowrap;
}
.io-tbl td {
  padding: 8px 10px;
  border-bottom: 1px solid #eef3f2;
  vertical-align: middle;
}
.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  white-space: nowrap;
}
.sub {
  font-size: 11.5px;
  color: #6d8588;
}
.clip {
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cell-inp {
  width: 100%;
  min-height: 30px;
  padding: 4px 6px;
  margin-top: 0;
  font-size: 12.5px;
}
.st-tag {
  display: inline-block;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}
.st-ok { background: #e6f6ed; color: #167947; }
.st-warn { background: #fff3df; color: #a15c00; }
.st-bad { background: #fdecec; color: #b42318; }
.st-info { background: #e7f1ff; color: #1d57a8; }
.link-btn {
  background: transparent;
  color: #087262;
  padding: 4px 8px;
  font-size: 12.5px;
}
.link-btn.danger { color: #b42318; }
.danger-btn {
  background: #fdecec;
  color: #b42318;
  border: 1px solid #f7c7c5;
}
.meta-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  background: #f4f8f7;
  padding: 12px 14px;
  border-radius: 10px;
}
.meta-strip span {
  display: block;
  font-size: 12px;
  color: #60787b;
}
.rej-box {
  margin-top: 10px;
  padding: 8px 12px;
  background: #fdecec;
  color: #b42318;
  border-radius: 8px;
  font-size: 13px;
}
.sig-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin-top: 12px;
}
.sig-box {
  border: 1px dashed #b9cecb;
  border-radius: 10px;
  padding: 10px 12px;
  background: #fbfdfd;
}
.sig-title {
  display: inline-block;
  font-weight: 700;
  color: #0f3d74;
  margin-bottom: 4px;
}
.sig-box p { margin: 0; font-size: 13px; }
.muted { color: #849a9c; }
.act-box {
  margin-top: 12px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.act-box input {
  flex: 1 1 240px;
  margin-top: 0;
}
.act-btns {
  display: flex;
  gap: 8px;
}
.io-end {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
}
.empty {
  text-align: center;
  padding: 28px;
  color: #7c9294;
}
@media (max-width: 800px) {
  .io-grid,
  .meta-strip,
  .sig-row {
    grid-template-columns: 1fr;
  }
  .io-grid .span-2 {
    grid-column: span 1;
  }
}
</style>
