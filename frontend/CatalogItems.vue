<script setup lang="ts">
import { computed, ref } from "vue";
import {
  ElDialog,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElSelect,
} from "element-plus";
import {
  Plus,
  Search,
  Refresh,
  FolderOpened,
  EditPen,
  Delete,
  Download,
  Upload,
} from "@element-plus/icons-vue";
import CatTreeNode from "./CatTreeNode.vue";
import { deptDiscountRate, downloadFile, uploadSpreadsheet } from "./fileHelpers";

type Row = Record<string, any>;

const props = defineProps<{
  data: Row;
  can: (a: string, w?: number, s?: number) => boolean;
  api: (path: string, body?: Row) => Promise<any>;
}>();

const emit = defineEmits(["reload"]);

const selectedCat = ref<number>(0); // 0 = 全部物资, >0 = 具体分类 ID
const includeSub = ref(false);
const catQuery = ref("");
const itemQuery = ref("");
const collapsed = ref(new Set<number>());
const page = ref(1);
const busy = ref(false);

const catDialog = ref(false);
const catForm = ref<Row>({});

const itemDialog = ref(false);
const itemForm = ref<Row>({});
const codeTouched = ref(false);
let codeReqSeq = 0;

async function fillNextItemCode(force = true) {
  const seq = ++codeReqSeq;
  try {
    const res = await props.api(
      `items/next-code?category_id=${itemForm.value.category_id || ""}`,
    );
    if (seq !== codeReqSeq) return;
    if (force || !codeTouched.value) {
      itemForm.value.code = res?.code || "";
      if (force) codeTouched.value = false;
    }
  } catch (e) {
    if (force) ElMessage.error((e as Error).message);
  }
}

const detailDialog = ref(false);
const detailForm = ref<Row>({});

const batchDialog = ref(false);
const pasteText = ref("");
const batchRows = ref<Row[]>([]);

function addBatchRow(init?: Row) {
  const dept = init?.dept_name || "办公用品";
  const rate = deptDiscountRate(dept);
  const lp = Number(init?.list_price || 0);
  batchRows.value.push({
    name: init?.name || "",
    spec: init?.spec || "",
    unit: init?.unit || "个",
    list_price: lp ? String(lp) : "",
    dept_name: dept,
    discount_rate: String(rate),
    discount_price: lp ? (lp * rate).toFixed(2) : "",
  });
}

function openBatchDialog() {
  pasteText.value = "";
  batchRows.value = [];
  for (let i = 0; i < 3; i++) addBatchRow();
  batchDialog.value = true;
}

function recalcBatchRow(row: Row) {
  const rate = deptDiscountRate(row.dept_name);
  row.discount_rate = String(rate);
  const lp = Number(row.list_price || 0);
  row.discount_price = lp > 0 ? (lp * rate).toFixed(2) : "";
}

function parsePaste() {
  const lines = pasteText.value
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  let cnt = 0;
  for (const line of lines) {
    const cols = line.includes("\t") ? line.split("\t") : line.split(/[,，]/);
    const name = (cols[0] || "").trim();
    if (!name) continue;
    addBatchRow({
      name,
      spec: (cols[1] || "").trim(),
      unit: (cols[2] || "个").trim(),
      list_price: Number((cols[3] || "").trim()) || 0,
      dept_name: (cols[4] || "办公用品").trim(),
    });
    cnt++;
  }
  if (cnt > 0) ElMessage.success(`已解析填充 ${cnt} 行`);
  else ElMessage.warning("未解析到有效数据行");
}

