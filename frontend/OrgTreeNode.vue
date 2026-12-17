<script setup lang="ts">
import { ArrowDown, ArrowRight, Plus, EditPen } from "@element-plus/icons-vue";

type Row = Record<string, any>;

defineProps<{
  node: Row;
  depth: number;
  tree: {
    selected: number;
    includeSub: boolean;
    showCounts: boolean;
    canEditDept: boolean;
    collapsed: Set<number>;
    toggle: (id: number) => void;
    select: (id: number) => void;
    addChild: (id: number) => void;
    editDept: (dept: Row) => void;
  };
}>();
</script>

<template>
  <li class="org-item">
    <div
      class="org-row"
      :class="{ chosen: node.id === tree.selected, inactive: !node.active }"
      :style="{ paddingLeft: depth * 16 + 6 + 'px' }"
    >
      <button
        v-if="node.children.length"
        type="button"
        class="fold"
        :aria-label="(tree.collapsed.has(node.id) ? '展开' : '收起') + node.name"
        :aria-expanded="!tree.collapsed.has(node.id)"
        @click="tree.toggle(node.id)"
      >
        <component :is="tree.collapsed.has(node.id) ? ArrowRight : ArrowDown" />
      </button>
      <span v-else class="fold-gap" aria-hidden="true" />

      <button
        type="button"
        class="pick"
        :aria-pressed="node.id === tree.selected"
        @click="tree.select(node.id)"
      >
        <span class="label">
          {{ node.name }}
          <em v-if="!node.active" class="off-tag">停用</em>
        </span>
        <small v-if="tree.showCounts">
          {{ tree.includeSub ? node.totalCount : node.directCount }}
        </small>
      </button>

      <div v-if="tree.canEditDept" class="row-ops">
        <button
          v-if="node.active"
          type="button"
          class="mini"
          :title="'在' + node.name + '下新增子部门'"
          :aria-label="'在' + node.name + '下新增子部门'"
          @click="tree.addChild(node.id)"
        >
          <Plus />
        </button>
        <button
          type="button"
          class="mini"
          :title="'编辑部门 ' + node.name"
          :aria-label="'编辑部门 ' + node.name"
          @click="tree.editDept(node.raw)"
        >
          <EditPen />
        </button>
      </div>
    </div>

    <ul v-if="node.children.length && !tree.collapsed.has(node.id)" class="org-sub">
      <OrgTreeNode
        v-for="child in node.children"
        :key="child.id"
        :node="child"
        :depth="depth + 1"
        :tree="tree"
      />
    </ul>
  </li>
</template>

<style scoped>
ul {
  margin: 0;
  padding: 0;
  list-style: none;
}
.org-row {
  display: flex;
  align-items: center;
  gap: 2px;
  border-radius: 8px;
  padding-right: 4px;
  margin: 2px 0;
  min-height: 36px;
}
.org-row:hover {
  background: #edf5f3;
}
.org-row.chosen {
  background: #dff2ec;
  box-shadow: inset 3px 0 0 #087969;
}
.org-row.inactive .label {
  color: #7c8d8b;
}
.fold,
.mini {
  min-width: 26px;
  min-height: 26px;
  padding: 4px;
  color: #19675b;
  flex: none;
}
.fold svg,
.mini svg {
  width: 13px;
  height: 13px;
}
.fold-gap {
  width: 26px;
  flex: none;
}
.pick {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 6px 6px;
  text-align: left;
  color: #204240;
}
.pick:hover {
  background: transparent;
}
.org-row.chosen .pick {
  font-weight: 600;
  color: #09594d;
}
.label {
  overflow-wrap: anywhere;
  line-height: 1.35;
}
.off-tag {
  font-style: normal;
  font-size: 11px;
  background: #ecefef;
  color: #657474;
  padding: 1px 5px;
  border-radius: 4px;
  margin-left: 4px;
  font-weight: 400;
}
small {
  flex: none;
  background: #eef4f3;
  color: #4a6f69;
  border-radius: 99px;
  padding: 1px 7px;
  font-size: 12px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}
.org-row.chosen small {
  background: white;
  color: #067566;
}
.row-ops {
  display: flex;
  align-items: center;
  opacity: 0;
  transition: opacity 0.15s ease;
}
.org-row:hover .row-ops,
.org-row:focus-within .row-ops,
.org-row.chosen .row-ops {
  opacity: 1;
}
@media (hover: none) {
  .row-ops {
    opacity: 1;
  }
}
</style>
