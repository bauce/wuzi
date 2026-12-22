<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Search, Refresh } from "@element-plus/icons-vue";
import StockCanvas from "./StockCanvas.vue";
import StockBranch from "./StockBranch.vue";

type Row = Record<string, any>;

type HealthFilter = "all" | "normal" | "risk" | "near" | "expired";
const props = defineProps<{
  data: Row;
  available: Row[];
  maps: Record<string, Map<number, Row>>;
  can: (a: string, w?: number, s?: number) => boolean;
  any: (a: string) => boolean;
  columns: Record<string, string>;
  focus?: { warehouseId?: number; health?: HealthFilter; ts: number } | null;
}>();

const emit = defineEmits(["reload", "detail", "focused"]);

const mode = ref<"warehouse" | "category">("warehouse");
const query = ref("");
const health = ref<HealthFilter>("all");
const selectedKey = ref("root");
const collapsed = ref(new Set<string>());
const page = ref(1);

const hasCategories = computed(() => (props.data.categories?.length ?? 0) > 0);
const showAmount = computed(() => props.any("amount"));

function todayStr() {
  return new Date(Date.now() + 28800000).toISOString().slice(0, 10);
}

function daysBetween(expiry: string, today: string) {
  const ms = Date.parse(expiry + "T00:00:00Z") - Date.parse(today + "T00:00:00Z");
  return Math.round(ms / 86400000);
}

function toCents(val: unknown): bigint {
  const s = String(val ?? "").trim();
  if (!s) return 0n;
  const neg = s.startsWith("-");
  const clean = neg ? s.slice(1) : s;
  const [a = "0", b = ""] = clean.split(".");
  const cents = BigInt(a + b.padEnd(2, "0").slice(0, 2));
  return neg ? -cents : cents;
}

function fmtMoney(cents: bigint): string {
  const neg = cents < 0n;
  const abs = neg ? -cents : cents;
  return (
    (neg ? "-¥ " : "¥ ") +
    (abs / 100n).toLocaleString("zh-CN") +
    "." +
    String(abs % 100n).padStart(2, "0")
  );
}

const enriched = computed<Row[]>(() => {
  const today = todayStr();
  return (props.data.balances as Row[]).map((r) => {
    const item = props.maps.items?.get(r.item_id) ?? {};
    const cat = props.maps.categories?.get(item.category_id);
    const wh = props.maps.warehouses?.get(r.warehouse_id);
    let expiryStatus: "normal" | "near" | "expired" = "normal";
    let daysLeft: number | null = null;
    if (r.expiry) {
      daysLeft = daysBetween(r.expiry, today);
      if (daysLeft < 0) expiryStatus = "expired";
      else if (daysLeft <= 30) expiryStatus = "near";
    }
    return {
      ...r,
      code: item.code,
      name: item.name,
      brand: item.brand,
      model: item.model,
      spec: item.spec,
      unit: item.unit,
      category_id: item.category_id,
      category: cat?.path || "",
      warehouse: wh?.name || "",
      expiryStatus,
      daysLeft,
      hasAmount: r.amount !== undefined,
      cents: toCents(r.amount),
    };
  });
});

function rowMatchesQuery(r: Row, q: string) {
  if (!q) return true;
  return [r.code, r.name, r.brand, r.model, r.spec, r.category, r.warehouse, r.location, r.batch]
    .join(" ")
    .toLowerCase()
    .includes(q);
}

function summarize(rows: Row[], rootRef: { count: number; cents: bigint; hasAmount: boolean }) {
  const skus = new Set<number>();
  let cents = 0n;
  let hasAmount = false;
  let expired = 0;
  let near = 0;
  for (const r of rows) {
    skus.add(r.item_id);
    if (r.hasAmount) {
      hasAmount = true;
      cents += r.cents;
    }
    if (r.expiryStatus === "expired") expired++;
    else if (r.expiryStatus === "near") near++;
  }
  let sharePct = 0;
  if (rootRef.hasAmount && rootRef.cents > 0n) {
    sharePct = Number((cents * 1000n) / rootRef.cents) / 10;
  } else if (rootRef.count > 0) {
    sharePct = Math.round((rows.length * 1000) / rootRef.count) / 10;
  }
  return {
    count: rows.length,
    skuCount: skus.size,
    cents,
    hasAmount,
    amountText: fmtMoney(cents),
    expired,
    near,
    sharePct,
  };
}

