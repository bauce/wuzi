<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElDialog, ElOption, ElSelect } from "element-plus";
import { Search } from "@element-plus/icons-vue";

type Row = Record<string, any>;

const props = defineProps<{
  modelValue: boolean;
  title?: string;
  items: Row[];
  categories: Row[];
  balances?: Row[];
  warehouseId?: number | null;
  preselectedIds?: number[];
}>();

const emit = defineEmits<{
  (e: "update:modelValue", v: boolean): void;
  (e: "confirm", picked: Row[]): void;
}>();

const kw = ref("");
const catId = ref<number>(0);
const page = ref(1);
const pageSize = 40;
const picked = ref<Map<number, Row>>(new Map());

const catMap = computed(() => {
  const m = new Map<number, Row>();
  for (const c of props.categories || []) m.set(c.id, c);
  return m;
});

const stockMap = computed(() => {
  const m = new Map<number, number>();
  for (const b of props.balances || []) {
    if (props.warehouseId && b.warehouse_id !== props.warehouseId) continue;
    m.set(b.item_id, (m.get(b.item_id) || 0) + Number(b.qty || 0));
  }
  return m;
});

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      kw.value = "";
      catId.value = 0;
      page.value = 1;
      const next = new Map<number, Row>();
      for (const id of props.preselectedIds || []) {
        const it = props.items.find((x) => x.id === id);
        if (it) next.set(id, it);
      }
      picked.value = next;
    }
  },
);

const subtreeIds = computed(() => {
  if (!catId.value) return null;
  const children = new Map<number | null, number[]>();
  for (const c of props.categories || []) {
    const arr = children.get(c.parent_id ?? null) || [];
    arr.push(c.id);
    children.set(c.parent_id ?? null, arr);
  }
  const ids = new Set<number>();
  const stack = [catId.value];
  while (stack.length) {
    const cur = stack.pop()!;
    if (!ids.has(cur)) {
      ids.add(cur);
      stack.push(...(children.get(cur) || []));
    }
  }
  return ids;
});

const filtered = computed(() => {
  const q = kw.value.trim().toLowerCase();
  const sub = subtreeIds.value;
  return (props.items || []).filter((it) => {
    if (sub && !sub.has(it.category_id)) return false;
    if (!q) return true;
    const cpath = catMap.value.get(it.category_id)?.path || "";
    return `${it.code} ${it.name} ${it.brand} ${it.model} ${it.spec} ${it.dept_name} ${cpath}`
      .toLowerCase()
      .includes(q);
  });
});

watch([kw, catId], () => {
  page.value = 1;
});

const totalPages = computed(() =>
  Math.max(1, Math.ceil(filtered.value.length / pageSize)),
);
const pageSlice = computed(() =>
  filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize),
);

function toggle(it: Row, checked: boolean) {
  const next = new Map(picked.value);
  if (checked) next.set(it.id, it);
  else next.delete(it.id);
  picked.value = next;
}

function togglePage(on: boolean) {
  const next = new Map(picked.value);
  for (const it of pageSlice.value) {
    if (on) next.set(it.id, it);
    else next.delete(it.id);
  }
  picked.value = next;
}

function confirm() {
  emit("confirm", [...picked.value.values()]);
  emit("update:modelValue", false);
}
</script>

