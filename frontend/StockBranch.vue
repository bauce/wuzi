<script setup lang="ts">
import { ArrowDown, ArrowRight } from "@element-plus/icons-vue";

type Row = Record<string, any>;

defineProps<{
  node: Row;
  depth: number;
  tree: {
    selected: string;
    showAmount: boolean;
    collapsed: Set<string>;
    toggle: (id: string) => void;
    select: (id: string) => void;
  };
}>();
</script>

<template>
  <li :class="depth === 0 ? 'origin' : depth === 1 ? 'branch' : 'twig'">
    <div class="node" :class="{ chosen: node.id === tree.selected }">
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
      <button
        type="button"
        class="select"
        :aria-pressed="node.id === tree.selected"
        @click="tree.select(node.id)"
      >
        <span class="head-row">
          <span class="node-name">{{ node.name }}</span>
          <small>{{ node.count }} 条</small>
        </span>
        <span class="meta-row">
          <span>{{ node.skuCount }} 种</span>
          <span v-if="tree.showAmount && node.hasAmount" class="amt">{{
            node.amountText
          }}</span>
        </span>
        <span class="bar-track" aria-hidden="true">
          <span
            class="bar-fill"
            :style="{
              width:
                Math.max(node.sharePct > 0 ? 4 : 0, Math.min(100, node.sharePct)) +
                '%',
            }"
          />
        </span>
        <span v-if="node.expired || node.near" class="risks">
          <em v-if="node.expired" class="risk-exp">过期 {{ node.expired }}</em>
          <em v-if="node.near" class="risk-near">临期 {{ node.near }}</em>
        </span>
      </button>
    </div>
    <ul
      v-if="node.children.length && !tree.collapsed.has(node.id)"
      :class="depth === 0 ? 'trunk' : 'children'"
    >
      <StockBranch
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
  align-items: flex-start;
  border: 1px solid #dae6e3;
  background: white;
  border-radius: 10px;
  padding: 6px;
  min-width: 176px;
  max-width: 248px;
  position: relative;
  z-index: 1;
  gap: 2px;
}
.node:hover,
.node.chosen {
  border-color: #138271;
  box-shadow: 0 0 0 2px #13827118;
}
.fold {
  min-width: 26px;
  min-height: 26px;
  padding: 4px;
  color: #19675b;
  flex: none;
  margin-top: 2px;
}
.fold svg {
  width: 14px;
  height: 14px;
}
.select {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 5px;
  padding: 4px 6px;
  text-align: left;
  color: #264744;
  min-width: 0;
}
.head-row,
.meta-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.node-name {
  font-weight: 600;
  overflow-wrap: anywhere;
}
.meta-row {
  font-size: 12px;
  color: #5a7874;
  font-weight: 400;
}
.amt {
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  color: #0b695c;
}
.node small {
  flex: none;
  background: #edf5f3;
  border-radius: 5px;
  padding: 1px 6px;
  color: #46716a;
  font-size: 12px;
  font-weight: 500;
}
.bar-track {
  display: block;
  height: 5px;
  border-radius: 99px;
  background: #e7f0ee;
  overflow: hidden;
}
.bar-fill {
  display: block;
  height: 100%;
  border-radius: 99px;
  background: #138271;
  transition: width 0.25s ease;
}
.risks {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.risks em {
  font-style: normal;
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
  font-weight: 500;
}
.risk-exp {
  background: #fdeceb;
  color: #a72f25;
}
.risk-near {
  background: #fef4e4;
  color: #9b5208;
}
.origin > .node {
  background: #106c5f;
  border-color: #0e5f54;
  margin: auto;
  width: fit-content;
  color: white;
  min-width: 224px;
  padding: 8px 10px;
}
.origin > .node button {
  color: white;
}
.origin > .node button:hover {
  background: #ffffff1f;
}
.origin > .node .node-name {
  font-size: 16px;
}
.origin > .node .meta-row,
.origin > .node .amt {
  color: #d6efe8;
}
.origin > .node small {
  background: #ffffff26;
  color: white;
}
.origin > .node .bar-track {
  background: #ffffff30;
}
.origin > .node .bar-fill {
  background: #8ce1b8;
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
  padding: 22px 8px 0;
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
  background: #eef8f5;
  border-color: #a6d6c7;
}
.branch > .node.chosen {
  border-color: #138271;
}
.branch > .node small {
  background: white;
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
  height: 36px;
}
.twig:after {
  content: "";
  position: absolute;
  left: 0;
  top: 36px;
  width: 14px;
  border-top: var(--line);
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
