<script setup lang="ts">
import { computed, ref } from "vue";
import { ElDialog, ElMessage, ElSelect, ElOption } from "element-plus";
import { Plus, Search, Refresh } from "@element-plus/icons-vue";
import CategoryBranch from "./CategoryBranch.vue";
type Row = Record<string, any>;
const props = defineProps<{
  data: Row;
  edit: boolean;
  api: (path: string, body: Row) => Promise<any>;
}>();
const emit = defineEmits(["reload"]);
const query = ref(""),
  selected = ref<number>(),
  collapsed = ref(new Set<number>()),
  dialog = ref(false),
  parent = ref<number>(),
  name = ref(""),
  busy = ref(false);
const cats = computed<Row[]>(() => props.data.categories);
const root = computed(() => cats.value.find((c) => c.parent_id === null)!);
const current = computed(
  () => cats.value.find((c) => c.id === selected.value) || root.value,
);
const catalog = computed(() => {
  const map = new Map<number, Row>();
  for (const c of cats.value) map.set(c.id, { ...c, count: 0, children: [] });
  for (const c of map.values()) map.get(c.parent_id)?.children.push(c);
  for (const item of props.data.items) {
    let c = map.get(item.category_id);
    while (c) {
      c.count++;
      c = map.get(c.parent_id);
    }
  }
  return map;
});
const treeRoot = computed(() => {
  const text = query.value.trim().toLowerCase();
  const top = catalog.value.get(root.value.id)!;
  if (!text) return top;
  function prune(c: Row): Row | null {
    if (c.name.toLowerCase().includes(text)) return c;
    const children = c.children.map(prune).filter(Boolean);
    return children.length || c === top ? { ...c, children } : null;
  }
  return prune(top)!;
});
const shown = computed(() =>
  props.data.items.filter((i: Row) => {
    const path = catalog.value.get(i.category_id)?.path;
    return (
      path === current.value.path ||
      path?.startsWith(current.value.path + " / ")
    );
  }),
);
function add(id: number) {
  parent.value = id;
  name.value = "";
  dialog.value = true;
}
function toggle(id: number) {
  if (collapsed.value.has(id)) collapsed.value.delete(id);
  else collapsed.value.add(id);
}
const tree = computed(() => ({
  selected: current.value.id,
  collapsed: collapsed.value,
  edit: props.edit,
  add,
  toggle,
  select: (id: number) => (selected.value = id),
}));
async function save() {
  if (busy.value) return;
  busy.value = true;
  try {
    selected.value = await props.api("categories", {
      name: name.value,
      parent_id: parent.value,
    });
    let c = catalog.value.get(parent.value!);
    while (c) {
      collapsed.value.delete(c.id);
      c = catalog.value.get(c.parent_id);
    }
    dialog.value = false;
    query.value = "";
    emit("reload");
    ElMessage.success("已新增分类");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <div class="bar">
    <h1>物资分类</h1>
    <button v-if="edit" class="primary" @click="add(root.id)">
      <Plus />新增大类
    </button>
  </div>
  <section class="panel">
    <div class="tools">
      <label class="search"
        ><Search /><input
          type="search"
          aria-label="搜索分类"
          placeholder="搜索分类名称"
          v-model="query"
          @input="collapsed.clear()"
      /></label>
      <button @click="collapsed.clear()">全部展开</button
      ><button
        @click="
          collapsed = new Set(
            cats.filter((c) => c.id !== root.id).map((c) => c.id),
          )
        "
      >
        收起至大类
      </button>
      <button aria-label="刷新" @click="emit('reload')"><Refresh /></button>
    </div>
    <div class="canvas" role="region" tabindex="0" aria-label="分类组织架构">
      <ul>
        <CategoryBranch :node="treeRoot" :depth="0" :tree="tree" />
      </ul>
      <p
        v-if="
          !treeRoot.children.length &&
          query.trim() &&
          !root.name.includes(query.trim())
        "
      >
        未找到匹配的分类
      </p>
    </div>
    <div class="note">
      数字为含下级的物资种类数。点击分类查看物资<span v-if="edit"
        >，点击 ＋ 添加下级分类</span
      >。
    </div>
  </section>
  <section class="panel">
    <div class="path">
      <b>{{ current.path }}</b><span>{{ shown.length }} 种物资</span>
    </div>
    <div class="scroll" v-if="shown.length">
      <table>
        <thead>
          <tr>
            <th scope="col">物资编码</th>
            <th scope="col">物资名称</th>
            <th scope="col">品牌</th><th scope="col">型号</th><th scope="col">规格</th>
            <th scope="col">基本单位</th>
            <th scope="col">所属分类</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in shown" :key="r.id">
            <td>{{ r.code }}</td>
            <td>{{ r.name }}</td>
            <td>{{r.brand||"—"}}</td><td>{{r.model||"—"}}</td><td>{{ r.spec }}</td>
            <td>{{ r.unit }}</td>
            <td>{{ catalog.get(r.category_id)?.name }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else>当前分类及下级暂无物资</p>
  </section>
  <ElDialog
    v-model="dialog"
    title="新增分类"
    width="min(460px,94vw)"
    :close-on-click-modal="false"
  >
    <form @submit.prevent="save">
      <label
        >上级分类<ElSelect v-model="parent" filterable
          ><ElOption
            v-for="c in cats"
            :key="c.id"
            :label="c.path"
            :value="c.id" /></ElSelect
      ></label>
      <label
        >分类名称<input
          v-model="name"
          required
          maxlength="80"
          placeholder="请输入分类名称"
      /></label>
      <div class="end">
        <button type="button" @click="dialog = false">取消</button
        ><button class="primary" :disabled="busy">保存</button>
      </div>
    </form></ElDialog
  >
</template>
<style scoped>
.canvas {
  overflow: auto;
  max-height: 58vh;
  border-block: 1px solid #e6eeeb;
  background:
    radial-gradient(#dae6e3 0.8px, transparent 1px) 0 0/16px 16px,
    #f8fbfa;
}
.canvas > ul {
  width: max-content;
  min-width: 100%;
  margin: 0;
  padding: 25px 12px 32px;
  list-style: none;
}
.tools button {
  margin: 0;
}
.tools label {
  margin-right: auto;
}
.note,
.path {
  padding: 14px 20px;
  color: #637e7a;
}
.path {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.path b {
  font-size: 16px;
  color: #153f39;
  overflow-wrap: anywhere;
}
.path span {
  flex: none;
}
p {
  text-align: center;
  padding: 8px;
}
@media (max-width: 700px) {
  .canvas > ul {
    width: 100%;
  }
  .tools .search {
    flex-basis: 100%;
    max-width: none;
  }
}
</style>
