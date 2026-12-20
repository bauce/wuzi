<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { Minus, Plus } from "@element-plus/icons-vue";

const viewport = ref<HTMLDivElement>();
const content = ref<HTMLUListElement>();
const width = ref(0);
const height = ref(0);
const available = ref(0);
const scale = ref(1);
const fit = computed(() => Math.min(1, available.value / width.value || 1));
const min = computed(() => Math.min(0.1, fit.value));
const max = 2.5;
const percent = computed(() => (scale.value * 100).toFixed(scale.value < 0.1 ? 2 : 0));

// Measure the unscaled tree only when its layout changes, including folds and searches.
let observer: ResizeObserver;
onMounted(() => {
  observer = new ResizeObserver(() => {
    available.value = viewport.value!.clientWidth;
    width.value = content.value!.offsetWidth;
    height.value = content.value!.offsetHeight;
    if (scale.value < min.value) scale.value = min.value;
  });
  observer.observe(viewport.value!);
  observer.observe(content.value!);
});
onBeforeUnmount(() => observer.disconnect());

async function zoom(target: number, event?: WheelEvent) {
  const box = viewport.value!;
  const next = Math.max(min.value, Math.min(max, target));
  if (next === scale.value) return;
  const rect = box.getBoundingClientRect();
  const x = event ? event.clientX - rect.left : box.clientWidth / 2;
  const y = event ? event.clientY - rect.top - box.clientTop : box.clientHeight / 2;
  const ratio = next / scale.value;
  const left = (box.scrollLeft + x) * ratio - x;
  const top = (box.scrollTop + y) * ratio - y;
  scale.value = next;
  await nextTick();
  box.scrollTo(left, top);
}

function wheel(event: WheelEvent) {
  if (!event.ctrlKey && !event.metaKey) return;
  event.preventDefault();
  const delta = event.deltaY * (event.deltaMode ? 16 : 1);
  zoom(scale.value * Math.exp(-Math.max(-100, Math.min(100, delta)) / 400), event);
}
</script>

<template>
  <div class="zoom" role="group" aria-label="结构图缩放">
    <span>按住 Ctrl 或 ⌘ 滚动缩放</span>
    <button type="button" aria-label="缩小结构图" :disabled="scale <= min" @click="zoom(scale / 1.25)"><Minus /></button>
    <output>{{ percent }}%</output>
    <button type="button" aria-label="放大结构图" :disabled="scale >= max" @click="zoom(scale * 1.25)"><Plus /></button>
    <button type="button" @click="zoom(fit)">适应宽度</button>
    <button type="button" @click="zoom(1)">复位</button>
  </div>
  <div ref="viewport" class="canvas" role="region" tabindex="0" aria-label="库存可视化结构" @wheel="wheel">
    <!-- Clip the unscaled layout so shrinking also shrinks both scroll ranges. -->
    <div class="bounds" :style="{ width: Math.ceil(width * scale) + 'px', height: Math.ceil(height * scale) + 'px' }">
      <ul ref="content" :style="{ minWidth: available + 'px', transform: 'scale(' + scale + ')' }">
        <slot />
      </ul>
    </div>
    <slot name="empty" />
  </div>
</template>

<style scoped>
.zoom {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  padding: 0 14px 10px;
  color: #235d56;
  font-size: 13px;
}
.zoom span {
  margin-right: auto;
  color: #637e7a;
}
.zoom button {
  color: inherit;
  padding: 8px;
  min-height: 36px;
}
.zoom output {
  min-width: 54px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.canvas {
  overflow: auto;
  overflow-anchor: none;
  max-height: 56vh;
  border-block: 1px solid #e6eeeb;
  background:
    radial-gradient(#dae6e3 0.8px, transparent 1px) 0 0/16px 16px,
    #f8fbfa;
}
.bounds {
  overflow: clip;
}
ul {
  transform-origin: top left;
  width: max-content;
  margin: 0;
  padding: 25px 12px 32px;
  list-style: none;
}
@media (max-width: 700px), (pointer: coarse) {
  .zoom span {
    display: none;
  }
  .zoom {
    justify-content: center;
    padding-inline: 4px;
  }
}
</style>
