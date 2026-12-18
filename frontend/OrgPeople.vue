<script setup lang="ts">
import { computed, ref } from "vue";
import { ElDialog, ElMessage } from "element-plus";
import {
  Plus,
  Search,
  Refresh,
  OfficeBuilding,
  EditPen,
} from "@element-plus/icons-vue";
import OrgTreeNode from "./OrgTreeNode.vue";

type Row = Record<string, any>;

const props = defineProps<{
  data: Row;
  can: (a: string, w?: number, s?: number) => boolean;
  api: (path: string, body?: Row) => Promise<any>;
}>();

const emit = defineEmits(["reload"]);

const selectedDept = ref<number>(0); // 0 = 全部组织, -1 = 未分配部门, >0 = 具体部门 ID
const includeSub = ref(false);
const deptQuery = ref("");
const personQuery = ref("");
const collapsed = ref(new Set<number>());
const page = ref(1);
const busy = ref(false);

const deptDialog = ref(false);
const deptForm = ref<Row>({});

const personDialog = ref(false);
const personReadonly = ref(false);
const personForm = ref<Row>({});

const d = computed(() => props.data);
const hasPeople = computed(() => props.can("people"));
const canEditDept = computed(() => props.can("department_edit"));
const canAddPerson = computed(() => props.can("person_add"));

const list = (key: string): Row[] => d.value[key] || [];
const find = (key: string, id: number) => list(key).find((r) => r.id === id);

const rights = computed<Record<string, string>>(() =>
  Object.assign({}, ...Object.values(d.value.groups)),
);

