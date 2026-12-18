<script setup lang="ts">
import { computed, ref } from "vue";
import { ElDialog, ElMessage } from "element-plus";
import { Plus, Search, Refresh } from "@element-plus/icons-vue";

type Row = Record<string, any>;

const props = defineProps<{
  data: Row;
  kind: string;
  can: (a: string, w?: number, s?: number) => boolean;
  api: (path: string, body?: Row) => Promise<any>;
}>();

const emit = defineEmits(["reload"]);

const d = computed(() => props.data);
const k = computed(() => props.kind);

const names: Record<string, string> = {
  roles: "角色",
  audit: "授权日志",
};
const add: Record<string, string> = {
  roles: "role_edit",
};
const cols: Record<string, string[]> = {
  roles: ["角色名称", "权限明细", "状态"],
  audit: ["时间", "经办人", "操作", "记录名称"],
};
const logNames: Record<string, string> = {
  departments: "部门",
  people: "人员",
  roles: "角色",
  categories: "物资分类",
  shelves: "货架",
  warehouses: "库房",
  deliveries: "送货单",
  purchases: "申购单",
  mail: "邮箱配置",
};
const logOps: Record<string, string> = {
  add: "新增",
  edit: "修改",
  delete: "删除",
  revise: "更正",
  reject: "驳回/退回",
  inspect: "核验",
  sign_supplier: "供方签字",
  sign_keeper: "收方签字",
  post: "双签入库",
  cancel: "取消",
  first_approve: "主管初审",
  final_approve: "财务终审",
  decide: "临时品名决策",
  dispatch: "派发供应商",
  to_delivery: "转送货单",
  direct_receive: "直接入库",
  settings: "修改阈值",
};

const f = ref<Row>({});
const query = ref("");
const visible = ref(false);
const readonly = ref(false);
const busy = ref(false);
const page = ref(1);

const list = (key: string): Row[] => d.value[key] || [];

const rights = computed<Record<string, string>>(() =>
  Object.assign({}, ...Object.values(d.value.groups)),
);

const canAdd = computed(() => !!add[k.value] && props.can(add[k.value]!));

function editable() {
  return canAdd.value;
}

function cells(r: Row): string[] {
  const state = r.active ? "启用" : "停用";
  if (k.value === "roles") {
    return [
      r.name,
      r.actions.map((a: string) => rights.value[a]).join("、"),
      state,
    ];
  }
  const [type = "", op = ""] = String(r.action || "").split(".");
  if (type === "demo") {
    return [
      r.created.replace("T", " "),
      r.username,
      "导入样例",
      r.detail?.name || "",
    ];
  }
  return [
    r.created.replace("T", " "),
    r.username,
    (logOps[op] || "操作") + (logNames[type] || type),
    r.detail?.name || "",
  ];
}

const rows = computed(() =>
  list(k.value).filter((r) =>
    cells(r)
      .join(" ")
      .toLowerCase()
      .includes(query.value.trim().toLowerCase()),
  ),
);

function open(r?: Row, copy = false, view = false) {
  readonly.value = view;
  const row = r ? JSON.parse(JSON.stringify(r)) : { name: "", active: true };
  if (k.value === "roles") {
    row.actions ??= [];
    if (copy) {
      delete row.id;
      row.name += "（副本）";
    }
  }
  f.value = row;
  visible.value = true;
}

function toggle(action: string) {
  const chosen = new Set<string>(f.value.actions);
  if (chosen.has(action)) {
    for (const dep of d.value.dependencies[action] || []) chosen.add(dep);
  } else {
    for (const a of chosen) {
      if (d.value.dependencies[a]?.includes(action)) chosen.delete(a);
    }
  }
  f.value.actions = [...chosen];
}

async function save() {
  if (busy.value) return;
  busy.value = true;
  try {
    await props.api("manage/" + k.value, { ...f.value });
    visible.value = false;
    f.value = {};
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
    <h1>
      {{ kind === "audit" ? names[kind] : names[kind] + "权限" }}
    </h1>
    <button v-if="canAdd" type="button" class="primary" @click="open()">
      <Plus />新增{{ names[kind] }}
    </button>
  </div>

  <section class="panel">
    <div class="tools">
      <label class="search">
        <Search />
        <input
          type="search"
          aria-label="搜索"
          v-model="query"
          @input="page = 1"
          placeholder="搜索名称或关键字"
        />
      </label>
      <button type="button" aria-label="刷新" @click="emit('reload')">
        <Refresh />
      </button>
    </div>

    <div class="scroll card-table" role="region" :aria-label="names[kind]" tabindex="0">
      <table>
        <thead>
          <tr>
            <th scope="col" v-for="c in cols[kind]" :key="c">{{ c }}</th>
            <th scope="col">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows.slice((page - 1) * 15, page * 15)" :key="r.id">
            <template v-for="(v, i) in cells(r)" :key="i">
              <th v-if="i === 0" scope="row">{{ v }}</th>
              <td
                v-else
                :data-label="cols[kind]?.[i]"
                :class="{ wrap: v?.length > 18 }"
              >
                <span :class="{ on: v === '启用', off: v === '停用' }">{{
                  v
                }}</span>
              </td>
            </template>
            <td class="actions" data-label="操作">
              <button v-if="editable()" type="button" @click="open(r)">
                编辑
              </button>
              <button
                v-if="kind === 'roles' && canAdd"
                type="button"
                @click="open(r, true)"
              >
                复制
              </button>
              <button
                v-if="kind === 'audit' || kind === 'roles'"
                type="button"
                @click="open(r, false, true)"
              >
                详情
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="empty" v-if="!rows.length">暂无记录</div>
    <footer>
      共 {{ rows.length }} 条
      <button type="button" :disabled="page === 1" @click="page--">
        上一页
      </button>
      {{ page }}
      <button
        type="button"
        :disabled="page * 15 >= rows.length"
        @click="page++"
      >
        下一页
      </button>
    </footer>
  </section>

  <ElDialog
    v-model="visible"
    :title="(readonly ? '查看' : f.id ? '编辑' : '新增') + names[kind]"
    width="min(700px,95vw)"
    top="5vh"
    destroy-on-close
    :close-on-click-modal="false"
  >
    <div v-if="kind === 'audit'">
      <p>{{ cells(f).join(" · ") }}</p>
      <pre>{{ JSON.stringify(f.detail, null, 2) }}</pre>
    </div>
    <form v-else @submit.prevent="save">
      <fieldset :disabled="readonly" class="plain">
        <div class="pair">
          <label>
            名称
            <input v-model="f.name" required maxlength="80" />
          </label>
        </div>
        <label>
          <input type="checkbox" v-model="f.active" />
          启用
        </label>
        <template v-if="kind === 'roles'">
          <p>
            自动关联必要的查看权限。全单位操作不能限定到库房。需要不同范围时请拆成多个角色。金额与单位成本可通过数量相互推算。
          </p>
          <fieldset
            v-for="(group, title) in d.groups"
            :key="title"
            class="options"
          >
            <legend>{{ title }}</legend>
            <label v-for="(label, a) in group" :key="a">
              <input
                type="checkbox"
                :value="a"
                v-model="f.actions"
                @change="toggle(String(a))"
              />
              {{ label }}
            </label>
          </fieldset>
        </template>
      </fieldset>
      <div v-if="!readonly" class="end">
        <button type="button" @click="visible = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">保存</button>
      </div>
    </form>
  </ElDialog>
</template>