const treeData = computed(() => {
  const q = query.value.trim().toLowerCase();
  const allRows = enriched.value;
  const globalRootRef = {
    count: allRows.length,
    cents: allRows.reduce((s, r) => s + r.cents, 0n),
    hasAmount: showAmount.value && allRows.some((r) => r.hasAmount),
  };

  const nodeMap = new Map<string, { node: Row; rows: Row[]; path: string }>();

  if (mode.value === "warehouse" || !hasCategories.value) {
    const visibleWh = (props.data.warehouses as Row[]).filter((w) =>
      props.available.some((s) => s.warehouse_id === w.id),
    );
    const whNodes: Row[] = [];
    const rootMatchedRows: Row[] = [];

    for (const w of visibleWh) {
      const whMatch = q && w.name.toLowerCase().includes(q);
      const shelves = props.available.filter((s) => s.warehouse_id === w.id);
      const shelfNodes: Row[] = [];
      const whRows: Row[] = [];

      for (const s of shelves) {
        const shelfRowsAll = allRows.filter((r) => r.shelf_id === s.id);
        if (!s.active && !shelfRowsAll.length) continue;
        const shelfMatch = whMatch || (q && s.name.toLowerCase().includes(q));
        const filteredRows = shelfMatch
          ? shelfRowsAll
          : shelfRowsAll.filter((r) => rowMatchesQuery(r, q));
        if (q && !shelfMatch && !filteredRows.length) continue;

        const stats = summarize(filteredRows, globalRootRef);
        const sKey = "sh-" + s.id;
        const sNode: Row = {
          id: sKey,
          name: s.name + (s.active ? "" : "（停用）"),
          children: [],
          ...stats,
        };
        shelfNodes.push(sNode);
        whRows.push(...filteredRows);
        nodeMap.set(sKey, { node: sNode, rows: filteredRows, path: `${w.name} / ${s.name}` });
      }

      if (q && !whMatch && !shelfNodes.length) continue;
      const whStats = summarize(whRows, globalRootRef);
      const wKey = "wh-" + w.id;
      const wNode: Row = {
        id: wKey,
        name: w.name,
        children: shelfNodes,
        ...whStats,
      };
      whNodes.push(wNode);
      rootMatchedRows.push(...whRows);
      nodeMap.set(wKey, { node: wNode, rows: whRows, path: w.name });
    }

    const rootStats = summarize(rootMatchedRows, globalRootRef);
    const rootNode: Row = {
      id: "root",
      name: "全部库存",
      children: whNodes,
      ...rootStats,
    };
    nodeMap.set("root", { node: rootNode, rows: rootMatchedRows, path: "全部库存" });
    return { root: rootNode, map: nodeMap };
  }

  // Category tree mode
  const cats = props.data.categories as Row[];
  const catRoot = cats.find((c) => c.parent_id === null) || cats[0];
  const childrenByCat = new Map<number, Row[]>();
  for (const c of cats) {
    if (c.parent_id != null) {
      if (!childrenByCat.has(c.parent_id)) childrenByCat.set(c.parent_id, []);
      childrenByCat.get(c.parent_id)!.push(c);
    }
  }
  const rowsByCat = new Map<number, Row[]>();
  for (const r of allRows) {
    if (!rowsByCat.has(r.category_id)) rowsByCat.set(r.category_id, []);
    rowsByCat.get(r.category_id)!.push(r);
  }

  function buildCat(cat: Row, ancestorMatched: boolean): { node: Row; rows: Row[] } | null {
    const selfMatched = ancestorMatched || (q ? cat.name.toLowerCase().includes(q) : false);
    const directRows = (rowsByCat.get(cat.id) || []).filter(
      (r) => !q || selfMatched || rowMatchesQuery(r, q),
    );
    const subResults = (childrenByCat.get(cat.id) || [])
      .map((child) => buildCat(child, selfMatched))
      .filter((x): x is { node: Row; rows: Row[] } => x !== null);

    const combinedRows = [...directRows, ...subResults.flatMap((s) => s.rows)];
    if (cat.id !== catRoot.id && !combinedRows.length && (!q || !selfMatched)) {
      return null;
    }

    const key = cat.id === catRoot.id ? "root" : "cat-" + cat.id;
    const stats = summarize(combinedRows, globalRootRef);
    const node: Row = {
      id: key,
      name: cat.name,
      children: subResults.map((s) => s.node),
      ...stats,
    };
    nodeMap.set(key, { node, rows: combinedRows, path: cat.path });
    return { node, rows: combinedRows };
  }

  const built = buildCat(catRoot, false)!;
  return { root: built.node, map: nodeMap };
});