async function submitBatchItems() {
  const valid = batchRows.value.filter((r) => String(r.name || "").trim());
  if (!valid.length) {
    ElMessage.warning("请至少填写一行物资名称");
    return;
  }
  busy.value = true;
  try {
    const res = await props.api("items/batch", {
      items: valid.map((r) => ({
        name: String(r.name).trim(),
        spec: String(r.spec || "").trim(),
        unit: String(r.unit || "个").trim(),
        list_price: String(r.list_price || 0),
        discount_rate: String(r.discount_rate || deptDiscountRate(r.dept_name)),
        discount_price: String(r.discount_price || 0),
        dept_name: String(r.dept_name || "").trim(),
      })),
    });
    ElMessage.success(
      `批量保存完成：新增 ${res.added} 条，更新 ${res.updated} 条`,
    );
    batchDialog.value = false;
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function onImportCategories(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  busy.value = true;
  try {
    const res = await uploadSpreadsheet("/api/categories/import", file);
    ElMessage.success(
      `分类导入完成：新增 ${res.created} 个，已存在跳过 ${res.skipped} 个`,
    );
    emit("reload");
  } catch (err) {
    ElMessage.error((err as Error).message);
  } finally {
    busy.value = false;
  }
}

async function onImportItems(e: Event) {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  busy.value = true;
  try {
    const res = await uploadSpreadsheet("/api/items/import", file);
    ElMessage.success(
      `物资导入完成：新增 ${res.added} 条，更新 ${res.updated} 条，自动建类 ${res.categories_created} 个`,
    );
    emit("reload");
  } catch (err) {
    ElMessage.error((err as Error).message);
  } finally {
    busy.value = false;
  }
}

const d = computed(() => props.data);
const canEditCat = computed(() => props.can("categories"));
const canEditItem = computed(() => props.can("items"));

const catList = computed<Row[]>(() => d.value.categories || []);
const itemList = computed<Row[]>(() => d.value.items || []);
const rootCat = computed(() => catList.value.find((c) => c.parent_id == null));

const catMap = computed(() => {
  const map = new Map<number, Row>();
  for (const c of catList.value) {
    map.set(c.id, {
      id: c.id,
      name: c.name,
      parent_id: c.parent_id,
      path: c.path,
      raw: c,
      directCount: 0,
      totalCount: 0,
      children: [] as Row[],
    });
  }
  for (const node of map.values()) {
    if (node.parent_id != null) {
      map.get(node.parent_id)?.children.push(node);
    }
  }
  for (const it of itemList.value) {
    let cur = map.get(it.category_id);
    if (cur) cur.directCount++;
    while (cur) {
      cur.totalCount++;
      cur = cur.parent_id != null ? map.get(cur.parent_id) : undefined;
    }
  }
  return map;
});

const topNodes = computed(() => {
  const roots = [...catMap.value.values()].filter((n) => n.parent_id == null);
  const q = catQuery.value.trim().toLowerCase();
  if (!q) return roots;
  function prune(node: Row): Row | null {
    const match = node.name.toLowerCase().includes(q);
    const children = match
      ? node.children
      : node.children.map(prune).filter((x: Row | null): x is Row => x !== null);
    if (match || children.length) return { ...node, children };
    return null;
  }
  return roots.map(prune).filter((x): x is Row => x !== null);
});

const selectedNode = computed(() =>
  selectedCat.value > 0 ? catMap.value.get(selectedCat.value) : undefined,
);

const selectedPath = computed(() => {
  if (selectedCat.value === 0) return "全部物资";
  return selectedNode.value?.path || "全部物资";
});

const subtreeIds = computed(() => {
  const ids = new Set<number>();
  if (selectedCat.value <= 0) return ids;
  function walk(node?: Row) {
    if (!node) return;
    ids.add(node.id);
    for (const c of node.children) walk(c);
  }
  walk(selectedNode.value);
  return ids;
});

const subtreeExtraCount = computed(() => {
  if (!selectedNode.value) return 0;
  return Math.max(
    0,
    selectedNode.value.totalCount - selectedNode.value.directCount,
  );
});

const filteredItems = computed(() => {
  const q = itemQuery.value.trim().toLowerCase();
  return itemList.value.filter((it) => {
    if (selectedCat.value > 0) {
      if (includeSub.value) {
        if (!subtreeIds.value.has(it.category_id)) return false;
      } else if (it.category_id !== selectedCat.value) {
        return false;
      }
    }
    if (!q) return true;
    const catPath = catMap.value.get(it.category_id)?.path || "";
    return [it.code, it.name, it.brand, it.model, it.spec, it.unit, catPath]
      .join(" ")
      .toLowerCase()
      .includes(q);
  });
});

// Exclude self and descendants when selecting parent in edit category modal
const editCatParentChoices = computed(() => {
  if (!catForm.value.id) return catList.value;
  const selfId = catForm.value.id as number;
  const forbidden = new Set<number>();
  function collect(node?: Row) {
    if (!node) return;
    forbidden.add(node.id);
    for (const ch of node.children) collect(ch);
  }
  collect(catMap.value.get(selfId));
  return catList.value.filter((c) => !forbidden.has(c.id));
});

function selectCat(id: number) {
  selectedCat.value = id;
  page.value = 1;
}

function toggleCat(id: number) {
  if (collapsed.value.has(id)) collapsed.value.delete(id);
  else collapsed.value.add(id);
}

function expandAll() {
  collapsed.value.clear();
}

function collapseToTop() {
  const topIds = new Set<number>();
  for (const c of catList.value) {
    if (c.parent_id != null) topIds.add(c.id);
  }
  collapsed.value = topIds;
}

function openCat(cat?: Row, defaultParent?: number | null) {
  if (cat) {
    catForm.value = {
      id: cat.id,
      name: cat.name,
      parent_id: cat.parent_id,
    };
  } else {
    const p =
      defaultParent ??
      (selectedCat.value > 0 ? selectedCat.value : rootCat.value?.id);
    catForm.value = { name: "", parent_id: p };
  }
  catDialog.value = true;
}

async function saveCat() {
  if (busy.value) return;
  busy.value = true;
  try {
    if (catForm.value.id) {
      await props.api(`categories/${catForm.value.id}`, {
        name: catForm.value.name,
        parent_id: catForm.value.parent_id,
      });
      ElMessage.success("分类已更新");
    } else {
      const id = await props.api("categories", {
        name: catForm.value.name,
        parent_id: catForm.value.parent_id,
      });
      let c = catMap.value.get(catForm.value.parent_id);
      while (c) {
        collapsed.value.delete(c.id);
        c = catMap.value.get(c.parent_id);
      }
      if (id) selectedCat.value = id;
      ElMessage.success("已新增分类");
    }
    catDialog.value = false;
    catQuery.value = "";
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

async function removeCat(cat: Row) {
  try {
    await ElMessageBox.confirm(
      `确认删除空分类「${cat.name}」？删除后不可恢复。`,
      "删除分类",
      { confirmButtonText: "删除", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  busy.value = true;
  try {
    await props.api(`categories/${cat.id}/delete`, {});
    ElMessage.success("已删除空分类");
    selectedCat.value = cat.parent_id || 0;
    page.value = 1;
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function openCreateItem() {
  if (!catList.value.length) {
    ElMessage.info("请先添加物资分类");
    return;
  }
  itemForm.value = {
    code: "",
    name: "",
    brand: "",
    model: "",
    spec: "",
    unit: "",
    category_id:
      selectedCat.value > 0 ? selectedCat.value : rootCat.value?.id,
    expiry_required: false,
    list_price: "0",
    discount_rate: "0.9",
    discount_price: "0",
    dept_name: "",
    safety_stock: "0",
    stock_status: "正常",
    note: "",
  };
  codeTouched.value = false;
  itemDialog.value = true;
  void fillNextItemCode(false);
}

async function saveItem() {
  if (busy.value) return;
  busy.value = true;
  try {
    await props.api("items", itemForm.value);
    itemDialog.value = false;
    ElMessage.success("物资档案已新增");
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function openDetail(r: Row) {
  detailForm.value = {
    id: r.id,
    code: r.code,
    name: r.name,
    spec: r.spec,
    unit: r.unit,
    brand: r.brand || "",
    model: r.model || "",
    category_id: r.category_id,
    list_price: r.list_price || "0",
    discount_rate: r.discount_rate || "1",
    discount_price: r.discount_price || "0",
    dept_name: r.dept_name || "",
    safety_stock: r.safety_stock || "0",
    stock_status: r.stock_status || "正常",
    note: r.note || "",
  };
  detailDialog.value = true;
}

async function saveDetail() {
  if (busy.value) return;
  busy.value = true;
  try {
    const {
      id,
      brand,
      model,
      category_id,
      spec,
      unit,
      list_price,
      discount_rate,
      discount_price,
      dept_name,
      safety_stock,
      stock_status,
      note,
    } = detailForm.value;
    await props.api(`items/${id}/details`, {
      brand,
      model,
      category_id,
      spec,
      unit,
      list_price: String(list_price || 0),
      discount_rate: String(discount_rate || 1),
      discount_price: String(discount_price || 0),
      dept_name,
      safety_stock: String(safety_stock || 0),
      stock_status,
      note,
    });
    detailDialog.value = false;
    ElMessage.success("物资档案已更新");
    emit("reload");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

const treeProps = computed(() => ({
  selected: selectedCat.value,
  includeSub: includeSub.value,
  canEditCat: canEditCat.value,
  collapsed: collapsed.value,
  toggle: toggleCat,
  select: selectCat,
  addChild: (id: number) => openCat(undefined, id),
  editCat: (cat: Row) => openCat(cat),
}));
</script>

<template>
  <div class="bar">
    <h1>物资与分类</h1>
    <div class="head-actions" style="flex-wrap:wrap">
      <button v-if="canEditCat" type="button" @click="openCat()">
        <Plus />新增分类
      </button>
      <label v-if="canEditCat" class="upload-pill">
        <Upload />导入分类
        <input type="file" accept=".xlsx,.xls,.csv" @change="onImportCategories" :disabled="busy" />
      </label>
      <button type="button" @click="downloadFile('/api/categories/template', '物资分类导入模板.xlsx')">
        <Download />分类模板
      </button>
      <button type="button" @click="downloadFile('/api/categories/export', '物资分类表.xlsx')">
        <Download />导出分类
      </button>
      <button v-if="canEditItem" type="button" @click="openBatchDialog">
        <Plus />批量录入
      </button>
      <label v-if="canEditItem" class="upload-pill">
        <Upload />导入物品
        <input type="file" accept=".xlsx,.xls,.csv" @change="onImportItems" :disabled="busy" />
      </label>
      <button type="button" @click="downloadFile('/api/items/template', '基础信息表导入模板.xlsx')">
        <Download />物品模板
      </button>
      <button
        type="button"
        @click="
          downloadFile(
            `/api/items/export?category_id=${selectedCat || ''}&include_sub=${includeSub ? 'true' : 'false'}`,
            '基础信息表.xlsx',
          )
        "
      >
        <Download />导出物品
      </button>
      <button
        v-if="canEditItem"
        type="button"
        class="primary"
        @click="openCreateItem"
      >
        <Plus />新增物资
      </button>
    </div>
  </div>

  <div class="cat-layout">
    <!-- 左侧：多层分类树 -->
    <section class="panel cat-tree-panel" aria-label="物资分类树">
      <div class="tree-top">
        <label class="search">
          <Search />
          <input
            type="search"
            aria-label="搜索分类"
            placeholder="搜索分类名称"
            v-model="catQuery"
            @input="expandAll"
          />
        </label>
        <div class="tree-btns">
          <button type="button" @click="expandAll">展开</button>
          <button type="button" @click="collapseToTop">收起</button>
        </div>
      </div>

      <div class="tree-body">
        <button
          type="button"
          class="root-pick"
          :class="{ chosen: selectedCat === 0 }"
          :aria-pressed="selectedCat === 0"
          @click="selectCat(0)"
        >
          <span><FolderOpened /> 全部物资</span>
          <small>{{ itemList.length }}</small>
        </button>

        <ul class="tree-list">
          <CatTreeNode
            v-for="node in topNodes"
            :key="node.id"
            :node="node"
            :depth="0"
            :tree="treeProps"
          />
        </ul>
        <p v-if="!topNodes.length && catQuery.trim()" class="tree-empty">
          未找到匹配的分类
        </p>
      </div>
    </section>

    <!-- 右侧：当前层级物资列表（可勾选显示下级） -->
    <section class="panel cat-main-panel">
      <div class="cat-banner">
        <div class="cat-title">
          <b>{{ selectedPath }}</b>
          <span class="cnt-chip">共 {{ filteredItems.length }} 种</span>
        </div>
        <div v-if="selectedNode && canEditCat" class="cat-ops">
          <button type="button" @click="openCat(undefined, selectedNode.id)">
            <Plus />新增子分类
          </button>
          <button
            v-if="selectedNode.parent_id != null"
            type="button"
            @click="openCat(selectedNode.raw)"
          >
            <EditPen />编辑分类
          </button>
          <button
            v-if="
              selectedNode.parent_id != null &&
              !selectedNode.children.length &&
              selectedNode.directCount === 0
            "
            type="button"
            class="del-btn"
            :disabled="busy"
            @click="removeCat(selectedNode.raw)"
          >
            <Delete />删除分类
          </button>
        </div>
      </div>

      <div class="tools">
        <label class="search">
          <Search />
          <input
            type="search"
            aria-label="搜索物资"
            placeholder="搜索编码、名称、品牌、型号或规格"
            v-model="itemQuery"
            @input="page = 1"
          />
        </label>
        <label v-if="selectedCat > 0" class="sub-toggle">
          <input type="checkbox" v-model="includeSub" @change="page = 1" />
          包含下级分类
        </label>
        <button type="button" aria-label="刷新" @click="emit('reload')">
          <Refresh />
        </button>
      </div>

      <div
        class="scroll card-table"
        role="region"
        aria-label="物资档案列表"
        tabindex="0"
      >
        <table>
          <thead>
            <tr>
              <th scope="col">物资编码</th>
              <th scope="col">物资名称</th>
              <th scope="col">品牌</th>
              <th scope="col">型号</th>
              <th scope="col">规格</th>
              <th scope="col">基本单位</th>
              <th scope="col">所属分类</th>
              <th scope="col">折前/折后价</th>
              <th scope="col">状态</th>
              <th scope="col">效期管理</th>
              <th v-if="canEditItem" scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="r in filteredItems.slice((page - 1) * 15, page * 15)"
              :key="r.id"
            >
              <th scope="row">{{ r.code }}</th>
              <td data-label="物资名称">{{ r.name }}</td>
              <td data-label="品牌">{{ r.brand || "—" }}</td>
              <td data-label="型号">{{ r.model || "—" }}</td>
              <td data-label="规格">{{ r.spec }}</td>
              <td data-label="基本单位">{{ r.unit }}</td>
              <td data-label="所属分类">
                {{ catMap.get(r.category_id)?.name || "—" }}
              </td>
              <td data-label="折前/折后价">
                {{ Number(r.list_price || 0).toFixed(2) }} /
                <b>{{ Number(r.discount_price || r.list_price || 0).toFixed(2) }}</b>
              </td>
              <td data-label="状态">{{ r.stock_status || "正常" }}</td>
              <td data-label="效期管理">
                <span :class="r.expiry_required ? 'on' : 'off'">
                  {{ r.expiry_required ? "启用" : "关闭" }}
                </span>
              </td>
              <td v-if="canEditItem" class="actions" data-label="操作">
                <button type="button" @click="openDetail(r)">编辑档案</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="!filteredItems.length" class="empty">
        <template v-if="selectedCat > 0 && !includeSub && subtreeExtraCount > 0">
          当前分类本层级暂无直属物资，下级分类共有
          <b>{{ subtreeExtraCount }}</b> 种物资。
          <div>
            <button type="button" @click="includeSub = true; page = 1">
              勾选并显示下级分类物资
            </button>
          </div>
        </template>
        <template v-else>当前条件下暂无物资记录</template>
      </div>

      <footer>
        共 {{ filteredItems.length }} 条
        <button type="button" :disabled="page === 1" @click="page--">
          上一页
        </button>
        {{ page }}
        <button
          type="button"
          :disabled="page * 15 >= filteredItems.length"
          @click="page++"
        >
          下一页
        </button>
      </footer>
    </section>
  </div>

  <!-- 新增 / 编辑分类弹窗 -->
  <ElDialog
    v-model="catDialog"
    :title="catForm.id ? '编辑物资分类' : '新增物资分类'"
    width="min(460px,94vw)"
    :close-on-click-modal="false"
  >
    <form @submit.prevent="saveCat">
      <label>
        上级分类
        <ElSelect v-model="catForm.parent_id" filterable>
          <ElOption
            v-for="c in editCatParentChoices"
            :key="c.id"
            :label="c.path"
            :value="c.id"
          />
        </ElSelect>
      </label>
      <label>
        分类名称
        <input
          v-model="catForm.name"
          required
          maxlength="80"
          placeholder="请输入分类名称（不能包含 /）"
        />
      </label>
      <div class="end">
        <button type="button" @click="catDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">保存</button>
      </div>
    </form>
  </ElDialog>

  <!-- 新增物资弹窗 -->
  <ElDialog
    v-model="itemDialog"
    title="新增物资档案"
    width="min(500px,95vw)"
    :close-on-click-modal="false"
  >
    <form @submit.prevent="saveItem">
      <label>
        物资编码
        <div class="input-with-btn">
          <input
            maxlength="80"
            v-model="itemForm.code"
            placeholder="留空保存时自动生成，或点击右侧生成"
            autocorrect="off"
            autocapitalize="none"
            spellcheck="false"
            @input="codeTouched = true"
          />
          <button
            type="button"
            class="gen-btn"
            :disabled="busy"
            @click="fillNextItemCode(true)"
          >
            自动生成
          </button>
        </div>
      </label>
      <div class="pair">
        <label>
          物资名称
          <input required maxlength="80" v-model="itemForm.name" />
        </label>
        <label>
          基本单位
          <input
            required
            maxlength="16"
            placeholder="瓶、盒、箱、件"
            v-model="itemForm.unit"
          />
        </label>
      </div>
      <div class="pair">
        <label>品牌<input maxlength="80" v-model="itemForm.brand" /></label>
        <label>型号<input maxlength="80" v-model="itemForm.model" /></label>
      </div>
      <label>
        规格
        <input required maxlength="80" v-model="itemForm.spec" />
      </label>
      <label>
        所属分类
        <ElSelect
          v-model="itemForm.category_id"
          filterable
          @change="if (!codeTouched) void fillNextItemCode(false);"
        >
          <ElOption
            v-for="c in catList"
            :key="c.id"
            :label="c.path"
            :value="c.id"
          />
        </ElSelect>
      </label>
      <label style="display:flex;align-items:center;gap:8px;margin-top:12px">
        <input type="checkbox" v-model="itemForm.expiry_required" />
        启用效期管理（入库/送货必填批号和到期日）
      </label>
      <div class="end">
        <button type="button" @click="itemDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">保存</button>
      </div>
    </form>
  </ElDialog>

  <!-- 编辑品牌型号及所属分类弹窗 -->
  <ElDialog
    v-model="detailDialog"
    title="编辑物资档案"
    width="min(480px,94vw)"
    :close-on-click-modal="false"
  >
    <form v-if="detailForm.id" @submit.prevent="saveDetail">
      <p style="margin-top:0">
        <b>{{ detailForm.code }}</b> · {{ detailForm.name }} · {{ detailForm.spec }}
      </p>
      <div class="pair">
        <label>品牌<input v-model="detailForm.brand" maxlength="80" /></label>
        <label>型号<input v-model="detailForm.model" maxlength="80" /></label>
      </div>
      <label>
        所属分类
        <ElSelect v-model="detailForm.category_id" filterable>
          <ElOption
            v-for="c in catList"
            :key="c.id"
            :label="c.path"
            :value="c.id"
          />
        </ElSelect>
      </label>
      <div class="pair">
        <label>折前定价（元）<input v-model="detailForm.list_price" inputmode="decimal" /></label>
        <label>折扣率<input v-model="detailForm.discount_rate" inputmode="decimal" /></label>
      </div>
      <div class="pair">
        <label>折后价格（元）<input v-model="detailForm.discount_price" inputmode="decimal" /></label>
        <label>归口部门<input v-model="detailForm.dept_name" maxlength="80" /></label>
      </div>
      <div class="pair">
        <label>安全库存<input v-model="detailForm.safety_stock" inputmode="decimal" /></label>
        <label>库存状态
          <select v-model="detailForm.stock_status">
            <option v-for="s in ['正常', '闲置', '损毁', '报废']" :key="s">{{ s }}</option>
          </select>
        </label>
      </div>
      <div class="end">
        <button type="button" @click="detailDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">保存</button>
      </div>
    </form>
  </ElDialog>

  <!-- 批量录入基础信息弹窗（支持从 Excel 复制粘贴） -->
  <ElDialog
    v-model="batchDialog"
    title="批量录入基础信息（支持从 Excel 直接复制粘贴）"
    width="min(980px, 96vw)"
  >
    <p style="margin-top:0;font-size:13px;color:#4f6b6d">
      列顺序：<b>名称 | 品牌规格 | 单位 | 折前定价 | 部门</b>。办公用品默认 9 折、工程 8.5 折、其他 8 折，自动匹配或创建对应分类。
    </p>
    <div style="display:flex;gap:8px;align-items:flex-end;margin-bottom:10px">
      <textarea
        v-model="pasteText"
        rows="3"
        style="flex:1;padding:8px;border:1px solid #c6dad6;border-radius:8px;font-size:13px"
        placeholder="粘贴 Excel 多行数据（制表符或逗号分隔）"
      ></textarea>
      <button type="button" class="primary" @click="parsePaste">解析填充</button>
    </div>
    <div style="max-height:42vh;overflow:auto;border:1px solid #d7e4e2;border-radius:8px">
      <table style="width:100%;border-collapse:collapse;font-size:13px">
        <thead>
          <tr style="background:#f1f6f5">
            <th style="padding:7px">名称 *</th>
            <th style="padding:7px">品牌规格</th>
            <th style="padding:7px;width:68px">单位</th>
            <th style="padding:7px;width:90px">折前定价</th>
            <th style="padding:7px;width:110px">部门</th>
            <th style="padding:7px;width:90px">折后价格</th>
            <th style="padding:7px;width:44px">删</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(br, bi) in batchRows" :key="bi">
            <td style="padding:4px"><input v-model="br.name" style="margin-top:0;min-height:30px" /></td>
            <td style="padding:4px"><input v-model="br.spec" style="margin-top:0;min-height:30px" /></td>
            <td style="padding:4px"><input v-model="br.unit" style="margin-top:0;min-height:30px" /></td>
            <td style="padding:4px"><input v-model="br.list_price" type="number" step="0.01" @input="recalcBatchRow(br)" style="margin-top:0;min-height:30px" /></td>
            <td style="padding:4px">
              <select v-model="br.dept_name" @change="recalcBatchRow(br)" style="margin-top:0;min-height:30px">
                <option v-for="dp in ['办公用品', '餐厅', '厨房', '客房', '客服', '工程', '绿化', '理发室']" :key="dp">{{ dp }}</option>
              </select>
            </td>
            <td style="padding:4px"><input v-model="br.discount_price" type="number" step="0.01" style="margin-top:0;min-height:30px" /></td>
            <td style="padding:4px;text-align:center"><button type="button" @click="batchRows.splice(bi, 1)">×</button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="end" style="margin-top:12px">
      <button type="button" style="margin-right:auto" @click="addBatchRow()">+ 增加一行</button>
      <button type="button" @click="batchDialog = false">取消</button>
      <button type="button" class="primary" :disabled="busy" @click="submitBatchItems">批量保存全部行</button>
    </div>
  </ElDialog>
</template>

<style scoped>
.upload-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 0 12px;
  margin: 0;
  min-height: 36px;
  border-radius: 6px;
  border: 1px solid #c3ddd7;
  background: #eff8f6;
  color: #0b6f60;
  font-size: 13px;
  cursor: pointer;
  position: relative;
  overflow: hidden;
  white-space: nowrap;
}
.upload-pill input { position: absolute; inset: 0; opacity: 0; cursor: pointer; margin: 0; }
.upload-pill svg { width: 16px; height: 16px; flex: none; }
:deep(.card-table th),
:deep(.card-table td) {
  padding: 11px 12px;
}
.head-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.cat-layout {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
  margin-top: 20px;
}
.cat-tree-panel,
.cat-main-panel {
  margin-top: 0;
}
.tree-top {
  padding: 12px;
  border-bottom: 1px solid #edf2f1;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tree-top .search {
  max-width: none;
  min-width: 0;
}
.tree-btns {
  display: flex;
  gap: 6px;
}
.tree-btns button {
  flex: 1;
  padding: 5px 8px;
  font-size: 12px;
  background: #f2f7f6;
  color: #2f5753;
}
.tree-body {
  padding: 10px 8px 14px;
  max-height: 62vh;
  overflow: auto;
}
.root-pick {
  width: 100%;
  justify-content: space-between;
  padding: 8px 10px;
  border-radius: 8px;
  color: #204240;
  margin-bottom: 4px;
}
.root-pick span {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.root-pick svg {
  width: 16px;
  height: 16px;
  color: #087969;
}
.root-pick small {
  background: #eef4f3;
  color: #4a6f69;
  border-radius: 99px;
  padding: 1px 7px;
  font-size: 12px;
}
.root-pick.chosen {
  background: #dff2ec;
  color: #09594d;
  font-weight: 600;
}
.root-pick.chosen small {
  background: white;
  color: #067566;
}
.tree-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.tree-empty {
  text-align: center;
  font-size: 13px;
  padding: 16px 8px;
  margin: 0;
}
.cat-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 14px 18px;
  background: #f8fbfa;
  border-bottom: 1px solid #e9f0ee;
}
.cat-title {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex-wrap: wrap;
}
.cat-title b {
  font-size: 16px;
  color: #153f39;
  overflow-wrap: anywhere;
}
.cnt-chip {
  font-size: 12px;
  background: #e3f5f1;
  color: #0b7a6f;
  padding: 3px 9px;
  border-radius: 99px;
  font-weight: 600;
}
.cat-ops {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.cat-ops button {
  padding: 6px 10px;
  font-size: 13px;
  background: white;
  border: 1px solid #d5e2df;
  color: #067566;
}
.cat-ops button.del-btn {
  color: #b91c1c;
  border-color: #f3c4bf;
  background: #fdf2f2;
}
.cat-ops button svg {
  width: 14px;
  height: 14px;
}
.sub-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #244a47;
  background: #f2f7f6;
  padding: 7px 12px;
  border-radius: 7px;
  cursor: pointer;
  user-select: none;
}
.tools label.search {
  margin-right: auto;
}
.tools > button {
  margin-left: 0;
}
@media (max-width: 960px) {
  .cat-layout {
    grid-template-columns: 1fr;
  }
  .tree-body {
    max-height: 36vh;
  }
}
</style>
