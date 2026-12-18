<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElDialog, ElMessage, ElMessageBox, ElOption, ElSelect } from "element-plus";
import { Plus, Refresh, Search, Printer } from "@element-plus/icons-vue";
import SignaturePad from "./SignaturePad.vue";

type Row = Record<string, any>;

const props = defineProps<{
  data: Row;
  can: (a: string, w?: number, s?: number) => boolean;
  any: (a: string) => boolean;
  api: (path: string, body?: Row) => Promise<any>;
  focusId?: number | null;
}>();

const emit = defineEmits(["reload", "focused"]);

const list = ref<Row[]>([]);
const loading = ref(false);
const busy = ref(false);
const statusFilter = ref("全部");
const query = ref("");

const formDialog = ref(false);
const editingId = ref<number | null>(null);
const form = ref<Row>({});

const detailDialog = ref(false);
const detail = ref<Row | null>(null);
const inspectLines = ref<Row[]>([]);
const rejectReason = ref("");
const supplierSig = ref("");
const keeperSig = ref("");

const isAdmin = computed(() => props.data.user.role === "admin");
const canDeliver = computed(() => props.can("deliver"));
const canReceive = computed(() => props.any("receive"));

const catalog = computed(
  () => new Map<number, Row>(props.data.items.map((r: Row) => [r.id, r])),
);
const roomMap = computed(
  () => new Map<number, string>(props.data.warehouses.map((r: Row) => [r.id, r.name])),
);
const shelfMap = computed(
  () => new Map<number, Row>(props.data.shelves.map((r: Row) => [r.id, r])),
);
const receiveShelves = computed(() =>
  (props.data.shelves as Row[]).filter(
    (s) => s.active && props.can("receive", s.warehouse_id, s.id),
  ),
);
const receiveWarehouses = computed(() => {
  const ids = new Set(receiveShelves.value.map((s) => s.warehouse_id));
  return (props.data.warehouses as Row[]).filter((w) => ids.has(w.id));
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
function genDeliveryDoc() {
  const iso = nowBeijing(19);
  return `SH-${iso.slice(0, 10).replace(/-/g, "")}-${iso.slice(11, 19).replace(/:/g, "")}-${randChars(2)}`;
}
function genBatch(itemId?: number) {
  const day = nowBeijing(10).replace(/-/g, "");
  const code = catalog.value.get(itemId!)?.code || "";
  const tag = String(code).replace(/[^A-Za-z0-9]/g, "").slice(-4).toUpperCase();
  return tag ? `LOT-${day}-${tag}-${randChars(3)}` : `LOT-${day}-${randChars(4)}`;
}

function itemLabel(itemId: number) {
  const it = catalog.value.get(itemId);
  if (!it) return "物资 #" + itemId;
  return [it.code, it.name, it.brand, it.model, it.spec].filter(Boolean).join(" · ");
}

function blankLine(): Row {
  return { item_id: undefined, qty: "", cost: "", batch: "", expiry: "", remark: "" };
}

async function fetchList() {
  loading.value = true;
  try {
    list.value = await props.api("deliveries");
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

const statusTabs = ["全部", "待验收", "待更正", "待签字", "已入库", "已取消"];
const counts = computed(() => {
  const map: Record<string, number> = { 全部: list.value.length };
  for (const s of statusTabs.slice(1)) {
    map[s] = list.value.filter((r) => r.status === s).length;
  }
  return map;
});

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase();
  return list.value.filter((r) => {
    if (statusFilter.value !== "全部" && r.status !== statusFilter.value) return false;
    if (!q) return true;
    const itemsText = (r.lines as Row[]).map((l) => itemLabel(l.item_id)).join(" ");
    return [r.document, r.supplier_name, r.note, r.reject_reason, itemsText]
      .join(" ")
      .toLowerCase()
      .includes(q);
  });
});

function statusClass(s: string) {
  if (s === "已入库") return "st-done";
  if (s === "待签字") return "st-sign";
  if (s === "待更正") return "st-warn";
  if (s === "已取消") return "st-off";
  return "st-wait";
}

function openCreate(reviseRow?: Row) {
  if (reviseRow) {
    editingId.value = reviseRow.id;
    form.value = {
      document: reviseRow.document,
      supplier_dept_id: reviseRow.supplier_dept_id,
      supplier_name: reviseRow.supplier_name,
      delivered_at: nowBeijing(16),
      note: reviseRow.note || "",
      lines: (reviseRow.lines as Row[]).map((l) => ({
        item_id: l.item_id,
        qty: l.qty,
        cost: l.cost,
        batch: l.batch || "",
        expiry: l.expiry || "",
        remark: l.remark || "",
      })),
    };
  } else {
    editingId.value = null;
    form.value = {
      document: genDeliveryDoc(),
      supplier_dept_id: props.data.supplier_depts?.[0]?.id ?? null,
      supplier_name: "",
      delivered_at: nowBeijing(16),
      note: "",
      lines: [blankLine()],
    };
  }
  formDialog.value = true;
}

function onItemChange(l: Row) {
  const it = catalog.value.get(l.item_id);
  l.batch = it?.expiry_required ? genBatch(l.item_id) : "";
  l.expiry = "";
}

async function submitDelivery() {
  if (busy.value) return;
  busy.value = true;
  try {
    const lines = (form.value.lines as Row[]).map((l) => ({
      item_id: l.item_id,
      qty: l.qty,
      cost: l.cost,
      batch: l.batch || "",
      expiry: l.expiry || null,
      remark: l.remark || "",
    }));
    if (editingId.value) {
      await props.api(`deliveries/${editingId.value}/revise`, {
        delivered_at: form.value.delivered_at || null,
        note: form.value.note || "",
        lines,
      });
      ElMessage.success("送货单已更正并重新提交验收");
    } else {
      await props.api("deliveries", {
        document: form.value.document,
        supplier_dept_id: isAdmin.value ? form.value.supplier_dept_id || null : null,
        supplier_name: form.value.supplier_name || "",
        delivered_at: form.value.delivered_at || null,
        note: form.value.note || "",
        lines,
      });
      ElMessage.success("送货单已提交，等待库房核验");
    }
    formDialog.value = false;
    await fetchList();
    if (detailDialog.value && editingId.value) {
      await openDetail(editingId.value);
    }
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function openDetail(id: number) {
  busy.value = true;
  try {
    const row = await props.api(`deliveries/${id}`);
    detail.value = row;
    supplierSig.value = "";
    keeperSig.value = "";
    rejectReason.value = row.reject_reason || "";
    const defWh = receiveWarehouses.value.length === 1 ? receiveWarehouses.value[0]?.id : undefined;
    inspectLines.value = (row.lines as Row[]).map((l) => {
      const wh = l.warehouse_id || defWh;
      const racks = receiveShelves.value.filter((s) => s.warehouse_id === wh);
      return {
        line_id: l.id,
        item_id: l.item_id,
        qty: l.qty,
        accepted_qty: l.accepted_qty || l.qty,
        cost: l.cost,
        batch: l.batch,
        expiry: l.expiry,
        warehouse_id: wh,
        shelf_id: l.shelf_id || (racks.length === 1 ? racks[0]?.id : undefined),
        remark: l.remark || "",
      };
    });
    detailDialog.value = true;
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function submitInspect() {
  if (!detail.value || busy.value) return;
  if (inspectLines.value.some((l) => !l.warehouse_id || !l.shelf_id || !l.accepted_qty)) {
    ElMessage.error("请为每行填写实收合格数量、目标库房和货架");
    return;
  }
  busy.value = true;
  try {
    await props.api(`deliveries/${detail.value.id}/inspect`, {
      lines: inspectLines.value.map((l) => ({
        line_id: l.line_id,
        accepted_qty: l.accepted_qty,
        warehouse_id: l.warehouse_id,
        shelf_id: l.shelf_id,
        remark: l.remark || "",
      })),
    });
    ElMessage.success("核验分仓完成，请供收双方手写签字");
    await fetchList();
    await openDetail(detail.value.id);
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function submitReject() {
  if (!detail.value || busy.value) return;
  if (!rejectReason.value.trim()) {
    ElMessage.error("请填写退回原因或差异说明");
    return;
  }
  busy.value = true;
  try {
    await props.api(`deliveries/${detail.value.id}/reject`, {
      reason: rejectReason.value.trim(),
      lines: inspectLines.value.map((l) => ({
        line_id: l.line_id,
        accepted_qty: l.accepted_qty,
        remark: l.remark || "",
      })),
    });
    ElMessage.success("已退回供应商更正");
    await fetchList();
    await openDetail(detail.value.id);
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function submitSign(side: "supplier" | "keeper") {
  if (!detail.value || busy.value) return;
  const signature = side === "supplier" ? supplierSig.value : keeperSig.value;
  if (!signature) {
    ElMessage.error("请先在签名框内手写签名");
    return;
  }
  busy.value = true;
  try {
    const res = await props.api(`deliveries/${detail.value.id}/sign`, {
      side,
      version: detail.value.version,
      signature,
    });
    if (res.posted) {
      ElMessage.success("双方签字完成，物资已自动过账入库");
      emit("reload");
    } else {
      ElMessage.success((side === "supplier" ? "供方" : "收方") + "签字已保存，等待另一方签字");
    }
    await fetchList();
    await openDetail(detail.value.id);
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function cancelDelivery(row: Row) {
  try {
    await ElMessageBox.confirm(`确定取消送货单 ${row.document} 吗？`, "取消送货单", {
      confirmButtonText: "确认取消",
      cancelButtonText: "返回",
    });
  } catch {
    return;
  }
  busy.value = true;
  try {
    await props.api(`deliveries/${row.id}/cancel`, {});
    ElMessage.success("送货单已取消");
    detailDialog.value = false;
    await fetchList();
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function printReceipt() {
  window.print();
}

const formTotal = computed(() => {
  let sum = 0;
  for (const l of (form.value.lines || []) as Row[]) {
    const q = Number(l.qty);
    const c = Number(l.cost);
    if (Number.isFinite(q) && Number.isFinite(c) && q > 0 && c >= 0) sum += q * c;
  }
  return sum.toFixed(2);
});
</script>

<template>
  <div class="bar">
    <h1>送货交接</h1>
    <button
      v-if="canDeliver"
      type="button"
      class="primary"
      @click="openCreate()"
    >
      <Plus />发起送货单
    </button>
  </div>

  <section class="panel">
    <div class="tools">
      <div class="status-pills" role="group" aria-label="送货单状态筛选">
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
          aria-label="搜索送货单"
          placeholder="单号、供应商或物资"
          v-model="query"
        />
      </label>
      <button type="button" aria-label="刷新" @click="fetchList">
        <Refresh />
      </button>
    </div>

    <div class="scroll card-table" tabindex="0" role="region" aria-label="送货单列表">
      <table>
        <thead>
          <tr>
            <th scope="col">送货单号</th>
            <th scope="col">供应商</th>
            <th scope="col">版本</th>
            <th scope="col">送货时间</th>
            <th scope="col">明细 / 金额</th>
            <th scope="col">签字进度</th>
            <th scope="col">状态</th>
            <th scope="col">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in filtered" :key="r.id">
            <th scope="row"><b>{{ r.document }}</b></th>
            <td data-label="供应商">{{ r.supplier_name }}</td>
            <td data-label="版本">v{{ r.version }}</td>
            <td data-label="送货时间">{{ r.delivered_at.replace("T", " ") }}</td>
            <td data-label="明细 / 金额">{{ r.lines.length }} 项 · ¥ {{ r.total_amount }}</td>
            <td data-label="签字进度">
              <span class="sign-mini" :class="{ done: r.supplier_signed }">
                供{{ r.supplier_signed ? "✓" : "○" }}
              </span>
              <span class="sign-mini" :class="{ done: r.keeper_signed }">
                收{{ r.keeper_signed ? "✓" : "○" }}
              </span>
            </td>
            <td data-label="状态">
              <span class="st-tag" :class="statusClass(r.status)">
                {{ r.status }}
              </span>
            </td>
            <td class="actions" data-label="操作">
              <button type="button" @click="openDetail(r.id)">
                {{ r.status === "待签字" ? "查看 / 签字" : r.status === "待验收" && canReceive ? "核验分仓" : "详情" }}
              </button>
              <button
                v-if="r.can_supplier && ['待验收', '待更正'].includes(r.status)"
                type="button"
                @click="openCreate(r)"
              >
                更正
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="!filtered.length" class="empty">
      {{ loading ? "正在加载送货单..." : "暂无符合条件的送货单" }}
    </div>
  </section>

  <!-- 发起 / 更正送货单弹窗 -->
  <ElDialog
    v-model="formDialog"
    :title="editingId ? '更正并重提送货单' : '发起供应商送货单'"
    width="min(880px,96vw)"
    top="4vh"
    destroy-on-close
    :close-on-click-modal="false"
  >
    <form @submit.prevent="submitDelivery">
      <div class="pair">
        <label>
          送货单号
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
              @click="form.document = genDeliveryDoc()"
            >
              自动生成
            </button>
          </div>
        </label>
        <label>
          送货时间（北京）
          <input type="datetime-local" v-model="form.delivered_at" required />
        </label>
      </div>

      <div v-if="!editingId && isAdmin" class="pair">
        <label>
          所属供应商部门
          <select v-model="form.supplier_dept_id">
            <option :value="null">手动填写名称</option>
            <option
              v-for="d in data.supplier_depts || []"
              :key="d.id"
              :value="d.id"
            >
              {{ d.name }}
            </option>
          </select>
        </label>
        <label>
          供应商名称（未选部门时填写）
          <input v-model="form.supplier_name" maxlength="80" placeholder="例如：鲜禾食品配送" />
        </label>
      </div>

      <label>
        送货备注
        <input v-model="form.note" maxlength="300" placeholder="车牌、温控或交付说明（选填）" />
      </label>

      <div class="lines-head">
        <b>送货明细（合计估算 ¥ {{ formTotal }}）</b>
        <button type="button" class="gen-btn" @click="form.lines.push(blankLine())">
          <Plus />添加物资行
        </button>
      </div>

      <div v-for="(l, idx) in form.lines" :key="idx" class="del-line">
        <div class="del-grid">
          <label>
            物资
            <ElSelect
              v-model="l.item_id"
              filterable
              placeholder="搜索编码、名称或品牌"
              @change="onItemChange(l)"
            >
              <ElOption
                v-for="it in data.items"
                :key="it.id"
                :value="it.id"
                :label="itemLabel(it.id)"
              />
            </ElSelect>
          </label>
          <label>
            送货数量 {{ catalog.get(l.item_id)?.unit || "" }}
            <input v-model="l.qty" required inputmode="decimal" placeholder="正数" />
          </label>
          <label>
            供货单价（元）
            <input v-model="l.cost" required inputmode="decimal" placeholder="元" />
          </label>
        </div>
        <div class="del-sub">
          <label>
            批号{{ catalog.get(l.item_id)?.expiry_required ? " *" : "" }}
            <div class="input-with-btn">
              <input
                v-model="l.batch"
                maxlength="80"
                :required="!!catalog.get(l.item_id)?.expiry_required"
                placeholder="效期物资自动生成"
                autocorrect="off"
                autocapitalize="none"
                spellcheck="false"
              />
              <button
                type="button"
                class="gen-btn"
                @click="l.batch = genBatch(l.item_id)"
              >
                生成
              </button>
            </div>
          </label>
          <label>
            到期日{{ catalog.get(l.item_id)?.expiry_required ? " *" : "" }}
            <input
              type="date"
              v-model="l.expiry"
              :required="!!catalog.get(l.item_id)?.expiry_required"
            />
          </label>
          <label>
            行备注
            <input v-model="l.remark" maxlength="200" placeholder="选填" />
          </label>
          <button
            type="button"
            class="del-rm"
            :disabled="form.lines.length <= 1"
            @click="form.lines.splice(idx, 1)"
          >
            删除
          </button>
        </div>
      </div>

      <div class="end">
        <button type="button" @click="formDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">
          {{ editingId ? "提交更正版本" : "提交送货单" }}
        </button>
      </div>
    </form>
  </ElDialog>

  <!-- 送货单详情 / 核验分仓 / 双方手写签字弹窗 -->
  <ElDialog
    v-model="detailDialog"
    :title="detail ? `送货交接单 · ${detail.document} (v${detail.version})` : '送货详情'"
    width="min(940px,96vw)"
    top="4vh"
    destroy-on-close
    :close-on-click-modal="false"
  >
    <div v-if="detail" class="receipt-sheet">
      <div class="steps-bar">
        <span :class="{ done: true }">1. 供应商送货</span>
        <span :class="{ done: ['待签字', '已入库'].includes(detail.status), active: ['待验收', '待更正'].includes(detail.status) }">
          2. 库房核验分仓
        </span>
        <span :class="{ done: detail.status === '已入库', active: detail.status === '待签字' }">
          3. 双方手写签字
        </span>
        <span :class="{ done: detail.status === '已入库' }">
          4. 自动过账入库
        </span>
      </div>

      <div class="meta-box">
        <div><span>供应商</span><b>{{ detail.supplier_name }}</b></div>
        <div><span>送货时间</span><b>{{ detail.delivered_at.replace("T", " ") }}</b></div>
        <div><span>当前状态</span><b class="st-tag" :class="statusClass(detail.status)">{{ detail.status }}</b></div>
        <div><span>合计金额</span><b>¥ {{ detail.total_amount }}</b></div>
      </div>
      <p v-if="detail.note" class="note-line">送货备注：{{ detail.note }}</p>
      <div v-if="detail.reject_reason" class="reject-banner" role="alert">
        <b>退回更正意见：</b>{{ detail.reject_reason }}
      </div>

      <!-- 库管验收分仓编辑态 -->
      <template v-if="detail.status === '待验收' && canReceive">
        <div class="scroll card-table" tabindex="0" role="region" aria-label="验收分仓明细">
          <table>
            <thead>
              <tr>
                <th scope="col">物资</th>
                <th scope="col">批次 / 效期</th>
                <th scope="col">送货数</th>
                <th scope="col">实收合格数</th>
                <th scope="col">单价</th>
                <th scope="col">入库库房</th>
                <th scope="col">入库货架</th>
                <th scope="col">核验备注</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(l, idx) in inspectLines" :key="l.line_id">
                <th scope="row">{{ itemLabel(l.item_id) }}</th>
                <td data-label="批次 / 效期">{{ l.batch || "—" }}<br /><small>{{ l.expiry || "非效期" }}</small></td>
                <td data-label="送货数">{{ l.qty }} {{ catalog.get(l.item_id)?.unit }}</td>
                <td data-label="实收合格数" class="cell-ctrl">
                  <input v-model="l.accepted_qty" inputmode="decimal" />
                </td>
                <td data-label="单价">{{ l.cost }}</td>
                <td data-label="入库库房" class="cell-ctrl">
                  <select
                    v-model="l.warehouse_id"
                    @change="l.shelf_id = receiveShelves.find((s) => s.warehouse_id === l.warehouse_id)?.id"
                  >
                    <option :value="undefined" disabled>选库房</option>
                    <option v-for="w in receiveWarehouses" :key="w.id" :value="w.id">
                      {{ w.name }}
                    </option>
                  </select>
                </td>
                <td data-label="入库货架" class="cell-ctrl">
                  <select v-model="l.shelf_id" :disabled="!l.warehouse_id">
                    <option :value="undefined" disabled>选货架</option>
                    <option
                      v-for="s in receiveShelves.filter((s) => s.warehouse_id === l.warehouse_id)"
                      :key="s.id"
                      :value="s.id"
                    >
                      {{ s.name }}
                    </option>
                  </select>
                </td>
                <td data-label="核验备注" class="cell-ctrl">
                  <input v-model="l.remark" placeholder="差异说明" />
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="inspect-actions">
          <div class="reject-box">
            <input v-model="rejectReason" placeholder="若数量或质量有差异，请填写退回更正原因..." />
            <button type="button" class="warn-btn" :disabled="busy" @click="submitReject">
              退回供应商更正
            </button>
          </div>
          <button type="button" class="primary" :disabled="busy" @click="submitInspect">
            核验通过并分仓，进入双方签字
          </button>
        </div>
      </template>

      <!-- 只读明细表（待更正 / 待签字 / 已入库 / 已取消） -->
      <div v-else class="scroll card-table" tabindex="0" role="region" aria-label="送货交接明细">
        <table>
          <thead>
            <tr>
              <th scope="col">物资</th>
              <th scope="col">批号 / 到期日</th>
              <th scope="col">送货数</th>
              <th scope="col">实收数</th>
              <th scope="col">单价</th>
              <th scope="col">金额</th>
              <th scope="col">目标库房 / 货架</th>
              <th scope="col">备注</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="l in detail.lines" :key="l.id">
              <th scope="row">{{ itemLabel(l.item_id) }}</th>
              <td data-label="批号 / 到期日">{{ l.batch || "—" }}<br /><small>{{ l.expiry || "非效期" }}</small></td>
              <td data-label="送货数">{{ l.qty }} {{ catalog.get(l.item_id)?.unit }}</td>
              <td data-label="实收数"><b>{{ l.accepted_qty || l.qty }}</b> {{ catalog.get(l.item_id)?.unit }}</td>
              <td data-label="单价">{{ l.cost }}</td>
              <td data-label="金额">¥ {{ l.amount }}</td>
              <td data-label="目标库房 / 货架">
                {{ l.warehouse_id ? roomMap.get(l.warehouse_id) || "库房#" + l.warehouse_id : "未分配" }}
                <small v-if="l.shelf_id"> / {{ shelfMap.get(l.shelf_id)?.name || "货架#" + l.shelf_id }}</small>
              </td>
              <td data-label="备注">{{ l.remark || "—" }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 双方签字区 -->
      <div v-if="['待签字', '已入库'].includes(detail.status)" class="sign-grid">
        <div class="sign-card">
          <div class="sign-head">
            <b>供方签字（{{ detail.supplier_name }}）</b>
            <span :class="detail.supplier_signed ? 'on' : 'off'">
              {{ detail.supplier_signed ? "已签字" : "待签字" }}
            </span>
          </div>
          <template v-if="detail.supplier_signed">
            <img :src="detail.supplier_signature" alt="供应商手写签名" class="sig-img" />
            <small>签署人：{{ detail.supplier_sign_name }} · {{ detail.supplier_signed_at?.replace("T", " ") }}</small>
          </template>
          <template v-else-if="detail.status === '待签字' && detail.can_supplier">
            <SignaturePad v-model="supplierSig" label="供应商经办人手写签名" />
            <button type="button" class="primary sign-btn" :disabled="busy" @click="submitSign('supplier')">
              供方确认签字
            </button>
          </template>
          <p v-else class="wait-txt">等待供应商经办人签署</p>
        </div>

        <div class="sign-card">
          <div class="sign-head">
            <b>收方签字（库房验收人）</b>
            <span :class="detail.keeper_signed ? 'on' : 'off'">
              {{ detail.keeper_signed ? "已签字" : "待签字" }}
            </span>
          </div>
          <template v-if="detail.keeper_signed">
            <img :src="detail.keeper_signature" alt="库管手写签名" class="sig-img" />
            <small>签署人：{{ detail.keeper_sign_name }} · {{ detail.keeper_signed_at?.replace("T", " ") }}</small>
          </template>
          <template v-else-if="detail.status === '待签字' && detail.can_keeper_sign">
            <SignaturePad v-model="keeperSig" label="库房管理员手写签名" />
            <button type="button" class="primary sign-btn" :disabled="busy" @click="submitSign('keeper')">
              库管确认签字
            </button>
          </template>
          <p v-else class="wait-txt">等待具备对应库房权限的库管员签署</p>
        </div>
      </div>

      <div class="end">
        <button
          v-if="detail.can_supplier && ['待验收', '待更正'].includes(detail.status)"
          type="button"
          class="primary"
          @click="openCreate(detail)"
        >
          更正送货单
        </button>
        <button
          v-if="detail.can_supplier && !['已入库', '已取消'].includes(detail.status)"
          type="button"
          class="warn-btn"
          :disabled="busy"
          @click="cancelDelivery(detail)"
        >
          取消送货单
        </button>
        <button
          v-if="detail.status === '已入库'"
          type="button"
          class="gen-btn"
          @click="printReceipt"
        >
          <Printer />打印签收回执
        </button>
        <button type="button" @click="detailDialog = false">关闭</button>
      </div>
    </div>
  </ElDialog>
</template>

<style scoped>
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
  border: 1px solid #dce8e5;
  margin-left: 0 !important;
}
.pill.active {
  background: #0d9488;
  color: white;
  border-color: #0d9488;
}
.tools label.search {
  margin-left: auto;
}
.tools > button {
  margin-left: 0;
}
.st-tag {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
}
.st-wait {
  background: #e0f2fe;
  color: #0369a1;
}
.st-warn {
  background: #fef3c7;
  color: #b45309;
}
.st-sign {
  background: #ede9fe;
  color: #6d28d9;
}
.st-done {
  background: #dcfce7;
  color: #15803d;
}
.st-off {
  background: #f1f5f9;
  color: #64748b;
}
.sign-mini {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 5px;
  font-size: 12px;
  margin-right: 4px;
  background: #f1f5f9;
  color: #64748b;
}
.sign-mini.done {
  background: #dcfce7;
  color: #15803d;
  font-weight: 600;
}
.lines-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 18px 0 8px;
}
.del-line {
  background: #f6faf9;
  border: 1px solid #dcebe7;
  border-radius: 10px;
  padding: 12px;
  margin-top: 10px;
}
.del-grid {
  display: grid;
  grid-template-columns: 2fr 1fr 1fr;
  gap: 10px;
}
.del-sub {
  display: grid;
  grid-template-columns: 1.4fr 1fr 1fr auto;
  gap: 10px;
  align-items: end;
  margin-top: 8px;
}
.del-line label {
  margin: 0;
  font-size: 13px;
}
.del-rm {
  color: #b91c1c;
  background: #fee2e2;
  min-height: 38px;
}
.steps-bar {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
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
.steps-bar span.active {
  background: #e0f2fe;
  color: #0369a1;
  font-weight: 600;
}
.steps-bar span.done {
  background: #dcfce7;
  color: #15803d;
  font-weight: 600;
}
.meta-box {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 10px;
  background: #f7fbfa;
  border: 1px solid #dfece9;
  border-radius: 10px;
  padding: 12px 14px;
  margin-bottom: 12px;
}
.meta-box span {
  display: block;
  font-size: 12px;
  color: #5b7876;
}
.meta-box b {
  color: #143b39;
}
.note-line {
  margin: 6px 0 12px;
}
.reject-banner {
  background: #fef3c7;
  border: 1px solid #fcd34d;
  color: #92400e;
  padding: 10px 14px;
  border-radius: 9px;
  margin-bottom: 12px;
}
.inspect-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 14px;
  flex-wrap: wrap;
}
.reject-box {
  display: flex;
  gap: 8px;
  flex: 1;
  min-width: 260px;
}
.reject-box input {
  margin-top: 0 !important;
}
.warn-btn {
  background: #fef3c7;
  color: #b45309;
  border: 1px solid #fcd34d;
  white-space: nowrap;
}
.sign-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
  margin-top: 16px;
}
.sign-card {
  border: 1px solid #d8e8e4;
  border-radius: 12px;
  padding: 14px;
  background: #fafdfb;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.sign-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.sig-img {
  width: 100%;
  max-height: 120px;
  object-fit: contain;
  background: white;
  border: 1px solid #e1ecea;
  border-radius: 8px;
  padding: 6px;
}
.sign-btn {
  align-self: flex-end;
}
.wait-txt {
  text-align: center;
  padding: 28px 0;
  margin: 0;
}
@media (max-width: 720px) {
  .del-grid,
  .del-sub,
  .sign-grid {
    grid-template-columns: 1fr;
  }
  .steps-bar {
    grid-template-columns: 1fr 1fr;
    gap: 6px;
  }
  .meta-box {
    grid-template-columns: 1fr 1fr;
    padding: 10px 12px;
  }
  .inspect-actions {
    flex-direction: column;
    align-items: stretch;
  }
  .reject-box {
    flex-direction: column;
    min-width: 0;
  }
  .del-rm {
    width: 100%;
  }
}
</style>
