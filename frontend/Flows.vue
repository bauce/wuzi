<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage, ElOption, ElSelect } from "element-plus";
import Allocations from "./Allocations.vue"
import IssueOrders from "./IssueOrders.vue"
import { Refresh, Plus } from "@element-plus/icons-vue";
type Row = Record<string, any>;
const props = defineProps<{
  data: Row;
  can: (a: string, w?: number, s?: number) => boolean;
  api: (path: string, body?: Row) => Promise<any>;
  focus?: { search?: string; ts: number } | null;
}>();
const emit = defineEmits(["reload", "opening", "focused"]);
const any = (a: string) =>
  props.data.user.grants.some((g: Row) => g.actions.includes(a));
const tabs = computed(() =>
  [
    { key: "entries", name: "物资流水", show: any("entries") },
    { key: "receive", name: "入库登记", show: any("receive") },
    {
      key: "issue_orders",
      name: "批量领用单",
      show:
        props.data.user.role === "admin" ||
        any("apply") ||
        any("approve") ||
        any("issue_supervise") ||
        any("issue"),
    },
    { key: "issue", name: "领用出库", show: any("issue") },
    { key: "transfer_out", name: "移库 / 移架", show: any("transfer_out") },
  ].filter((t) => t.show),
);
const tab = ref(tabs.value[0]?.key),
  busy = ref(false),

  error = ref("");
const page = ref(1),
  filters = ref<Row>({}),
  form = ref<Row>({});
const rooms = computed(
  () =>
    new Map<number, string>(
      props.data.warehouses.map((r: Row) => [r.id, r.name]),
    ),
);
const catalog = computed(
  () => new Map<number, Row>(props.data.items.map((r: Row) => [r.id, r])),
);
const describe = (r: Row) => {
  const item = catalog.value.get(r.item_id);
  return [item?.code, item?.name,item?.brand,item?.model, item?.spec].join(" ");
};
const time = (r: Row) => (r.occurred || r.created).replace("T", " ");
const doc = (r: Row) => r.document || "QC-" + r.id;
const operator = (r: Row) =>
  r.operator ? r.operator + " (" + r.username + ")" : r.username;
const operatorShort = (r: Row) => r.operator || r.username;
const itemTitle = (r: Row) => {
  const it = catalog.value.get(r.item_id);
  return [it?.name, it?.spec].filter(Boolean).join(" · ");
};
const itemSub = (r: Row) => {
  const it = catalog.value.get(r.item_id);
  return [it?.code, it?.brand, it?.model].filter(Boolean).join(" · ");
};
const contains = (q: string, ...values: string[]) =>
  !q || values.join(" ").toLowerCase().includes(q.trim().toLowerCase());
