<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount } from "vue";
import { ElDialog, ElMessage, ElPopover, ElSelect, ElOption } from "element-plus";
import {
  Bell,
  Close,
  Menu as IconMenu,
  Key,
  Message,
  OfficeBuilding as Building,
  Document,
  DocumentChecked,
  Download,
  Expand,
  Fold,
  Monitor,
  Box,
  Collection,
  OfficeBuilding,
  Reading,
  Tickets,
  Setting,
  ShoppingCart,
  DataAnalysis,
  Finished,
  ArrowDown,
  ArrowRight,
  SwitchButton,
  Plus,
  Search,
  Right,
  Refresh,
} from "@element-plus/icons-vue";

import Flows from "./Flows.vue";
import CatalogItems from "./CatalogItems.vue";
import Warehouses from "./Warehouses.vue";
import Management from "./Management.vue";
import StockVisual from "./StockVisual.vue";
import OrgPeople from "./OrgPeople.vue";
import BigScreen from "./BigScreen.vue";
import Deliveries from "./Deliveries.vue";
import Purchases from "./Purchases.vue";
import MailConfig from "./MailConfig.vue";
import Stocktake from "./Stocktake.vue";
import Analytics from "./Analytics.vue";
import { downloadFile } from "./fileHelpers";
import {
  offline,
  updateAvailable,
  canInstall,
  applyUpdate,
  dismissUpdate,
  promptInstall,
} from "./pwa";
type Row = Record<string, any>;
const nav = [
  { key: "balances", title: "库存总览", icon: Box, action: "录入期初" },
  { key: "catalog", title: "物资与分类", icon: Collection, action: "" },
  {
    key: "warehouses",
    title: "库房管理",
    icon: OfficeBuilding,
    action: "新增库房",
  },

  { key: "org", title: "部门与人员", icon: Building, action: "" },
  { key: "roles", title: "角色权限", icon: Key, action: "" },
  { key: "mail", title: "邮箱配置", icon: Message, action: "" },
  { key: "audit", title: "授权日志", icon: Document, action: "" },
  { key: "flows", title: "出入库管理", icon: Tickets, action: "" },
  { key: "purchases", title: "物资申购", icon: ShoppingCart, action: "" },
  { key: "deliveries", title: "送货交接", icon: DocumentChecked, action: "" },
  { key: "stocktake", title: "盘库与汇总", icon: Finished, action: "" },
  { key: "analytics", title: "数据分析", icon: DataAnalysis, action: "" },
];
const data = ref<Row>(),
  ready = ref(false),
  page = ref(nav[0]!),
  busy = ref(false),
  dialog = ref(false);
const login = ref({ username: "", password: "" }),
  form = ref<Row>({}),
  q = ref(""),
  wh = ref<number>(),
  num = ref(1);
const sh = ref<number>();
const balanceView = ref<"visual" | "table">("visual");
const bigScreen = ref(false);
const stockDetail = ref<Row>();
const notifications = ref<Row>({ count: 0, items: [] });
const notifOpen = ref(false);
const focusDeliveryId = ref<number | null>(null);
const focusPurchaseId = ref<number | null>(null);
const focusStock = ref<{
  warehouseId?: number;
  health?: "all" | "normal" | "risk" | "near" | "expired";
  ts: number;
} | null>(null);
const focusFlow = ref<{ search?: string; ts: number } | null>(null);
const viewportW = ref(typeof window !== "undefined" ? window.innerWidth : 1200);
const drawerEl = ref<HTMLDialogElement>();
const drawerScrollerEl = ref<HTMLElement>();
const drawerSheetEl = ref<HTMLElement>();
const drawerOpen = ref(false);
const asideCollapsed = ref(
  typeof localStorage !== "undefined" &&
    localStorage.getItem("jq-aside-collapsed") === "1",
);
function toggleAside() {
  asideCollapsed.value = !asideCollapsed.value;
  try {
    localStorage.setItem("jq-aside-collapsed", asideCollapsed.value ? "1" : "0");
  } catch {}
}
let notifTimer: number | undefined;
let cleanupDrawer: (() => void) | undefined;

function onResize() {
  viewportW.value = window.innerWidth;
}
function onDrawerOpened() {
  drawerOpen.value = true;
}
function onDrawerClosed() {
  if (drawerEl.value?.open) drawerEl.value.close();
  drawerOpen.value = false;
}
async function openDrawer() {
  const d = drawerEl.value;
  const sc = drawerScrollerEl.value;
  if (!d || !sc || d.open) return;
  d.showModal();
  if (!CSS.supports("scroll-initial-target", "nearest")) {
    sc.scrollTo({ left: sc.offsetWidth, behavior: "instant" as ScrollBehavior });
    await new Promise<void>((r) =>
      requestAnimationFrame(() => requestAnimationFrame(() => r())),
    );
  }
  sc.scrollTo({ left: 0, behavior: "auto" });
}
function closeDrawer() {
  const d = drawerEl.value;
  const sc = drawerScrollerEl.value;
  if (!d || !sc || !d.open) return;
  sc.scrollTo({ left: sc.offsetWidth, behavior: "auto" });
}
function pickNavFromDrawer(i: number) {
  go(i);
  closeDrawer();
}