const currentEntry = computed(
  () => treeData.value.map.get(selectedKey.value) ?? treeData.value.map.get("root")!,
);

const currentRows = computed(() => {
  const base = currentEntry.value.rows;
  if (health.value === "all") return base;
  if (health.value === "risk") {
    return base.filter(
      (r) => r.expiryStatus === "near" || r.expiryStatus === "expired",
    );
  }
  return base.filter((r) => r.expiryStatus === health.value);
});

const currentTotalMoney = computed(() => {
  const cents = currentRows.value.reduce((s, r) => s + r.cents, 0n);
  return fmtMoney(cents);
});

const distribution = computed(() => {
  const children = currentEntry.value.node.children as Row[];
  const totalCents = currentEntry.value.node.cents as bigint;
  const totalCount = currentEntry.value.node.count as number;
  const useAmount = showAmount.value && currentEntry.value.node.hasAmount && totalCents > 0n;
  return [...children]
    .sort((a, b) =>
      useAmount
        ? a.cents === b.cents
          ? b.count - a.count
          : b.cents > a.cents
            ? 1
            : -1
        : b.count - a.count,
    )
    .map((c) => {
      const pct = useAmount
        ? Number((c.cents * 1000n) / totalCents) / 10
        : totalCount > 0
          ? Math.round((c.count * 1000) / totalCount) / 10
          : 0;
      return { ...c, localPct: pct } as Row;
    });
});

const healthCounts = computed(() => {
  const base = currentEntry.value.rows;
  const near = base.filter((r) => r.expiryStatus === "near").length;
  const expired = base.filter((r) => r.expiryStatus === "expired").length;
  return {
    all: base.length,
    normal: base.filter((r) => r.expiryStatus === "normal").length,
    risk: near + expired,
    near,
    expired,
  };
});

function switchMode(next: "warehouse" | "category") {
  if (next === "category" && !hasCategories.value) return;
  mode.value = next;
  selectedKey.value = "root";
  collapsed.value.clear();
  page.value = 1;
}

function toggleNode(id: string) {
  if (collapsed.value.has(id)) collapsed.value.delete(id);
  else collapsed.value.add(id);
}

function selectNode(id: string) {
  selectedKey.value = id;
  page.value = 1;
}

function collapseToTop() {
  const next = new Set<string>();
  for (const child of treeData.value.root.children) {
    if (child.children?.length) next.add(child.id);
  }
  collapsed.value = next;
}

watch([query, health], () => {
  page.value = 1;
});
watch(
  () => props.focus,
  (f) => {
    if (!f) return;
    mode.value = "warehouse";
    query.value = "";
    collapsed.value.clear();
    selectedKey.value = f.warehouseId ? "wh-" + f.warehouseId : "root";
    health.value = f.health ?? "all";
    page.value = 1;
    emit("focused");
  },
  { immediate: true },
);

const tree = computed(() => ({
  selected: selectedKey.value,
  showAmount: showAmount.value,
  collapsed: collapsed.value,
  toggle: toggleNode,
  select: selectNode,
}));
</script>