const logs = computed(() => {
  const f = filters.value;
  return (props.data.entries as Row[])
    .filter((r) => {
      const day = time(r).slice(0, 10);
      return (
        (!f.kind || r.kind === f.kind) &&
        (!f.w || f.w === r.warehouse_id) &&
        (!f.start || day >= f.start) &&
        (!f.end || day <= f.end) &&
        contains(f.person, operator(r), r.recipient) &&
        contains(f.search, describe(r), r.location, r.batch, doc(r))
      );
    })
    .sort((a, b) => time(b).localeCompare(time(a)) || b.id - a.id);
});
watch(filters, () => (page.value = 1), { deep: true });
const move = computed(() => tab.value === "transfer_out");
const sources = computed(() =>
  (props.data.balances as Row[]).filter((r) =>
    props.can(tab.value!, r.warehouse_id, r.shelf_id),
  ),
);
const src = computed(() =>
  sources.value.find((r) => r.id === form.value.balance_id),
);
const targets = computed(() =>
  (props.data.shelves as Row[]).filter(
    (s) =>
      s.active &&
      s.id !== src.value?.shelf_id &&
      props.can("transfer_in", s.warehouse_id, s.id),
  ),
);
const now = () => new Date(Date.now() + 28800000).toISOString().slice(0, 16);
function reset() {
  form.value = { request_id: crypto.randomUUID(), occurred: now() };
  error.value = "";

}
watch(tab, reset, { immediate: true });
watch(tabs, (v) => {
  if (!v.some((t) => t.key === tab.value)) tab.value = v[0]?.key;
});
watch(
  () => props.focus,
  (f) => {
    if (!f) return;
    if (any("entries")) {
      tab.value = "entries";
      filters.value = f.search ? { search: f.search } : {};
      page.value = 1;
    }
    emit("focused");
  },
  { immediate: true },
);
function complete(document: string) {
  ElMessage.success("已入账 · " + document);
  emit("reload");
  reset();
  page.value = 1;
  filters.value = { search: document };
  if (any("entries")) tab.value = "entries";
}
async function submit() {
  if (
    !src.value ||
    !form.value.qty ||
    !form.value.destination_id
  ) {
    error.value =
      "请填写完整的库存、数量和" + (move.value ? "目标位置" : "领用人");
    return;
  }
  busy.value = true;
  error.value = "";
  try {
    const result = await props.api(
      "transfers",
      form.value,
    );
    complete(result.document);
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <div class="bar">
    <h1>出入库管理</h1>
    <button v-if="any('openings')" @click="emit('opening')">
      <Plus />录入期初
    </button>
  </div>
  <section class="panel">
    <div class="tabs">
      <button
        v-for="t in tabs"
        :key="t.key"
        :class="{ current: tab === t.key }"
        :disabled="busy"
        @click="tab = t.key"
      >
        {{ t.name }}</button
      ><button
        aria-label="刷新"
        :disabled="busy"
        @click="
          emit('reload');
          page = 1;
        "
      >
        <Refresh />
      </button>
    </div>
    <template v-if="tab === 'entries'">
      <div class="filters">
        <label
          >物资 / 单号<input
            type="search"
            placeholder="名称、品牌、型号、货架或批号"
            v-model="filters.search"
        /></label>
        <label
          >人员<input
            type="search"
            placeholder="经办人或领用人"
            v-model="filters.person"
        /></label>
        <label
          >业务类型<select v-model="filters.kind">
            <option :value="undefined">全部类型</option>
            <option
              v-for="name in ['期初', '入库', '领用', '移出', '移入']"
              :key="name"
            >
              {{ name }}
            </option>
          </select></label
        >
        <label
          >库房<select v-model="filters.w">
            <option :value="undefined">全部库房</option>
            <option v-for="w in data.warehouses" :key="w.id" :value="w.id">
              {{ w.name }}
            </option>
          </select></label
        >
        <label
          >起始日期<input
            type="date"
            v-model="filters.start"
            :max="filters.end"
        /></label>
        <label
          >结束日期<input
            type="date"
            v-model="filters.end"
            :min="filters.start"
        /></label>
        <button @click="filters = {}">重置筛选</button>
      </div>
      <p class="error" v-if="filters.start > filters.end">
        结束日期不能早于起始日期
      </p>
      <div class="scroll card-table" tabindex="0" role="region" aria-label="物资流水">
        <table class="entries-table">
          <thead>
            <tr>
              <th>时间</th>
              <th>类型</th>
              <th>物资 / 规格</th>
              <th class="num">变动数量</th>
              <th>库房 / 货架</th>
              <th>经办 / 领用</th>
              <th v-if="any('amount') || any('cost')" class="num">金额 / 单价</th>
              <th>单号</th>
              <th>批号 / 到期</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in logs.slice((page - 1) * 20, page * 20)" :key="r.id">
              <th scope="row" :title="`${time(r)}（北京）`" class="col-time">
                <span>{{ time(r).slice(0, 10) }}</span>
                <small>{{ time(r).slice(11, 16) }}</small>
              </th>
              <td data-label="类型" class="col-kind">
                <span
                  :class="
                    ['移出', '移入'].includes(r.kind)
                      ? 'blue'
                      : r.kind === '领用'
                        ? 'amber'
                        : 'on'
                  "
                  >{{ r.kind }}</span
                >
              </td>
              <td data-label="物资 / 规格" class="col-item" :title="`${itemTitle(r)} ${itemSub(r)}`">
                <div class="clip">{{ itemTitle(r) }}</div>
                <small class="clip">{{ itemSub(r) }}</small>
              </td>
              <td data-label="变动数量" class="num" :class="Number(r.qty) > 0 ? 'positive' : 'negative'">
                {{ Number(r.qty) > 0 ? "+" : "" }}{{ Number(r.qty) }}
                {{ catalog.get(r.item_id)?.unit }}
              </td>
              <td data-label="库房 / 货架" class="col-loc" :title="`${rooms.get(r.warehouse_id)} / ${r.location}`">
                <div class="clip">{{ rooms.get(r.warehouse_id) }}</div>
                <small class="clip">{{ r.location }}</small>
              </td>
              <td data-label="经办 / 领用" class="col-person" :title="`${operator(r)}${r.recipient ? ' / 领用：' + r.recipient : ''}`">
                <div class="clip">{{ operatorShort(r) }}</div>
                <small v-if="r.recipient" class="clip">领：{{ r.recipient }}</small>
              </td>
              <td v-if="any('amount') || any('cost')" data-label="金额 / 单价" class="num col-money">
                <template v-if="any('amount')">
                  <span>¥ {{ r.amount ?? "—" }}</span>
                  <small v-if="any('cost')">单价 {{ r.cost ?? "—" }}</small>
                </template>
                <template v-else>
                  <span>{{ r.cost ?? "—" }}</span>
                </template>
              </td>
              <td data-label="单号" class="col-doc">
                <button class="link doc-btn" :title="doc(r)" @click="filters = { search: doc(r) }">
                  {{ doc(r) }}
                </button>
              </td>
              <td data-label="批号 / 到期" class="col-batch" :title="`${r.batch || ''}${r.expiry ? ' 到期 ' + r.expiry : ''}`">
                <div class="clip">{{ r.batch || "—" }}</div>
                <small v-if="r.expiry" class="clip">至 {{ r.expiry }}</small>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="empty" v-if="!logs.length">暂无符合条件的物资流水</div>
      <footer>
        共 {{ logs.length }} 条<button :disabled="page === 1" @click="page--">
          上一页</button
        >{{ page
        }}<button :disabled="page * 20 >= logs.length" @click="page++">
          下一页
        </button>
      </footer>
    </template>
    <IssueOrders v-else-if="tab==='issue_orders'" :data="data" :can="can" :api="api" @reload="emit('reload')"/>
    <Allocations v-else-if="tab==='receive'||tab==='issue'" :key="tab" :inbound="tab==='receive'" :data="data" :can="can" :api="api" @complete="complete" @busy="busy=$event" @reload="emit('reload')"/>
    <form
      v-else-if="move"
      @submit.prevent="submit"
      class="movement"
    >
      <h2>{{ move ? "移动库存" : "登记领用" }}</h2>
      <p>
        {{
          move
            ? "选择同仓其他货架或其他库房。确认后同时记入移出和移入流水。"
            : "领用后直接扣减对应库房、货架和批次的库存。"
        }}
      </p>
      <label
        >来源库存<ElSelect
          v-model="form.balance_id"
          placeholder="搜索物资、库房、货架或批次"
          filterable
          @change="form.destination_id = undefined"
        >
          <ElOption
            v-for="r in sources"
            :key="r.id"
            :value="r.id"
            :label="
              [
                describe(r),
                rooms.get(r.warehouse_id),
                r.location,
                r.batch,
                '余 ' + Number(r.qty) + catalog.get(r.item_id)?.unit,
              ]
                .filter(Boolean)
                .join(' · ')
            " /></ElSelect
      ></label>
      <p v-if="!sources.length">没有已授权的来源库存</p>
      <label
        >目标库房 / 货架<ElSelect
          v-model="form.destination_id"
          filterable
          placeholder="选择移入库房与货架"
          ><ElOption
            v-for="s in targets"
            :key="s.id"
            :value="s.id"
            :label="rooms.get(s.warehouse_id) + ' / ' + s.name" /></ElSelect
      ></label>
      <div class="pair">
        <label
          >{{ move ? "移动" : "领用" }}数量
          {{
            src
              ? "（可用 " +
                Number(src.qty) +
                " " +
                catalog.get(src.item_id)?.unit +
                "）"
              : ""
          }}<input
            inputmode="decimal"
            required
            v-model="form.qty"
            placeholder="请输入数量"
        /></label>
        <label
          >{{ move ? "移动" : "领用" }}时间（北京）<input
            type="datetime-local"
            required
            v-model="form.occurred"
        /></label>
      </div>
      <div class="end">
        <button type="button" @click="reset" :disabled="busy">重置</button
        ><button :disabled="busy" class="primary">
          {{ move ? "确认移动" : "确认领用" }}
        </button>
      </div>
    </form>
    <p role="alert" class="error" v-if="error">{{ error }}</p>
  </section>
</template>
<style scoped>
.tabs,
.filters {
  display: flex;
  gap: 12px;
  align-items: end;
  flex-wrap: wrap;
  padding: 16px 20px;
}
.tabs {
  border-bottom: 1px solid #edf2f1;
  padding-bottom: 0;
  gap: 6px;
}
.tabs button {
  border-radius: 6px 6px 0 0;
  border-bottom: 3px solid transparent;
  padding-bottom: 13px;
}
.tabs button:last-child {
  margin-left: auto;
}
.tabs .current {
  border-color: #087969;
  color: #036b5c;
  font-weight: bold;
  background: #eef8f5;
}
.filters label {
  flex: 1;
  min-width: 132px;
  font-size: 13px;
  color: #546c6c;
}
.filters select {
  display: block;
  width: 100%;
  margin-top: 6px;
}
.filters input,
.filters select {
  height: 39px;
  color: #193f3d;
}
.sheet,
.movement {
  padding: 22px 26px;
}
.movement {
  max-width: 780px;
}
h2 {
  margin: 0;
  font-size: 18px;
}
.upload {
  display: block;
  padding: 24px;
  border: 1px dashed #9bbdb8;
  background: #f6fbfa;
  border-radius: 10px;
  margin: 22px 0;
}
.upload input {
  max-width: 460px;
}
a,
.link,
.positive {
  color: #087969;
}
.link {
  padding: 0;
}
a {
  display: flex;
  align-items: center;
  gap: 5px;
  text-decoration: none;
}
a svg {
  width: 17px;
}
.negative,
.error {
  color: #b44924;
}
.error {
  padding: 0 22px;
}
small {
  display: block;
  color: #728885;
  margin-top: 3px;
}
.blue,
.amber {
  font-size: 13px;
  background: #edf3ff;
  color: #32599c;
  padding: 4px 9px;
  border-radius: 5px;
}
.amber {
  background: #fff2e3;
  color: #96510a;
}
.entries-table th,
.entries-table td {
  padding: 8px 10px;
  font-size: 13px;
  line-height: 1.35;
  vertical-align: middle;
}
.entries-table thead th {
  font-size: 12.5px;
}
.entries-table tbody th[scope="row"] {
  position: sticky;
  inset-inline-start: 0;
  background: white;
  z-index: 1;
}
.entries-table tbody tr:hover th[scope="row"] {
  background: #f2faf8;
}
.entries-table small {
  font-size: 11.5px;
  margin-top: 2px;
}
.entries-table .num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.entries-table .col-kind span {
  font-size: 12px;
  padding: 2px 7px;
}
.entries-table .col-item {
  max-width: 215px;
}
.entries-table .col-loc {
  max-width: 145px;
}
.entries-table .col-person {
  max-width: 125px;
}
.entries-table .col-batch {
  max-width: 140px;
}
.entries-table .clip {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.entries-table .doc-btn {
  font-size: 12.5px;
  max-width: 155px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: inline-block;
}
@container (width < 600px) {
  .entries-table .col-item,
  .entries-table .col-loc,
  .entries-table .col-person,
  .entries-table .col-batch,
  .entries-table .doc-btn {
    max-width: none;
  }
  .entries-table .clip {
    white-space: normal;
  }
  .entries-table .num {
    text-align: right;
  }
  .entries-table tbody th[scope="row"] {
    position: sticky;
    inset-block-start: 0;
    inset-inline-start: auto;
    z-index: 2;
  }
}
@media (max-width: 650px) {
  .movement,
  .sheet {
    padding: 14px;
  }
  .tabs {
    padding: 8px;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .tabs::-webkit-scrollbar {
    display: none;
  }
  .tabs button {
    padding: 7px 10px;
    white-space: nowrap;
    flex: none;
  }
  .filters {
    display: grid;
    grid-template-columns: 1fr;
    padding: 12px;
  }
  .filters label {
    flex: none;
  }
  .pair {
    grid-template-columns: 1fr;
  }
}
</style>