watch(
  [drawerEl, drawerScrollerEl, drawerSheetEl],
  ([d, sc, s]) => {
    cleanupDrawer?.();
    cleanupDrawer = undefined;
    if (!d || !sc || !s) return;
    const threshold = 1 / Math.max(window.innerWidth, 320);
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries.at(-1);
        if (!entry) return;
        if (entry.intersectionRatio < threshold) onDrawerClosed();
        if (entry.intersectionRatio === 1) onDrawerOpened();
      },
      { root: d, threshold: [threshold, 1] },
    );
    observer.observe(s);

    const onBackdropClick = (e: MouseEvent) => {
      if (d.open && !s.contains(e.target as Node)) closeDrawer();
    };
    const onCancel = (e: Event) => {
      if (e.cancelable) {
        e.preventDefault();
        closeDrawer();
      }
    };
    d.addEventListener("click", onBackdropClick);
    d.addEventListener("cancel", onCancel);

    let onScroll: (() => void) | undefined;
    if (!CSS.supports("animation-timeline: scroll()")) {
      onScroll = () => {
        const w = s.offsetWidth || 1;
        const ratio = Math.max(0, Math.min(1, 1 - sc.scrollLeft / w));
        d.style.setProperty("--drawer-backdrop", String(ratio));
      };
      sc.addEventListener("scroll", onScroll, { passive: true });
    }

    cleanupDrawer = () => {
      observer.disconnect();
      d.removeEventListener("click", onBackdropClick);
      d.removeEventListener("cancel", onCancel);
      if (onScroll) sc.removeEventListener("scroll", onScroll);
    };
  },
  { flush: "post" },
);
const can = (a: string, w?: number, s?: number) =>
  !!data.value?.user.grants.some(
    (g: Row) =>
      g.actions.includes(a) &&
      (g.warehouse_id == null || g.warehouse_id === w) &&
      (g.shelf_id == null || g.shelf_id === s),
  );
const any = (a: string) =>
  !!data.value?.user.grants.some((g: Row) => g.actions.includes(a));
const systemOpen = ref(false);
const system = (k: string) =>
  !["balances", "flows", "purchases", "deliveries", "stocktake", "analytics"].includes(k);
const visible = (k: string) =>
  k === "flows"
    ? ["entries", "receive", "issue", "apply", "approve", "issue_supervise", "openings", "transfer_out"].some(any)
    : k === "purchases"
      ? ["purchase", "purchase_approve", "purchase_vice", "purchase_final", "items"].some(any) ||
        any("receive") ||
        can("deliver")
      : k === "deliveries"
        ? can("deliver") || any("receive")
        : k === "stocktake"
          ? [
              "balances",
              "entries",
              "count",
              "count_supervise",
              "adjust",
              "export",
              "scrap_apply",
              "scrap_property",
              "scrap_verify",
              "scrap_vice",
              "scrap_director",
              "scrap_dispose",
            ].some(any)
          : k === "analytics"
            ? ["balances", "entries", "export"].some(any)
            : k === "org"
              ? any("people") || any("departments")
              : k === "mail"
                ? can("mail_config")
                : k === "catalog"
                  ? any("catalog")
                  : k === "warehouses"
                    ? any("warehouse") || can("warehouse_add")
                    : any(k);
const managed = computed(() => ["roles", "audit"].includes(key.value));
const admin = computed(() => data.value?.user.role === "admin");
const writable = computed(() =>
  records("shelves").filter(
    (r) => r.active && can("openings", r.warehouse_id, r.id),
  ),
);
const available = computed(() =>
  records("shelves").filter((r) => can(key.value, r.warehouse_id, r.id)),
);

