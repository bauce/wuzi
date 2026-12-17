<script setup lang="ts">
import { computed, ref } from "vue";
import { ElDialog, ElMessage } from "element-plus";
import {
  OfficeBuilding,
  Grid,
  Plus,
  Refresh,
  Search,
  EditPen,
} from "@element-plus/icons-vue";
type Row = Record<string, any>;
const props = defineProps<{
  data: Row;
  can: (a: string, w?: number, s?: number) => boolean;
  api: (path: string, body: Row) => Promise<any>;
}>();
const emit = defineEmits(["reload"]);
const query = ref(""),
  visible = ref(false),
  busy = ref(false),
  form = ref<Row>({});
const rooms = computed(() => {
  const search = query.value.trim().toLowerCase();
  return props.data.warehouses
    .map((w: Row) => {
      const all = props.data.shelves.filter(
        (s: Row) =>
          s.warehouse_id === w.id && props.can("warehouse", w.id, s.id),
      );
      return {
        ...w,
        all,
        match: w.name.toLowerCase().includes(search),
        shelves: all.filter((s: Row) => s.name.toLowerCase().includes(search)),
      } as Row;
    })
    .filter(
      (w: Row) =>
        (w.all.length ||
          props.can("warehouse", w.id) ||
          props.can("warehouse_add")) &&
        (w.match || w.shelves.length),
    );
});
function edit(row?: Row, warehouse?: number) {
  form.value = row
    ? { ...row }
    : warehouse
      ? { name: "", warehouse_id: warehouse, active: true }
      : { name: "" };
  visible.value = true;
}
async function save() {
  if (busy.value) return;
  busy.value = true;
  try {
    const body = form.value;
    await props.api(
      body.warehouse_id
        ? "manage/shelves"
        : body.id
          ? "manage/warehouses"
          : "warehouses",
      body,
    );
    query.value = "";
    visible.value = false;
    emit("reload");
    ElMessage.success("已保存");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <div class="bar">
    <h1>库房管理</h1>
    <button v-if="can('warehouse_add')" class="primary" @click="edit()">
      <Plus />新增库房
    </button>
  </div>
  <div class="tools panel">
    <label class="search"
      ><Search /><input
        aria-label="搜索库房或货架"
        placeholder="搜索库房或货架"
        v-model="query"
        type="search"
    /></label>
    <span>{{ rooms.length }} 个库房</span>
    <button aria-label="刷新" @click="emit('reload')"><Refresh /></button>
  </div>
  <div class="rooms">
    <section class="room" v-for="w in rooms" :key="w.id">
      <div class="heading">
        <OfficeBuilding />
        <h2>{{ w.name }}</h2>
        <button
          v-if="can('warehouse_edit', w.id)"
          :aria-label="'编辑库房 ' + w.name"
          @click="edit({ id: w.id, name: w.name })"
        >
          <EditPen />
        </button>
        <button
          class="add"
          v-if="can('shelf_add', w.id)"
          @click="edit(undefined, w.id)"
        >
          <Plus />新增货架
        </button>
      </div>
      <div class="sub">
        {{ w.match ? "货架" : "匹配货架" }} ·
        {{ w.match ? w.all.length : w.shelves.length }}
      </div>
      <div class="rack" v-for="s in w.match ? w.all : w.shelves" :key="s.id">
        <Grid /><span>{{ s.name }}</span
        ><small :class="s.active ? 'on' : 'off'">{{
          s.active ? "启用" : "停用"
        }}</small>
        <button v-if="can('shelf_edit', w.id, s.id)" @click="edit(s)">
          编辑
        </button>
      </div>
    </section>
  </div>
  <div v-if="!rooms.length" class="panel empty">
    {{ query ? "没有匹配的库房或货架" : "暂无可见库房" }}
  </div>
  <ElDialog
    v-model="visible"
    :title="(form.id ? '编辑' : '新增') + (form.warehouse_id ? '货架' : '库房')"
    width="min(440px,94vw)"
    :close-on-click-modal="false"
  >
    <form @submit.prevent="save">
      <p v-if="form.warehouse_id">
        所属库房　{{
          data.warehouses.find((w: Row) => w.id === form.warehouse_id)?.name
        }}
      </p>
      <label
        >{{ form.warehouse_id ? "货架" : "库房" }}名称<input
          v-model="form.name"
          maxlength="80"
          required
      /></label>
      <label v-if="form.warehouse_id"
        ><input type="checkbox" v-model="form.active" /> 启用货架</label
      >
      <div class="end">
        <button type="button" @click="visible = false">取消</button
        ><button :disabled="busy" class="primary">保存</button>
      </div>
    </form></ElDialog
  >
</template>
<style scoped>
.rooms {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 390px), 1fr));
  gap: 18px;
  margin-top: 18px;
  align-items: start;
}
.room {
  background: white;
  border: 1px solid #dee9e7;
  border-radius: 12px;
  padding: 16px 20px;
}
.heading,
.rack {
  display: flex;
  gap: 9px;
  align-items: center;
}
.heading > svg,
.rack > svg {
  width: 20px;
  color: #087969;
  flex: none;
}
.rack > svg {
  width: 16px;
  color: #7c9993;
}
h2 {
  font-size: 17px;
  margin: 0;
  overflow-wrap: anywhere;
}
.add {
  margin-left: auto;
  background: #eaf6f2;
  white-space: nowrap;
}
.room button {
  padding: 7px;
  color: #067566;
  flex: none;
}
.rack {
  padding: 11px 0;
  min-height: 56px;
  border-top: 1px solid #edf2f0;
}
.rack span {
  flex: 1;
  overflow-wrap: anywhere;
}
.sub,
.tools span {
  font-size: 13px;
  color: #698180;
}
.sub {
  margin: 14px 0 8px;
}
@media (max-width: 460px) {
  .room {
    padding: 12px;
  }
  .heading {
    flex-wrap: wrap;
  }
}
</style>
