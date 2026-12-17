<script setup lang="ts">
import { ArrowDown, ArrowRight, Plus } from "@element-plus/icons-vue";
type Row = Record<string, any>;
defineProps<{
  node: Row;
  depth: number;
  tree: {
    label?: string;
    selected: number;
    edit: boolean;
    collapsed: Set<number>;
    add: (id: number) => void;
    toggle: (id: number) => void;
    select: (id: number) => void;
  };
}>();
</script>
<template>
  <li :class="depth === 0 ? 'origin' : depth === 1 ? 'branch' : 'twig'">
    <div class="node" :class="{ chosen: node.id === tree.selected }">
      <button
        v-if="node.children.length"
        class="fold"
        :aria-label="
          (tree.collapsed.has(node.id) ? '展开' : '收起') + node.name
        "
        :aria-expanded="!tree.collapsed.has(node.id)"
        @click="tree.toggle(node.id)"
      >
        <component :is="tree.collapsed.has(node.id) ? ArrowRight : ArrowDown" />
      </button>
      <button
        class="select"
        :aria-pressed="node.id === tree.selected"
        @click="tree.select(node.id)"
      >
        {{ node.name }} <small>{{ node.count }}</small>
      </button>
      <button
        v-if="tree.edit"
        class="plus"
        :title="'在' + node.name + '下新增' + (tree.label || '分类')"
        :aria-label="'在' + node.name + '下新增' + (tree.label || '分类')"
        @click="tree.add(node.id)"
      >
        <Plus />
      </button>
    </div>
    <ul
      v-if="node.children.length && !tree.collapsed.has(node.id)"
      :class="depth === 0 ? 'trunk' : 'children'"
    >
      <CategoryBranch
        v-for="child in node.children"
        :key="child.id"
        :node="child"
        :tree="tree"
        :depth="depth + 1"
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
li {
  position: relative;
  --line: 1px solid #b4cfc9;
}
.node {
  display: flex;
  align-items: center;
  border: 1px solid #dae6e3;
  background: white;
  border-radius: 9px;
  padding: 5px;
  min-width: 136px;
  max-width: 245px;
  position: relative;
  z-index: 1;
}
.node:hover,
.node.chosen {
  border-color: #138271;
  box-shadow: 0 0 0 2px #13827112;
}
.node button {
  padding: 5px;
  gap: 7px;
  color: #19675b;
}
.node button svg {
  width: 14px;
  height: 14px;
}
.node .select {
  flex: 1;
  color: #264744;
  overflow-wrap: anywhere;
  justify-content: space-between;
  text-align: left;
}
.node small {
  background: #edf5f3;
  border-radius: 5px;
  padding: 1px 5px;
  color: #46716a;
}
.origin > .node {
  background: #106c5f;
  margin: auto;
  width: fit-content;
  color: white;
  min-width: 188px;
  padding: 8px;
}
.origin > .node button {
  color: white;
}
.origin > .node button:hover {
  background: #ffffff22;
}
.origin > .node .select {
  font-size: 16px;
  font-weight: 600;
}
.trunk {
  display: flex;
  justify-content: center;
  padding-top: 22px;
  position: relative;
}
.trunk:before,
.branch:after {
  position: absolute;
  content: "";
  height: 22px;
  left: 50%;
  top: 0;
  border-left: var(--line);
}
.branch {
  padding: 22px 7px 0;
}
.branch:before {
  content: "";
  position: absolute;
  inset: 0 0 auto;
  border-top: var(--line);
}
.branch:first-child:before {
  left: 50%;
}
.branch:last-child:before {
  right: 50%;
}
.branch > .node {
  margin: auto;
  max-width: none;
  background: #e4f4ef;
  border-color: #a6d6c7;
  font-weight: 600;
}
.branch > .node.chosen {
  border-color: #138271;
}
.branch > .node small {
  background: #fff;
}
.children {
  padding-left: 14px;
}
.twig {
  padding: 13px 0 0 14px;
}
.twig:before {
  position: absolute;
  content: "";
  left: 0;
  top: 0;
  bottom: 0;
  border-left: var(--line);
}
.twig:last-child:before {
  bottom: auto;
  height: 35px;
}
.twig:after {
  content: "";
  position: absolute;
  left: 0;
  top: 35px;
  width: 14px;
  border-top: var(--line);
}
.twig > .node {
  max-width: none;
}
.twig > .node .select {
  max-width: 210px;
}
@media (max-width: 700px) {
  .trunk {
    display: block;
    padding: 0 0 0 12px;
  }
  .origin > .node {
    margin: 0;
  }
  .branch {
    padding: 14px 0 0 12px;
  }
  .branch > .node {
    max-width: none;
  }
  .trunk:before {
    display: none;
  }
  .branch:before,
  .branch:first-child:before {
    left: 0;
    top: 0;
    height: 100%;
    border-left: var(--line);
    border-top: 0;
  }
  .branch:last-child:before {
    height: 36px;
  }
  .branch:after {
    border-top: var(--line);
    left: 0;
    top: 36px;
    width: 12px;
    border-left: 0;
  }
}
</style>