const deptMap = computed(() => {
  const map = new Map<number, Row>();
  for (const dep of list("departments")) {
    map.set(dep.id, {
      id: dep.id,
      name: dep.name,
      active: dep.active,
      parent_id: dep.parent_id,
      raw: dep,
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
  for (const u of list("people")) {
    if (u.department_id != null && map.has(u.department_id)) {
      let cur = map.get(u.department_id);
      if (cur) cur.directCount++;
      while (cur) {
        cur.totalCount++;
        cur = cur.parent_id != null ? map.get(cur.parent_id) : undefined;
      }
    }
  }
  return map;
});

const topNodes = computed(() => {
  const roots = [...deptMap.value.values()].filter((n) => n.parent_id == null);
  const q = deptQuery.value.trim().toLowerCase();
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

const unassignedCount = computed(
  () => list("people").filter((u) => u.department_id == null).length,
);

const selectedDeptNode = computed(() =>
  selectedDept.value > 0 ? deptMap.value.get(selectedDept.value) : undefined,
);

const selectedDeptPath = computed(() => {
  if (selectedDept.value === 0) return "全部组织";
  if (selectedDept.value === -1) return "未分配部门";
  const parts: string[] = [];
  let cur = selectedDeptNode.value;
  while (cur) {
    parts.unshift(cur.name);
    cur = cur.parent_id != null ? deptMap.value.get(cur.parent_id) : undefined;
  }
  return parts.join(" / ") || "全部组织";
});

const subtreeIds = computed(() => {
  const ids = new Set<number>();
  if (selectedDept.value <= 0) return ids;
  function walk(node?: Row) {
    if (!node) return;
    ids.add(node.id);
    for (const c of node.children) walk(c);
  }
  walk(selectedDeptNode.value);
  return ids;
});

const grants = (id: number) =>
  list("assignments")
    .filter((g) => g.user_id === id)
    .map(({ role_id, warehouse_id, shelf_id }) => ({
      role_id,
      warehouse_id,
      shelf_id,
    }));

const scope = (g: Row) =>
  [
    find("warehouses", g.warehouse_id)?.name || "全单位",
    find("shelves", g.shelf_id)?.name,
  ]
    .filter(Boolean)
    .join(" / ");

const roleName = (g: Row) => find("roles", g.role_id)?.name || "请选择角色";

const globalRole = (id: number) =>
  find("roles", id)?.actions.some(
    (a: string) => a in d.value.groups["全单位操作"],
  );

function personDeptName(u: Row) {
  return find("departments", u.department_id)?.name || "未分配";
}

function personScopeText(u: Row) {
  if (u.role === "admin") return "内置管理员";
  if (u.role === "viewer") return "全库只读";
  if (!d.value.assignments) return "—";
  return (
    grants(u.id)
      .map((g) => roleName(g) + " · " + scope(g))
      .join("；") || "未授权"
  );
}

const filteredPeople = computed(() => {
  const q = personQuery.value.trim().toLowerCase();
  return list("people").filter((u) => {
    if (selectedDept.value === -1 && u.department_id != null) return false;
    if (selectedDept.value > 0) {
      if (includeSub.value) {
        if (!subtreeIds.value.has(u.department_id)) return false;
      } else if (u.department_id !== selectedDept.value) {
        return false;
      }
    }
    if (!q) return true;
    return [
      u.name || u.username,
      u.username,
      u.email || "",
      personDeptName(u),
      personScopeText(u),
      u.active ? "启用" : "停用",
    ]
      .join(" ")
      .toLowerCase()
      .includes(q);
  });
});

// Fallback table when user can view departments but cannot view people
const filteredDepts = computed(() => {
  const q = personQuery.value.trim().toLowerCase();
  return list("departments").filter((dep) => {
    if (selectedDept.value > 0 && !subtreeIds.value.has(dep.id)) return false;
    if (!q) return true;
    return dep.name.toLowerCase().includes(q);
  });
});

const tableRows = computed(() =>
  hasPeople.value ? filteredPeople.value : filteredDepts.value,
);

const subtreeExtraCount = computed(() => {
  if (!selectedDeptNode.value) return 0;
  return Math.max(
    0,
    selectedDeptNode.value.totalCount - selectedDeptNode.value.directCount,
  );
});

function selectDept(id: number) {
  selectedDept.value = id;
  page.value = 1;
}

function toggleDept(id: number) {
  if (collapsed.value.has(id)) collapsed.value.delete(id);
  else collapsed.value.add(id);
}

function expandAll() {
  collapsed.value.clear();
}

function collapseAll() {
  collapsed.value = new Set(list("departments").map((dep) => dep.id));
}

function editablePerson(r: Row) {
  return (
    r.id !== d.value.user.id &&
    r.role !== "admin" &&
    ["person_edit", "status", "grant", "reset"].some((a) => props.can(a))
  );
}

function openDept(dept?: Row, defaultParent: number | null = null) {
  deptForm.value = dept
    ? { id: dept.id, name: dept.name, parent_id: dept.parent_id ?? null, active: dept.active }
    : { name: "", parent_id: defaultParent, active: true };
  deptDialog.value = true;
}

async function saveDept() {
  if (busy.value) return;
  busy.value = true;
  try {
    const id = await props.api("manage/departments", deptForm.value);
    deptDialog.value = false;
    if (deptForm.value.parent_id) collapsed.value.delete(deptForm.value.parent_id);
    if (!deptForm.value.id && id) selectedDept.value = id;
    emit("reload");
    ElMessage.success("部门已保存");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

function openPerson(r?: Row, readonly = false) {
  personReadonly.value = readonly;
  const defaultDeptId =
    selectedDept.value > 0 && selectedDeptNode.value?.active
      ? selectedDept.value
      : null;
  const row = r
    ? JSON.parse(JSON.stringify(r))
    : { name: "", email: "", active: true, department_id: defaultDeptId };
  delete row.role;
  row.name ||= row.username || "";
  row.email ||= "";
  row.department_id ??= null;
  if (props.can("grant")) {
    row.assignments = r ? grants(r.id) : [];
  }
  personForm.value = row;
  personDialog.value = true;
}

const preview = computed(() => {
  const summary = new Map<string, Set<string>>();
  for (const g of personForm.value.assignments || []) {
    const role = find("roles", g.role_id);
    if (!role?.active || !personForm.value.active) continue;
    const label = scope(g);
    if (!summary.has(label)) summary.set(label, new Set());
    for (const action of role.actions)
      summary.get(label)!.add(rights.value[action]!);
  }
  return [...summary].map(
    ([name, actions]) => name + " · " + [...actions].join("、"),
  );
});

async function savePerson() {
  if (busy.value) return;
  busy.value = true;
  try {
    const body = { ...personForm.value };
    if (!body.password) delete body.password;
    const mail = String(body.email || "").trim().toLowerCase();
    if (mail && !/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}@qq\.com$/.test(mail)) {
      throw Error("电子邮箱仅支持 QQ 邮箱（以 @qq.com 结尾）");
    }
    body.email = mail;
    if (
      list("people").find((p) => p.id === body.id)?.role === "viewer" &&
      !body.assignments?.length
    ) {
      delete body.assignments;
    }
    if (body.assignments?.some((g: Row) => g.warehouse_id === undefined)) {
      throw Error("请明确选择授权范围");
    }
    await props.api("manage/people", body);
    personDialog.value = false;
    personForm.value = {};
    emit("reload");
    ElMessage.success("人员已保存");
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    busy.value = false;
  }
}

const treeProps = computed(() => ({
  selected: selectedDept.value,
  includeSub: includeSub.value,
  showCounts: hasPeople.value,
  canEditDept: canEditDept.value,
  collapsed: collapsed.value,
  toggle: toggleDept,
  select: selectDept,
  addChild: (id: number) => openDept(undefined, id),
  editDept: (dept: Row) => openDept(dept),
}));
</script>

<template>
  <div class="bar">
    <h1>部门与人员</h1>
    <div class="head-actions">
      <button
        v-if="canEditDept"
        type="button"
        @click="openDept(undefined, selectedDept > 0 && selectedDeptNode?.active ? selectedDept : null)"
      >
        <Plus />新增部门
      </button>
      <button
        v-if="canAddPerson"
        type="button"
        class="primary"
        @click="openPerson()"
      >
        <Plus />新增人员
      </button>
    </div>
  </div>

  <div class="org-layout">
    <!-- 左侧：组织机构树 -->
    <section class="panel org-tree-panel" aria-label="组织机构树">
      <div class="tree-top">
        <label class="search">
          <Search />
          <input
            type="search"
            aria-label="搜索部门"
            placeholder="搜索部门名称"
            v-model="deptQuery"
            @input="expandAll"
          />
        </label>
        <div class="tree-btns">
          <button type="button" @click="expandAll">展开</button>
          <button type="button" @click="collapseAll">收起</button>
        </div>
      </div>

      <div class="tree-body">
        <button
          type="button"
          class="root-pick"
          :class="{ chosen: selectedDept === 0 }"
          :aria-pressed="selectedDept === 0"
          @click="selectDept(0)"
        >
          <span><OfficeBuilding /> 全部组织</span>
          <small v-if="hasPeople">{{ list("people").length }}</small>
          <small v-else>{{ list("departments").length }}</small>
        </button>

        <button
          v-if="hasPeople && unassignedCount"
          type="button"
          class="root-pick"
          :class="{ chosen: selectedDept === -1 }"
          :aria-pressed="selectedDept === -1"
          @click="selectDept(-1)"
        >
          <span>未分配部门</span>
          <small>{{ unassignedCount }}</small>
        </button>

        <ul class="tree-list">
          <OrgTreeNode
            v-for="node in topNodes"
            :key="node.id"
            :node="node"
            :depth="0"
            :tree="treeProps"
          />
        </ul>
        <p v-if="!topNodes.length && deptQuery.trim()" class="tree-empty">
          未找到匹配的部门
        </p>
      </div>
    </section>

    <!-- 右侧：人员管理（无 people 权限时展示部门列表） -->
    <section class="panel org-main-panel">
      <div class="org-banner">
        <div class="org-title">
          <b>{{ selectedDeptPath }}</b>
          <span
            v-if="selectedDeptNode"
            :class="selectedDeptNode.active ? 'on' : 'off'"
          >
            {{ selectedDeptNode.active ? "启用" : "停用" }}
          </span>
        </div>
        <div v-if="selectedDeptNode && canEditDept" class="dept-ops">
          <button
            v-if="selectedDeptNode.active"
            type="button"
            @click="openDept(undefined, selectedDeptNode.id)"
          >
            <Plus />新增子部门
          </button>
          <button type="button" @click="openDept(selectedDeptNode.raw)">
            <EditPen />编辑部门
          </button>
        </div>
      </div>

      <div class="tools">
        <label class="search">
          <Search />
          <input
            type="search"
            aria-label="搜索人员"
            :placeholder="hasPeople ? '搜索姓名、账号、QQ邮箱或范围' : '搜索部门名称'"
            v-model="personQuery"
            @input="page = 1"
          />
        </label>
        <label v-if="hasPeople && selectedDept > 0" class="sub-toggle">
          <input type="checkbox" v-model="includeSub" @change="page = 1" />
          包含下级部门
        </label>
        <button type="button" aria-label="刷新" @click="emit('reload')">
          <Refresh />
        </button>
      </div>

      <div
        v-if="hasPeople"
        class="scroll card-table"
        role="region"
        aria-label="人员列表"
        tabindex="0"
      >
        <table>
          <thead>
            <tr>
              <th scope="col">姓名</th>
              <th scope="col">账号</th>
              <th scope="col">电子邮箱</th>
              <th scope="col">所属部门</th>
              <th scope="col">角色与范围</th>
              <th scope="col">状态</th>
              <th scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="r in filteredPeople.slice((page - 1) * 15, page * 15)"
              :key="r.id"
            >
              <th scope="row">{{ r.name || r.username }}</th>
              <td data-label="账号">{{ r.username }}</td>
              <td data-label="电子邮箱">{{ r.email || "—" }}</td>
              <td data-label="所属部门">{{ personDeptName(r) }}</td>
              <td data-label="角色与范围" :class="{ wrap: personScopeText(r).length > 18 }">
                {{ personScopeText(r) }}
              </td>
              <td data-label="状态">
                <span :class="r.active ? 'on' : 'off'">
                  {{ r.active ? "启用" : "停用" }}
                </span>
              </td>
              <td class="actions" data-label="操作">
                <button
                  v-if="editablePerson(r)"
                  type="button"
                  @click="openPerson(r)"
                >
                  编辑
                </button>
                <button
                  v-if="can('grant')"
                  type="button"
                  @click="openPerson(r, true)"
                >
                  权限预览
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-else class="scroll card-table" role="region" aria-label="部门列表" tabindex="0">
        <table>
          <thead>
            <tr>
              <th scope="col">部门名称</th>
              <th scope="col">上级部门</th>
              <th scope="col">状态</th>
              <th v-if="canEditDept" scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="r in filteredDepts.slice((page - 1) * 15, page * 15)"
              :key="r.id"
            >
              <th scope="row">{{ r.name }}</th>
              <td data-label="上级部门">{{ find("departments", r.parent_id)?.name || "顶级部门" }}</td>
              <td data-label="状态">
                <span :class="r.active ? 'on' : 'off'">
                  {{ r.active ? "启用" : "停用" }}
                </span>
              </td>
              <td v-if="canEditDept" class="actions" data-label="操作">
                <button type="button" @click="openDept(r)">编辑</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="!tableRows.length" class="empty">
        <template v-if="hasPeople && selectedDept > 0 && !includeSub && subtreeExtraCount > 0 && !personQuery">
          当前机构本层级暂无直属人员（下级部门有 {{ subtreeExtraCount }} 人）
          <div>
            <button type="button" @click="includeSub = true">
              勾选「包含下级部门」查看
            </button>
          </div>
        </template>
        <template v-else>暂无记录</template>
      </div>

      <footer>
        共 {{ tableRows.length }} 条
        <button type="button" :disabled="page === 1" @click="page--">
          上一页
        </button>
        {{ page }}
        <button
          type="button"
          :disabled="page * 15 >= tableRows.length"
          @click="page++"
        >
          下一页
        </button>
      </footer>
    </section>
  </div>

  <!-- 部门新增 / 编辑弹窗 -->
  <ElDialog
    v-model="deptDialog"
    :title="(deptForm.id ? '编辑' : '新增') + '部门'"
    width="min(460px,95vw)"
    destroy-on-close
    :close-on-click-modal="false"
  >
    <form @submit.prevent="saveDept">
      <label>
        部门名称
        <input v-model="deptForm.name" required maxlength="80" />
      </label>
      <label>
        上级部门
        <select v-model="deptForm.parent_id">
          <option :value="null">顶级部门</option>
          <option
            v-for="r in list('departments').filter(
              (r) => r.active && r.id !== deptForm.id,
            )"
            :key="r.id"
            :value="r.id"
          >
            {{ r.name }}
          </option>
        </select>
      </label>
      <label>
        <input type="checkbox" v-model="deptForm.active" />
        启用
      </label>
      <div class="end">
        <button type="button" @click="deptDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">保存</button>
      </div>
    </form>
  </ElDialog>

  <!-- 人员新增 / 编辑 / 权限预览弹窗 -->
  <ElDialog
    v-model="personDialog"
    :title="(personReadonly ? '查看' : personForm.id ? '编辑' : '新增') + '人员'"
    width="min(700px,95vw)"
    top="5vh"
    destroy-on-close
    :close-on-click-modal="false"
  >
    <form @submit.prevent="savePerson">
      <fieldset :disabled="personReadonly" class="plain">
        <div class="pair">
          <label>
            姓名
            <input
              v-model="personForm.name"
              required
              maxlength="80"
              :disabled="personForm.id && !can('person_edit')"
            />
          </label>
          <label>
            登录账号
            <input
              v-model="personForm.username"
              required
              :disabled="!!personForm.id"
              autocomplete="off"
              autocorrect="off"
              autocapitalize="none"
              spellcheck="false"
            />
          </label>
        </div>
        <div class="pair">
          <label>
            所属部门
            <select
              v-model="personForm.department_id"
              :disabled="personForm.id && !can('person_edit')"
            >
              <option :value="null">未分配</option>
              <option
                v-for="r in list('departments').filter(
                  (r) => r.active || r.id === personForm.department_id,
                )"
                :key="r.id"
                :value="r.id"
              >
                {{ r.name }}
              </option>
            </select>
          </label>
          <label v-if="!personReadonly && (!personForm.id || can('reset'))">
            {{ personForm.id ? "重置密码（留空不改）" : "初始密码" }}
            <input
              type="password"
              autocomplete="new-password"
              :required="!personForm.id"
              maxlength="256"
              placeholder="请输入密码"
              v-model="personForm.password"
            />
          </label>
        </div>
        <label>
          电子邮箱（仅 QQ 邮箱，方便微信推送）
          <input
            type="email"
            autocomplete="email"
            autocorrect="off"
            autocapitalize="none"
            spellcheck="false"
            maxlength="120"
            placeholder="例如：12345678@qq.com（选填）"
            :disabled="personForm.id && !can('person_edit')"
            v-model="personForm.email"
          />
        </label>
        <label>
          <input
            type="checkbox"
            v-model="personForm.active"
            :disabled="personForm.id && !can('status')"
          />
          启用
        </label>

        <template v-if="personForm.assignments">
          <div class="bar">
            <b>角色与范围</b>
            <button
              v-if="!personReadonly"
              type="button"
              @click="personForm.assignments.push({ shelf_id: null })"
            >
              ＋ 添加授权
            </button>
          </div>
          <div v-for="(g, i) in personForm.assignments" :key="i" class="grant">
            <select
              required
              aria-label="角色"
              v-model="g.role_id"
              @change="
                g.warehouse_id = undefined;
                g.shelf_id = null;
              "
            >
              <option disabled :value="undefined">选择角色</option>
              <option v-for="r in list('roles')" :key="r.id" :value="r.id">
                {{ r.name }}{{ r.active ? "" : "（停用）" }}
              </option>
            </select>
            <select
              aria-label="授权库房"
              v-model="g.warehouse_id"
              @change="g.shelf_id = null"
            >
              <option disabled :value="undefined">选择范围</option>
              <option :value="null">全单位</option>
              <option
                v-for="w in globalRole(g.role_id) ? [] : list('warehouses')"
                :value="w.id"
                :key="w.id"
              >
                {{ w.name }}
              </option>
            </select>
            <span v-if="g.shelf_id">
              保留旧范围 · {{ find("shelves", g.shelf_id)?.name }}
            </span>
            <button
              v-if="!personReadonly"
              type="button"
              @click="personForm.assignments.splice(i, 1)"
            >
              移除
            </button>
          </div>
          <div class="preview">
            <b>生效权限预览</b>
            <p v-for="line in preview" :key="line">{{ line }}</p>
            <p v-if="!preview.length">
              {{
                personForm.username &&
                list("people").find((p) => p.id === personForm.id)?.role === "admin"
                  ? "内置管理员 · 全部权限"
                  : list("people").find((p) => p.id === personForm.id)?.role ===
                      "viewer"
                    ? "原账号全库只读，重新授权后按新范围生效"
                    : "无生效权限"
              }}
            </p>
          </div>
        </template>
      </fieldset>
      <div v-if="!personReadonly" class="end">
        <button type="button" @click="personDialog = false">取消</button>
        <button type="submit" class="primary" :disabled="busy">保存</button>
      </div>
    </form>
  </ElDialog>
</template>

<style scoped>
.head-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.head-actions > button:not(.primary) {
  background: white;
  border: 1px solid #d5e2df;
  color: #125c51;
}
.org-layout {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 18px;
  margin-top: 22px;
  align-items: start;
}
.org-tree-panel,
.org-main-panel {
  margin-top: 0;
}
.tree-top {
  padding: 14px;
  border-bottom: 1px solid #edf2f1;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tree-top .search {
  max-width: none;
}
.tree-btns {
  display: flex;
  gap: 6px;
}
.tree-btns button {
  flex: 1;
  padding: 6px 10px;
  font-size: 13px;
  background: #f4f8f7;
  color: #365c59;
}
.tree-btns button:hover {
  background: #e5f1ee;
}
.tree-body {
  padding: 10px 10px 14px;
  max-height: 64vh;
  overflow: auto;
}
.root-pick {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  border-radius: 8px;
  color: #204240;
  margin-bottom: 2px;
}
.root-pick span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.root-pick svg {
  width: 15px;
  height: 15px;
  color: #087969;
}
.root-pick.chosen {
  background: #dff2ec;
  color: #09594d;
  font-weight: 600;
  box-shadow: inset 3px 0 0 #087969;
}
.root-pick small {
  background: #eef4f3;
  color: #4a6f69;
  border-radius: 99px;
  padding: 1px 7px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.root-pick.chosen small {
  background: white;
  color: #067566;
}
.tree-list {
  margin: 4px 0 0;
  padding: 0;
  list-style: none;
}
.tree-empty {
  text-align: center;
  font-size: 13px;
  padding: 16px 8px;
  margin: 0;
}
.org-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 14px 18px;
  background: #f8fbfa;
  border-bottom: 1px solid #e9f0ee;
}
.org-title {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.org-title b {
  font-size: 16px;
  color: #153f39;
  overflow-wrap: anywhere;
}
.dept-ops {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.dept-ops button {
  padding: 6px 10px;
  font-size: 13px;
  background: white;
  border: 1px solid #d5e2df;
  color: #067566;
}
.dept-ops button svg {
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
  .org-layout {
    grid-template-columns: 1fr;
  }
  .tree-body {
    max-height: 36vh;
  }
}
</style>