const key = computed(() => page.value.key);
const records = (k: string): Row[] => data.value?.[k] || [];
const maps = computed(() =>
  Object.fromEntries(
    ["categories", "items", "warehouses"].map((k) => [
      k,
      new Map(records(k).map((r) => [r.id, r])),
    ]),
  ),
);
const stock = computed(() => ["balances", "flows"].includes(key.value));
const rows = computed(() => {
  const result = records(key.value).map((r) => {
    const item = maps.value.items?.get(r.item_id) ?? r;
    return {
      ...r,
      code: item.code,
      name: item.name,
      spec: item.spec,brand:item.brand,model:item.model,
      unit: item.unit,
      category: maps.value.categories?.get(item.category_id)?.path,

      warehouse: maps.value.warehouses?.get(r.warehouse_id)?.name,
    } as Row;
  });
  return result.filter(
    (r) =>
      (!stock.value ||
        ((!wh.value || wh.value === r.warehouse_id) &&
          (!sh.value || sh.value === r.shelf_id))) &&
      [r.code, r.name,r.brand,r.model, r.spec, r.path, r.category, r.warehouse, r.batch]
        .join(" ")
        .toLowerCase()
        .includes(q.value.trim().toLowerCase()),
  );
});
const columns = computed(() => ({
  code: "物资编码",
  name: "物资名称",
  brand: "品牌",
  model: "型号",
  spec: "规格",
  warehouse: "库房",
  location: "货架",
  batch: "批号",
  expiry: "到期日",
  qty: "数量",
  unit: "单位",
  ...(any("amount") ? { amount: "金额（元）" } : {}),
}));
const total = computed(() =>
  records("balances").reduce(
    (sum, r) => sum + BigInt(r.amount?.replace(".", "") || "0"),
    0n,
  ),
);
const money = computed(
  () =>
    "¥ " +
    (total.value / 100n).toLocaleString("zh-CN") +
    "." +
    String(total.value % 100n).padStart(2, "0"),
);
function go(i: number) {
  page.value = nav[i]!;
  if (system(page.value.key)) systemOpen.value = true;
  sh.value = undefined;
  q.value = "";
  wh.value = undefined;
  num.value = 1;
}
function open() {
  if (
    key.value === "balances" &&
    (!records("items").length || !records("warehouses").length)
  ) {
    ElMessage.info("请先建立物资档案和库房");
    return;
  }
  form.value = stock.value
    ? { request_id: crypto.randomUUID(), location: undefined, batch: "" }
    : {};
  dialog.value = true;
}
function genOpeningBatch(itemId?: number) {
  const iso = new Date(Date.now() + 28800000).toISOString();
  const day = iso.slice(0, 10).replace(/-/g, "");
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const arr = new Uint8Array(4);
  crypto.getRandomValues(arr);
  const rand = Array.from(arr, (v) => chars[v % chars.length]).join("");
  const code = maps.value.items?.get(itemId)?.code || "";
  const tag = String(code).replace(/[^A-Za-z0-9]/g, "").slice(-4).toUpperCase();
  return tag ? `LOT-${day}-${tag}-${rand.slice(0, 3)}` : `LOT-${day}-${rand}`;
}
function openStockDetail(r: Row) {
  const item = maps.value.items?.get(r.item_id) ?? r;
  const whName = maps.value.warehouses?.get(r.warehouse_id)?.name || r.warehouse || "";
  const catPath = maps.value.categories?.get(item.category_id)?.path || r.category || "";
  const qtyNum = Number(r.qty);
  const amtNum = r.amount !== undefined ? Number(r.amount) : undefined;
  const avgCost =
    amtNum !== undefined && qtyNum > 0
      ? (amtNum / qtyNum).toFixed(4).replace(/\.?0+$/, "")
      : undefined;
  const logs = records("entries")
    .filter(
      (e) =>
        e.item_id === r.item_id &&
        e.warehouse_id === r.warehouse_id &&
        e.location === r.location &&
        (e.batch || "") === (r.batch || ""),
    )
    .slice(0, 30);
  stockDetail.value = {
    ...r,
    code: item.code,
    name: item.name,
    brand: item.brand,
    model: item.model,
    spec: item.spec,
    unit: item.unit,
    warehouse: whName,
    category: catPath,
    avgCost,
    logs,
  };
}
async function fetchNotifications() {
  if (!data.value) return;
  try {
    notifications.value = await api("notifications");
  } catch {
    // Ignore transient notification refresh failures
  }
}
function openTodo(item: Row) {
  notifOpen.value = false;
  const idx = nav.findIndex((n) => n.key === item.target);
  if (idx >= 0) go(idx);
  if (item.target === "deliveries" && item.ref_id) {
    focusDeliveryId.value = item.ref_id;
  } else if (item.target === "purchases" && item.ref_id) {
    focusPurchaseId.value = item.ref_id;
  }
}
function jumpToDelivery(id: number) {
  const idx = nav.findIndex((n) => n.key === "deliveries");
  if (idx >= 0) go(idx);
  focusDeliveryId.value = id;
}
function handleBigScreenNavigate(payload: {
  target: "flows" | "balances";
  search?: string;
  warehouseId?: number;
  health?: "all" | "normal" | "risk" | "near" | "expired";
}) {
  bigScreen.value = false;
  const idx = nav.findIndex((n) => n.key === payload.target);
  if (idx >= 0 && visible(payload.target)) go(idx);
  if (payload.target === "flows") {
    focusFlow.value = { search: payload.search, ts: Date.now() };
  } else if (payload.target === "balances") {
    balanceView.value = "visual";
    focusStock.value = {
      warehouseId: payload.warehouseId,
      health: payload.health,
      ts: Date.now(),
    };
  }
}
async function silentReload() {
  try {
    data.value = await api("workspace");
    await fetchNotifications();
  } catch {
    // Ignore transient polling errors
  }
}
function onOpeningItemChange(itemId: number) {
  const item = maps.value.items?.get(itemId);
  if (item?.expiry_required && !form.value.batch) {
    form.value.batch = genOpeningBatch(itemId);
  }
}
async function fillNextItemCode() {
  try {
    const res = await api(
      `items/next-code?category_id=${form.value.category_id || ""}`,
    );
    form.value.code = res?.code || "";
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}
async function api(path: string, body?: Row) {
  const res = await fetch(
    "/api/" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  if (res.status === 401) {
    data.value = undefined;
    dialog.value = false;
    if (!body) return;
  }
  const json = await res.json().catch(() => {
    if (res.ok) throw Error("服务器响应格式异常，请刷新后重试");
    return null;
  });
  if (!res.ok) {
    if (typeof json?.detail === "string") throw Error(json.detail);
    if (res.status >= 500)
      throw Error(`服务暂时不可用（${res.status}），请检查后端服务和数据库连接`);
    if (res.status === 401) throw Error("请重新登录");
    throw Error("请检查必填项、数字精度和日期");
  }
  return json;
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  try {
    await fn();
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
    ready.value = true;
  }
}
async function load() {
  data.value = await api("workspace");
  await fetchNotifications();
  if (!notifTimer && data.value) {
    notifTimer = window.setInterval(fetchNotifications, 30000);
  }
  const params = new URLSearchParams(window.location.search);
  const shortcutTab = params.get("tab");
  if (shortcutTab) {
    const idx = nav.findIndex((n) => n.key === shortcutTab);
    if (idx >= 0 && visible(shortcutTab)) {
      go(idx);
    }
    params.delete("tab");
    const qs = params.toString();
    window.history.replaceState(
      {},
      "",
      window.location.pathname + (qs ? `?${qs}` : "") + window.location.hash,
    );
  }
  if (!visible(key.value))
    go(
      Math.max(
        0,
        nav.findIndex((n) => visible(n.key)),
      ),
    );
  num.value = 1;
  wh.value = undefined;
  sh.value = undefined;
}
async function enter() {
  await api("login", login.value);
  login.value.password = "";
  await load();
}
async function leave() {
  window.clearInterval(notifTimer);
  notifTimer = undefined;
  await api("logout", {});
  data.value = undefined;
  notifications.value = { count: 0, items: [] };
  notifOpen.value = false;
  go(0);
  systemOpen.value = false;
}
async function save() {
  const f = { ...form.value };
  if (stock.value && !f.location) throw Error("请选择库房和货架");
  if (!f.expiry) delete f.expiry;
  await api(stock.value ? "openings" : key.value, f);
  dialog.value = false;
  num.value = 1;
  q.value = "";
  wh.value = undefined;
  ElMessage.success("已保存");
  await load();
}
onMounted(() => {
  window.addEventListener("resize", onResize, { passive: true });
  run(load);
});
onBeforeUnmount(() => {
  window.clearInterval(notifTimer);
  window.removeEventListener("resize", onResize);
  cleanupDrawer?.();
});
</script>
<template>
  <div v-if="ready && !data" class="auth">
    <section class="hero">
      <div class="brand"><Box /> JQ 物资管理</div>
      <svg viewBox="0 0 480 350" aria-hidden="true">
        <defs>
          <g id="box" stroke="#153d40" stroke-width="2" stroke-linejoin="round">
            <path fill="#a7e5c0" d="M0 0l83-42 83 42-83 42z" />
            <path fill="#6bb99e" d="M0 0v86l83 42V42z" />
            <path fill="#45917f" d="M83 42v86l83-42V0z" />
            <path
              fill="#edf6ce"
              d="M34-17l83 42v27l16-8V17L50-25z"
              stroke="none"
            />
            <path fill="#ebf4da" d="M12 42l37 19v22L12 64z" stroke="none" />
            <path d="M18 50v10m4-8v10m5-7v10m3-8v10m7-7v10m5-7v10" />
          </g>
        </defs>
        <g stroke="#82c7aa" opacity=".24">
          <path
            v-for="i in 11"
            :key="i"
            :d="
              'M0 ' +
              (i * 42 - 250) +
              'l480 240 M0 ' +
              (i * 42 - 10) +
              'l480 -240'
            "
          />
        </g>
        <use href="#box" x="68" y="162" />
        <use href="#box" x="240" y="162" />
        <use href="#box" x="154" y="206" />
        <use href="#box" x="154" y="70" />
      </svg>
      <small>JQ &nbsp; / &nbsp; INVENTORY MANAGEMENT</small>
    </section>
    <form class="login" @submit.prevent="run(enter)">
      <h1>登录系统</h1>
      <p>使用单位分配的账号访问物资管理系统</p>
      <label
        >账号<input
          autocomplete="username"
          v-model="login.username"
          required
          placeholder="请输入账号"
      /></label>
      <label
        >密码<input
          v-model="login.password"
          type="password"
          autocomplete="current-password"
          required
          placeholder="请输入密码"
      /></label>
      <button class="primary" :disabled="busy">登录 <Right /></button>
    </form>
  </div>
  <div v-else-if="data" class="shell">
    <aside class="desktop-aside" :class="{ collapsed: asideCollapsed }">
      <div class="brand" title="JQ 物资管理">
        <Box />
        <span class="brand-text">JQ 物资管理</span>
      </div>
      <nav aria-label="主导航">
        <template v-for="(n, i) in nav" :key="n.key">
          <button
            v-if="!system(n.key) && visible(n.key)"
            :class="{ active: key === n.key }"
            :title="asideCollapsed ? n.title : undefined"
            :aria-label="n.title"
            @click="go(i)"
          >
            <component :is="n.icon" />
            <span class="nav-label">{{ n.title }}</span>
          </button>
        </template>
        <template v-if="nav.some((n) => system(n.key) && visible(n.key))">
          <div
            v-if="asideCollapsed"
            class="nav-sep"
            role="separator"
            aria-label="系统管理"
          ></div>
          <button
            v-else
            :aria-expanded="systemOpen"
            @click="systemOpen = !systemOpen"
          >
            <Setting />
            <span class="nav-label">系统管理</span>
            <component
              class="nav-arrow"
              style="margin-left: auto; width: 14px"
              :is="systemOpen ? ArrowDown : ArrowRight"
            />
          </button>
          <div v-if="asideCollapsed || systemOpen" class="subnav">
            <template v-for="(n, i) in nav" :key="n.key">
              <button
                v-if="system(n.key) && visible(n.key)"
                :class="{ active: key === n.key }"
                :title="asideCollapsed ? n.title : undefined"
                :aria-label="n.title"
                @click="go(i)"
              >
                <component :is="n.icon" />
                <span class="nav-label">{{ n.title }}</span>
              </button>
            </template>
          </div>
        </template>
      </nav>
    </aside>
    <main>
      <header>
        <div class="head-left">
          <button
            type="button"
            class="menu-trigger"
            aria-label="打开导航菜单"
            aria-controls="mobile-nav-drawer"
            :aria-expanded="drawerOpen"
            @click="openDrawer"
          >
            <IconMenu />
          </button>
          <button
            type="button"
            class="aside-toggle"
            :title="asideCollapsed ? '展开左侧菜单' : '收起左侧菜单'"
            :aria-label="asideCollapsed ? '展开左侧菜单' : '收起左侧菜单'"
            :aria-expanded="!asideCollapsed"
            @click="toggleAside"
          >
            <Expand v-if="asideCollapsed" />
            <Fold v-else />
          </button>
          <span class="mobile-title">{{ page.title }}</span>
          <span class="crumb"
            >{{ system(key) ? "系统管理" : "物资管理" }}　/　{{
              page.title
            }}</span
          >
        </div>
        <div class="head-right">
          <button
            v-if="canInstall"
            type="button"
            class="install-btn"
            title="安装到桌面或主屏幕"
            aria-label="安装应用"
            @click="promptInstall"
          >
            <Download />
            <span>安装应用</span>
          </button>
          <a
            class="manual-link"
            href="/api/manual"
            target="_blank"
            rel="noopener"
            title="查看用户使用手册（PDF）"
            aria-label="查看用户使用手册（PDF）"
          >
            <Reading />
            <span>使用手册</span>
          </a>
          <ElPopover
            v-model:visible="notifOpen"
            placement="bottom-end"
            :width="Math.min(370, Math.max(280, viewportW - 24))"
            trigger="click"
          >
            <template #reference>
              <button
                type="button"
                class="notif-btn"
                title="待办与消息通知"
                aria-label="待办与消息通知"
                @click="fetchNotifications"
              >
                <Bell />
                <span v-if="notifications.count" class="badge">
                  {{ notifications.count > 99 ? "99+" : notifications.count }}
                </span>
              </button>
            </template>
            <div class="notif-pop">
              <div class="notif-head">
                <b>待办与消息通知 ({{ notifications.count }})</b>
                <button type="button" class="notif-ref" @click="fetchNotifications">
                  <Refresh />刷新
                </button>
              </div>
              <div v-if="notifications.items.length" class="notif-list">
                <button
                  type="button"
                  v-for="item in notifications.items"
                  :key="item.id"
                  class="notif-item"
                  @click="openTodo(item)"
                >
                  <div class="notif-top">
                    <span class="notif-type" :class="item.level">{{ item.type }}</span>
                    <small>{{ item.time.replace("T", " ") }}</small>
                  </div>
                  <b>{{ item.title }}</b>
                  <p>{{ item.detail }}</p>
                </button>
              </div>
              <p v-else class="notif-empty">当前暂无待办或异常预警</p>
            </div>
          </ElPopover>
          <span class="user-chip"
            >{{ data.user.name || data.user.username }} ·
            {{ admin ? "管理员" : "成员" }}</span
          >
          <button
            type="button"
            class="logout-icon"
            title="退出登录"
            aria-label="退出登录"
            @click="run(leave)"
          >
            <SwitchButton />
          </button>
        </div>
      </header>
      <section class="content">
        <div v-if="!visible(key)" class="empty">
          暂无可用菜单，请联系管理员分配角色。
        </div>
        <Flows
          v-else-if="key === 'flows'"
          :data="data"
          :can="can"
          :api="api"
          :focus="focusFlow"
          @focused="focusFlow = null"
          @reload="run(load)"
          @opening="open"
        />
        <Purchases
          v-else-if="key === 'purchases'"
          :data="data"
          :can="can"
          :any="any"
          :api="api"
          :focus-id="focusPurchaseId"
          @focused="focusPurchaseId = null"
          @open-delivery="jumpToDelivery"
          @reload="run(load)"
        />
        <Deliveries
          v-else-if="key === 'deliveries'"
          :data="data"
          :can="can"
          :any="any"
          :api="api"
          :focus-id="focusDeliveryId"
          @focused="focusDeliveryId = null"
          @reload="run(load)"
        />
        <Stocktake
          v-else-if="key === 'stocktake'"
          :data="data"
          :can="can"
          :any="any"
          :api="api"
          @reload="run(load)"
        />
        <Analytics
          v-else-if="key === 'analytics'"
          :data="data"
          :api="api"
        />
        <MailConfig
          v-else-if="key === 'mail'"
          :api="api"
        />
        <Warehouses
          v-else-if="key === 'warehouses'"
          :data="data"
          :can="can"
          :api="api"
          @reload="run(load)"
        />
        <CatalogItems
          v-else-if="key === 'catalog'"
          :data="data"
          :can="can"
          :api="api"
          @reload="run(load)"
        />
        <OrgPeople
          v-else-if="key === 'org'"
          :data="data"
          :api="api"
          :can="can"
          @reload="run(load)"
        />
        <Management
          v-else-if="managed"
          :key="key"
          :kind="key"
          :data="data"
          :api="api"
          :can="can"
          @reload="run(load)"
        />
        <template v-else>
          <div class="bar">
            <h1>{{ page.title }}</h1>
            <div class="bar-right">
              <div
                v-if="key === 'balances'"
                class="view-switch"
                role="group"
                aria-label="库存展示模式"
              >
                <button
                  type="button"
                  :class="{ active: balanceView === 'visual' }"
                  :aria-pressed="balanceView === 'visual'"
                  @click="balanceView = 'visual'"
                >
                  可视化视图
                </button>
                <button
                  type="button"
                  :class="{ active: balanceView === 'table' }"
                  :aria-pressed="balanceView === 'table'"
                  @click="balanceView = 'table'"
                >
                  列表视图
                </button>
              </div>
              <button
                v-if="key === 'balances'"
                type="button"
                class="screen-btn"
                @click="downloadFile('/api/export/inventory-detail', '低值易耗品库存明细表.xlsx')"
              >
                <Download />导出明细表
              </button>
              <button
                v-if="key === 'balances'"
                type="button"
                class="screen-btn"
                @click="bigScreen = true"
              >
                <Monitor />大屏显示
              </button>
              <button
                v-if="page.action && (stock ? writable.length : can(key))"
                type="button"
                class="primary"
                @click="open"
              >
                <Plus />{{ page.action }}
              </button>
            </div>
          </div>
          <div v-if="key === 'balances'" class="metrics">
            <article
              v-for="(v, k) in {
                物资种类: data.items.length,
                库房数量: new Set(available.map((r) => r.warehouse_id)).size,
                库存明细: data.balances.length,
                ...(any('amount')
                  ? data.balances.some((r: Row) => r.amount === undefined)
                    ? { 可见金额: money }
                    : { 库存总额: money }
                  : {}),
              }"
              :key="k"
            >
              {{ k }}<strong>{{ v }}</strong>
            </article>
          </div>
          <StockVisual
            v-if="key === 'balances' && balanceView === 'visual'"
            :data="data"
            :available="available"
            :maps="maps"
            :can="can"
            :any="any"
            :columns="columns"
            :focus="focusStock"
            @focused="focusStock = null"
            @reload="run(load)"
            @detail="openStockDetail"
          />
          <section v-else class="panel">
            <div class="tools">
              <label class="search"
                ><Search /><input
                  v-model="q"
                  aria-label="搜索"
                  placeholder="名称、编码、品牌、型号或分类"
                  @input="num = 1"
              /></label>
              <ElSelect
                v-if="stock"
                v-model="wh"
                clearable
                placeholder="全部库房"
                style="width: 156px"
                @change="
                  num = 1;
                  sh = undefined;
                "
                ><ElOption
                  v-for="w in data.warehouses.filter((w: Row) =>
                    available.some((s) => s.warehouse_id === w.id),
                  )"
                  :key="w.id"
                  :value="w.id"
                  :label="w.name"
              /></ElSelect>
              <ElSelect
                v-if="stock"
                v-model="sh"
                clearable
                filterable
                placeholder="全部货架"
                style="width: 200px"
                @change="num = 1"
              >
                <ElOption
                  v-for="s in available.filter(
                    (s) => !wh || s.warehouse_id === wh,
                  )"
                  :key="s.id"
                  :value="s.id"
                  :label="
                    (wh
                      ? ''
                      : maps.warehouses?.get(s.warehouse_id)?.name + ' / ') +
                    s.name
                  "
              /></ElSelect>
              <button aria-label="刷新" @click="run(load)"><Refresh /></button>
            </div>
            <div
              class="scroll card-table"
              tabindex="0"
              role="region"
              :aria-label="page.title"
            >
              <table>
                <thead>
                  <tr>
                    <th scope="col" v-for="(title, k) in columns" :key="k">
                      {{ title }}
                    </th>
                    <th v-if="key === 'balances'" scope="col">操作</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="r in rows.slice((num - 1) * 15, num * 15)"
                    :key="r.id"
                  >
                    <template v-for="(title, k, idx) in columns" :key="k">
                      <th v-if="idx === 0" scope="row">
                        {{ r[k] || "—" }}
                      </th>
                      <td v-else :data-label="title">
                        {{ r[k] || "—" }}
                      </td>
                    </template>
                    <td v-if="key === 'balances'" class="actions" data-label="操作">
                      <button type="button" @click="openStockDetail(r)">详情</button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div class="empty" v-if="!rows.length">
              <Box />{{ q || wh ? "没有符合条件的记录" : "暂无记录" }}
              <div v-if="admin && key === 'balances' && !data.balances.length">
                首次使用请依次完成 <button @click="go(1)">建立分类与档案</button> →
                <button @click="go(2)">新增库房</button> → 录入期初
              </div>
            </div>
            <footer>
              共 {{ rows.length }} 条
              <button :disabled="num === 1" @click="num--">上一页</button
              >{{ num
              }}<button :disabled="num * 15 >= rows.length" @click="num++">
                下一页
              </button>
            </footer>
          </section>
        </template>
      </section>
    </main>
    <ElDialog
      v-model="dialog"
      :title="stock ? '录入期初' : page.action"
      width="min(460px,94vw)"
      :close-on-click-modal="false"
    >
      <form @submit.prevent="run(save)">
        <template v-if="stock">
          <label
            >物资<ElSelect v-model="form.item_id" filterable @change="onOpeningItemChange"
              ><ElOption
                v-for="r in data.items"
                :key="r.id"
                :value="r.id"
                :label="
                  [r.code, r.name,r.brand,r.model, r.spec, r.unit].filter(Boolean).join(' · ')
                " /></ElSelect
          ></label>
          <label
            >库房<ElSelect
              v-model="form.warehouse_id"
              filterable
              @change="form.location = undefined"
              ><ElOption
                v-for="r in data.warehouses.filter((w: Row) =>
                  writable.some((s) => s.warehouse_id === w.id),
                )"
                :key="r.id"
                :value="r.id"
                :label="r.name" /></ElSelect
          ></label>
          <label
            >货架<ElSelect
              v-model="form.location"
              filterable
              :disabled="!form.warehouse_id"
              ><ElOption
                v-for="s in writable.filter(
                  (s) => s.warehouse_id === form.warehouse_id,
                )"
                :key="s.id"
                :label="s.name"
                :value="s.name" /></ElSelect
          ></label>
          <div class="pair">
            <label
              >数量<input required inputmode="decimal" v-model="form.qty"
            /></label>
            <label
              >单位成本（元）<input
                required
                inputmode="decimal"
                v-model="form.cost"
            /></label>
          </div>
          <div class="pair">
            <label>
              批号
              <div class="input-with-btn">
                <input
                  v-model="form.batch"
                  maxlength="80"
                  placeholder="效期物资自动生成"
                  autocorrect="off"
                  autocapitalize="none"
                  spellcheck="false"
                />
                <button
                  type="button"
                  class="gen-btn"
                  @click="form.batch = genOpeningBatch(form.item_id)"
                >
                  自动生成
                </button>
              </div>
            </label>
            <label>到期日<input type="date" v-model="form.expiry" /></label>
          </div>
          <p>
            效期物资必填批号及到期日。同仓、货架和批次仅可初始化一次，保存后直接入账。
          </p>
        </template>
        <template v-else>
          <label
            >名称<input required v-model="form.name" maxlength="80"
          /></label>
          <label
            >所属分类<ElSelect v-model="form.category_id" filterable clearable
              ><ElOption
                v-for="r in data.categories"
                :key="r.id"
                :value="r.id"
                :label="r.path" /></ElSelect
          ></label>
          <template v-if="key === 'items'">
            <label>
              物资编码
              <div class="input-with-btn">
                <input
                  maxlength="80"
                  v-model="form.code"
                  placeholder="留空保存时自动生成，或点击右侧生成"
                  autocorrect="off"
                  autocapitalize="none"
                  spellcheck="false"
                />
                <button
                  type="button"
                  class="gen-btn"
                  :disabled="busy"
                  @click="fillNextItemCode"
                >
                  自动生成
                </button>
              </div>
            </label>
            <div class="pair"><label>品牌<input v-model="form.brand" maxlength="80" placeholder="选填"/></label><label>型号<input v-model="form.model" maxlength="80" placeholder="选填"/></label></div>
            <div class="pair">
              <label>规格<input required v-model="form.spec" /></label
              ><label>基本单位<input required v-model="form.unit" /></label>
            </div>
            <label
              ><input type="checkbox" v-model="form.expiry_required" />
              启用批次效期管理</label
            >
          </template></template
        >
        <div class="end">
          <button type="button" @click="dialog = false">取消</button
          ><button class="primary" :disabled="busy">
            {{ stock ? "确认入账" : "保存" }}
          </button>
        </div>
      </form></ElDialog
    >
    <ElDialog
      :model-value="!!stockDetail"
      title="库存批次详情与溯源流水"
      width="min(820px,95vw)"
      @close="stockDetail = undefined"
    >
      <div v-if="stockDetail" class="stock-detail">
        <div class="detail-grid">
          <div><span>物资名称</span><b>{{ stockDetail.name }} ({{ stockDetail.code }})</b></div>
          <div><span>品牌 / 型号 / 规格</span><b>{{ [stockDetail.brand, stockDetail.model, stockDetail.spec].filter(Boolean).join(" · ") || "—" }}</b></div>
          <div><span>所属分类</span><b>{{ stockDetail.category || "—" }}</b></div>
          <div><span>库房 / 货架</span><b>{{ stockDetail.warehouse }} / {{ stockDetail.location }}</b></div>
          <div><span>批号 / 到期日</span><b>{{ stockDetail.batch || "无批号" }} / {{ stockDetail.expiry || "非效期" }}</b></div>
          <div><span>当前库存</span><b>{{ stockDetail.qty }} {{ stockDetail.unit }}（{{ stockDetail.quality }}）</b></div>
          <div v-if="stockDetail.amount !== undefined"><span>库存金额</span><b>¥ {{ stockDetail.amount }}</b></div>
          <div v-if="stockDetail.avgCost !== undefined && any('cost')"><span>参考均价</span><b>¥ {{ stockDetail.avgCost }} / {{ stockDetail.unit }}</b></div>
        </div>
        <h3 style="margin:16px 0 8px;font-size:15px;color:#143b39">关联批次流水（最近 {{ stockDetail.logs.length }} 条）</h3>
        <div v-if="stockDetail.logs.length" class="scroll card-table" style="max-height:38vh" tabindex="0" role="region" aria-label="关联批次流水">
          <table>
            <thead>
              <tr>
                <th scope="col">时间</th>
                <th scope="col">类型</th>
                <th scope="col">单号</th>
                <th scope="col">变动数量</th>
                <th v-if="any('cost')" scope="col">单位成本</th>
                <th v-if="any('amount')" scope="col">变动金额</th>
                <th scope="col">经办人 / 领用人</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="e in stockDetail.logs" :key="e.id">
                <th scope="row">{{ (e.occurred || e.created).replace("T", " ") }}</th>
                <td data-label="类型">{{ e.kind }}</td>
                <td data-label="单号">{{ e.document || "QC-" + e.id }}</td>
                <td data-label="变动数量">{{ Number(e.qty) > 0 ? "+" : "" }}{{ e.qty }} {{ stockDetail.unit }}</td>
                <td v-if="any('cost')" data-label="单位成本">{{ e.cost ?? "—" }}</td>
                <td v-if="any('amount')" data-label="变动金额">{{ e.amount ?? "—" }}</td>
                <td data-label="经办人 / 领用人">{{ e.operator || e.username }}{{ e.recipient ? " → " + e.recipient : "" }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else>当前账号无流水权限或暂无历史记录</p>
        <div class="end">
          <button type="button" class="primary" @click="stockDetail = undefined">关闭</button>
        </div>
      </div>
    </ElDialog>
    <BigScreen
      v-if="bigScreen"
      :data="data"
      :available="available"
      :maps="maps"
      :any="any"
      :money="money"
      @close="bigScreen = false"
      @reload="silentReload"
      @navigate="handleBigScreenNavigate"
      @detail="
        (r) => {
          bigScreen = false;
          openStockDetail(r);
        }
      "
    />
    <nav class="mobile-tabbar" aria-label="快捷导航">
      <template v-for="(n, i) in nav" :key="'tab-' + n.key">
        <button
          v-if="!system(n.key) && visible(n.key)"
          type="button"
          :class="{ active: key === n.key }"
          @click="go(i)"
        >
          <component :is="n.icon" />
          <span>{{
            {
              库存总览: "库存",
              出入库管理: "出入库",
              物资申购: "申购",
              送货交接: "送货",
            }[n.title] || n.title
          }}</span>
        </button>
      </template>
      <button
        type="button"
        :class="{ active: system(key) }"
        aria-controls="mobile-nav-drawer"
        :aria-expanded="drawerOpen"
        @click="openDrawer"
      >
        <Setting />
        <span>更多</span>
      </button>
    </nav>
    <dialog
      ref="drawerEl"
      id="mobile-nav-drawer"
      class="Drawer"
      aria-label="导航菜单"
    >
      <div ref="drawerScrollerEl" class="Drawer-scroller">
        <nav ref="drawerSheetEl" class="Drawer-sheet" aria-label="移动端主导航">
          <div class="Drawer-head">
            <div class="brand"><Box /> JQ 物资管理</div>
            <button
              type="button"
              class="Drawer-close"
              aria-label="关闭导航菜单"
              autofocus
              @click="closeDrawer"
            >
              <Close />
            </button>
          </div>
          <div class="Drawer-links">
            <template v-for="(n, i) in nav" :key="'m-' + n.key">
              <button
                v-if="!system(n.key) && visible(n.key)"
                type="button"
                :class="{ active: key === n.key }"
                @click="pickNavFromDrawer(i)"
              >
                <component :is="n.icon" />{{ n.title }}
              </button>
            </template>
            <template v-if="nav.some((n) => system(n.key) && visible(n.key))">
              <div
                style="
                  margin: 10px 8px 4px;
                  font-size: 12px;
                  font-weight: 600;
                  color: #6b8785;
                "
              >
                系统管理
              </div>
              <template v-for="(n, i) in nav" :key="'ms-' + n.key">
                <button
                  v-if="system(n.key) && visible(n.key)"
                  type="button"
                  :class="{ active: key === n.key }"
                  @click="pickNavFromDrawer(i)"
                >
                  <component :is="n.icon" />{{ n.title }}
                </button>
              </template>
            </template>
          </div>
          <div class="Drawer-foot">
            <span>{{ data.user.name || data.user.username }} · {{ admin ? "管理员" : "成员" }}</span>
            <button
              type="button"
              class="Drawer-logout"
              @click="
                closeDrawer();
                run(leave);
              "
            >
              <SwitchButton /> 退出
            </button>
          </div>
        </nav>
      </div>
    </dialog>
  </div>
  <div v-if="offline" class="pwa-offline" role="status" aria-live="polite">
    当前处于离线状态，恢复网络连接后可继续提交数据
  </div>
  <div v-if="updateAvailable" class="pwa-update" role="status" aria-live="polite">
    <span>检测到新版本已就绪</span>
    <div class="pwa-update-actions">
      <button type="button" class="primary" @click="applyUpdate">立即更新</button>
      <button type="button" @click="dismissUpdate">稍后</button>
    </div>
  </div>
</template>
<style scoped>
.detail-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 10px;
  background: #f6faf9;
  border: 1px solid #deece9;
  border-radius: 10px;
  padding: 12px 14px;
}
.detail-grid span {
  display: block;
  font-size: 12px;
  color: #5b7876;
}
.detail-grid b {
  color: #133b39;
  overflow-wrap: anywhere;
}
.notif-pop {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.notif-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid #edf3f2;
  padding-bottom: 8px;
}
.notif-head b {
  color: #133b39;
  font-size: 14px;
}
.notif-ref {
  padding: 4px 8px;
  font-size: 12px;
  color: #0b7a6f;
  background: #eaf6f3;
}
.notif-list {
  display: grid;
  gap: 8px;
  max-height: min(62dvh, 460px);
  overflow: auto;
}
.notif-item {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 4px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid #e1ecea;
  background: #fafdfb;
  text-align: left;
}
.notif-item:hover {
  border-color: #0d9488;
  background: #eff9f7;
}
.notif-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.notif-top small {
  color: #6b8482;
  font-size: 11px;
}
.notif-type {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 5px;
}
.notif-type.urgent {
  background: #fee2e2;
  color: #b91c1c;
}
.notif-type.warn {
  background: #fef3c7;
  color: #b45309;
}
.notif-type.info {
  background: #e0f2fe;
  color: #0369a1;
}
.notif-item b {
  font-size: 13px;
  color: #143838;
}
.notif-item p {
  margin: 0;
  font-size: 12px;
  color: #5b7574;
  white-space: normal;
}
.notif-empty {
  text-align: center;
  padding: 22px 8px;
  margin: 0;
  font-size: 13px;
}
</style>