<template>
  <section class="panel">
    <div class="tools">
      <div class="seg" role="group" aria-label="可视化维度">
        <button
          type="button"
          :class="{ active: mode === 'warehouse' }"
          :aria-pressed="mode === 'warehouse'"
          @click="switchMode('warehouse')"
        >
          按库房货架
        </button>
        <button
          v-if="hasCategories"
          type="button"
          :class="{ active: mode === 'category' }"
          :aria-pressed="mode === 'category'"
          @click="switchMode('category')"
        >
          按物资分类
        </button>
      </div>
      <label class="search">
        <Search />
        <input
          type="search"
          aria-label="搜索库存节点或物资"
          placeholder="搜索库房、货架、分类、物资或批号"
          v-model="query"
          @input="collapsed.clear()"
        />
      </label>
      <button type="button" @click="collapsed.clear()">全部展开</button>
      <button type="button" @click="collapseToTop">收起至一级</button>
      <button type="button" aria-label="刷新" @click="emit('reload')">
        <Refresh />
      </button>
    </div>

    <StockCanvas :key="mode">
      <StockBranch :node="treeData.root" :depth="0" :tree="tree" />
      <template #empty>
        <p v-if="!treeData.root.children.length && query.trim()">
          未找到匹配的库存分支或物资
        </p>
      </template>
    </StockCanvas>

    <div class="note">
      <span>进度条表示占总库存比重；点击任意节点联动下方分布与明细。</span>
      <div class="pills" role="group" aria-label="效期状态筛选">
        <button
          type="button"
          v-for="p in [
            { k: 'all', label: '全部', n: healthCounts.all },
            { k: 'normal', label: '效期正常', n: healthCounts.normal },
            { k: 'risk', label: '临期/已过期', n: healthCounts.risk },
            { k: 'near', label: '30天内临期', n: healthCounts.near },
            { k: 'expired', label: '已过期', n: healthCounts.expired },
          ]"
          :key="p.k"
          class="pill"
          :class="[p.k, { active: health === p.k }]"
          :aria-pressed="health === p.k"
          @click="health = p.k as any"
        >
          {{ p.label }} {{ p.n }}
        </button>
      </div>
    </div>
  </section>

  <section v-if="distribution.length" class="panel dist-panel">
    <div class="path">
      <b>{{ currentEntry.path }} · 下级分布占比</b>
      <span>{{ distribution.length }} 个分支</span>
    </div>
    <div class="dist-grid">
      <button
        type="button"
        v-for="c in distribution"
        :key="c.id"
        class="dist-card"
        @click="selectNode(c.id)"
      >
        <div class="dist-top">
          <strong>{{ c.name }}</strong>
          <span>{{ c.localPct.toFixed(1) }}%</span>
        </div>
        <div class="dist-track" aria-hidden="true">
          <span
            class="dist-fill"
            :style="{
              width:
                Math.max(c.localPct > 0 ? 3 : 0, Math.min(100, c.localPct)) +
                '%',
            }"
          />
        </div>
        <div class="dist-foot">
          <span>{{ c.count }} 条 · {{ c.skuCount }} 种</span>
          <span v-if="showAmount && c.hasAmount">{{ c.amountText }}</span>
        </div>
      </button>
    </div>
  </section>

  <section class="panel">
    <div class="path">
      <b>{{ currentEntry.path }}</b>
      <span>
        {{ currentRows.length }} 条明细
        <template v-if="showAmount && currentRows.some((r) => r.hasAmount)">
          · 合计 {{ currentTotalMoney }}
        </template>
      </span>
    </div>
    <div class="scroll card-table" v-if="currentRows.length" tabindex="0" role="region" aria-label="节点库存明细">
      <table>
          <thead>
          <tr>
            <th scope="col" v-for="(title, k) in columns" :key="k">
              {{ title }}
            </th>
            <th scope="col">效期状态</th>
            <th scope="col">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in currentRows.slice((page - 1) * 15, page * 15)" :key="r.id">
            <template v-for="(title, k, idx) in columns" :key="k">
              <th v-if="idx === 0" scope="row">
                {{ r[k] || "—" }}
              </th>
              <td v-else :data-label="title">
                {{ r[k] || "—" }}
              </td>
            </template>
            <td data-label="效期状态">
              <span v-if="r.expiryStatus === 'expired'" class="tag-exp">
                已过期 {{ Math.abs(r.daysLeft) }} 天
              </span>
              <span v-else-if="r.expiryStatus === 'near'" class="tag-near">
                临期 {{ r.daysLeft }} 天
              </span>
              <span v-else-if="r.expiry" class="on">正常</span>
              <span v-else>—</span>
            </td>
            <td class="actions" data-label="操作">
              <button type="button" @click="emit('detail', r)">详情</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else class="empty-msg">当前节点下暂无符合条件的库存明细</p>
    <footer v-if="currentRows.length">
      共 {{ currentRows.length }} 条
      <button type="button" :disabled="page === 1" @click="page--">上一页</button>
      {{ page }}
      <button type="button" :disabled="page * 15 >= currentRows.length" @click="page++">
        下一页
      </button>
    </footer>
  </section>