<template>
  <ElDialog
    :model-value="modelValue"
    :title="title || '批量选择物资'"
    width="min(1040px, 96vw)"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="bp-bar">
      <div class="bp-search">
        <Search class="bp-ico" />
        <input v-model="kw" type="search" placeholder="搜索品名 / 编码 / 规格 / 部门" />
      </div>
      <ElSelect v-model="catId" filterable placeholder="全部分类" style="width: 220px">
        <ElOption :value="0" label="全部分类" />
        <ElOption
          v-for="c in categories"
          :key="c.id"
          :value="c.id"
          :label="c.path"
        />
      </ElSelect>
      <button type="button" @click="togglePage(true)">全选当前页</button>
      <button type="button" @click="togglePage(false)">取消当前页</button>
      <span class="bp-count">已选 <b>{{ picked.size }}</b> 项</span>
    </div>

    <div tabindex="0" role="region" aria-label="批量选择物资列表" class="table-wrapper">
      <table class="bp-tbl">
        <thead>
          <tr>
            <th style="width: 40px">选</th>
            <th>编码</th>
            <th>物资名称</th>
            <th>规格型号</th>
            <th>单位</th>
            <th>部门/分类</th>
            <th class="num">折前价</th>
            <th class="num">折后价</th>
            <th class="num">{{ warehouseId ? "本仓可用" : "总库存" }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="it in pageSlice"
            :key="it.id"
            :class="{ selected: picked.has(it.id) }"
            @click="toggle(it, !picked.has(it.id))"
          >
            <td @click.stop>
              <input
                type="checkbox"
                :checked="picked.has(it.id)"
                @change="toggle(it, ($event.target as HTMLInputElement).checked)"
              />
            </td>
            <td class="mono">{{ it.code }}</td>
            <td><b>{{ it.name }}</b></td>
            <td>{{ [it.brand, it.model, it.spec].filter(Boolean).join(" ") }}</td>
            <td>{{ it.unit }}</td>
            <td>{{ it.dept_name || catMap.get(it.category_id)?.name || "—" }}</td>
            <td class="num">{{ Number(it.list_price || 0).toFixed(2) }}</td>
            <td class="num accent">{{ Number(it.discount_price || it.list_price || 0).toFixed(2) }}</td>
            <td class="num">{{ (stockMap.get(it.id) || 0).toFixed(2).replace(/\.00$/, "") }}</td>
          </tr>
          <tr v-if="!pageSlice.length">
            <td colspan="9" class="empty">无匹配物资</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="bp-foot">
      <div class="pager">
        <span>共 {{ filtered.length }} 条 · 第 {{ page }}/{{ totalPages }} 页</span>
        <button type="button" :disabled="page <= 1" @click="page--">上一页</button>
        <button type="button" :disabled="page >= totalPages" @click="page++">下一页</button>
      </div>
      <div class="actions">
        <button type="button" @click="emit('update:modelValue', false)">取消</button>
        <button type="button" class="primary" :disabled="!picked.size" @click="confirm">
          确认加入（{{ picked.size }}）
        </button>
      </div>
    </div>
  </ElDialog>
</template>

<style scoped>
.bp-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}
.bp-search {
  position: relative;
  flex: 1 1 220px;
  max-width: 300px;
}
.bp-ico {
  position: absolute;
  left: 10px;
  top: 50%;
  transform: translateY(-50%);
  width: 15px;
  height: 15px;
  color: #6f8688;
}
.bp-search input {
  width: 100%;
  padding-left: 32px;
  margin-top: 0;
}
.bp-count {
  margin-left: auto;
  font-size: 13px;
  color: #0b6d60;
  background: #e9f6f3;
  padding: 5px 11px;
  border-radius: 999px;
}
.table-wrapper {
  overflow: auto;
  max-inline-size: 100%;
  max-block-size: min(460px, 56vh);
  border: 1px solid #d7e4e2;
  border-radius: 10px;
  container-type: inline-size;
}
.bp-tbl {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 13px;
}
.bp-tbl thead {
  position: sticky;
  inset-block-start: 0;
  z-index: 2;
}
.bp-tbl th {
  background: #f1f6f5;
  color: #214346;
  font-weight: 600;
  padding: 9px 10px;
  border-bottom: 1px solid #d7e4e2;
  white-space: nowrap;
  text-align: left;
}
.bp-tbl td {
  padding: 8px 10px;
  border-bottom: 1px solid #edf2f1;
  cursor: pointer;
}
.bp-tbl tr.selected td {
  background: #ecf7f5;
}
.bp-tbl tr:hover td {
  background: #f5fbfa;
}
.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.accent {
  color: #087262;
  font-weight: 600;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
}
.empty {
  text-align: center;
  padding: 28px;
  color: #7c9294;
}
.bp-foot {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-top: 12px;
}
.pager,
.actions {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #4f676a;
}
</style>