</template>

<style scoped>
.seg {
  display: inline-flex;
  background: #edf4f2;
  padding: 3px;
  border-radius: 8px;
  gap: 2px;
}
.seg button {
  padding: 6px 12px;
  border-radius: 6px;
  font-size: 13px;
  color: #466865;
  margin-left: 0 !important;
}
.seg button.active {
  background: white;
  color: #067566;
  font-weight: 600;
  box-shadow: 0 1px 2px #0b3a3418;
}
.tools label.search {
  margin-right: auto;
}
.tools > button {
  margin-left: 0;
}
.note {
  padding: 12px 20px;
  color: #637e7a;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.pill {
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 99px;
  background: #f1f6f5;
  color: #4a6664;
  border: 1px solid #dce8e5;
}
.pill.active {
  background: #067566;
  color: white;
  border-color: #067566;
}
.pill.risk:not(.active) {
  background: #fff3e8;
  color: #b45309;
  border-color: #f4cfa4;
}
.pill.near:not(.active) {
  background: #fef7ea;
  color: #9b5208;
  border-color: #f3d7ad;
}
.pill.expired:not(.active) {
  background: #fef0ef;
  color: #a72f25;
  border-color: #f2c5c1;
}
.path {
  padding: 14px 20px;
  color: #637e7a;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.path b {
  font-size: 16px;
  color: #153f39;
  overflow-wrap: anywhere;
}
.dist-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 12px;
  padding: 0 20px 20px;
}
.dist-card {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 8px;
  padding: 12px 14px;
  border: 1px solid #deebe8;
  border-radius: 10px;
  background: #fbfdfc;
  text-align: left;
}
.dist-card:hover {
  border-color: #138271;
  background: #f2f9f7;
}
.dist-top,
.dist-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.dist-top strong {
  display: inline;
  margin: 0;
  font-size: 14px;
  color: #183a39;
  overflow-wrap: anywhere;
}
.dist-top span {
  font-size: 13px;
  font-weight: 600;
  color: #067566;
  flex: none;
}
.dist-track {
  height: 6px;
  border-radius: 99px;
  background: #e4efec;
  overflow: hidden;
}
.dist-fill {
  display: block;
  height: 100%;
  border-radius: 99px;
  background: linear-gradient(90deg, #169884, #0a6e5f);
}
.dist-foot {
  font-size: 12px;
  color: #5b7874;
  font-variant-numeric: tabular-nums;
}
.tag-exp,
.tag-near {
  display: inline-block;
  border-radius: 5px;
  padding: 3px 8px;
  font-size: 12px;
  font-weight: 500;
}
.tag-exp {
  background: #fdeceb;
  color: #a72f25;
}
.tag-near {
  background: #fef4e4;
  color: #9b5208;
}
.empty-msg {
  text-align: center;
  padding: 28px 16px;
  margin: 0;
}
@media (max-width: 700px) {
  .tools .search {
    flex-basis: 100%;
    max-width: none;
  }
}
</style>
