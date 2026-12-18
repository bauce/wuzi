<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";

const props = defineProps<{
  modelValue: string;
  label?: string;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: string): void;
}>();

const canvasEl = ref<HTMLCanvasElement>();
const drawing = ref(false);
const hasInk = ref(false);

let ro: ResizeObserver | undefined;

function setupCanvas() {
  const c = canvasEl.value;
  if (!c) return;
  const rect = c.getBoundingClientRect();
  const w = Math.round(rect.width);
  const h = Math.round(rect.height || 132);
  if (w < 60 || h < 60) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const targetW = w * dpr;
  const targetH = h * dpr;
  if (c.width === targetW && c.height === targetH) return;

  const snapshot = hasInk.value ? c.toDataURL("image/png") : "";
  c.width = targetW;
  c.height = targetH;
  const ctx = c.getContext("2d");
  if (!ctx) return;
  ctx.scale(dpr, dpr);
  ctx.lineWidth = 2.4;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = "#0f3d39";

  if (snapshot) {
    const img = new Image();
    img.onload = () => {
      ctx.drawImage(img, 0, 0, w, h);
    };
    img.src = snapshot;
  }
}

function pos(e: PointerEvent) {
  const c = canvasEl.value!;
  const rect = c.getBoundingClientRect();
  return { x: e.clientX - rect.left, y: e.clientY - rect.top };
}

function start(e: PointerEvent) {
  const c = canvasEl.value;
  const ctx = c?.getContext("2d");
  if (!c || !ctx) return;
  c.setPointerCapture(e.pointerId);
  const { x, y } = pos(e);
  ctx.beginPath();
  ctx.moveTo(x, y);
  drawing.value = true;
}

function move(e: PointerEvent) {
  if (!drawing.value) return;
  const ctx = canvasEl.value?.getContext("2d");
  if (!ctx) return;
  const { x, y } = pos(e);
  ctx.lineTo(x, y);
  ctx.stroke();
  hasInk.value = true;
}

function end(e: PointerEvent) {
  if (!drawing.value) return;
  drawing.value = false;
  try {
    canvasEl.value?.releasePointerCapture(e.pointerId);
  } catch {
    // Ignore if already released
  }
  if (hasInk.value && canvasEl.value) {
    emit("update:modelValue", canvasEl.value.toDataURL("image/png"));
  }
}

function clear() {
  const c = canvasEl.value;
  const ctx = c?.getContext("2d");
  if (c && ctx) {
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, c.width, c.height);
    ctx.restore();
  }
  hasInk.value = false;
  emit("update:modelValue", "");
}

watch(
  () => props.modelValue,
  (v) => {
    if (!v && hasInk.value) clear();
  },
);

onMounted(() => {
  setupCanvas();
  if (canvasEl.value && typeof ResizeObserver !== "undefined") {
    ro = new ResizeObserver(() => setupCanvas());
    ro.observe(canvasEl.value);
  }
});
onBeforeUnmount(() => ro?.disconnect());
</script>

<template>
  <div class="sig-wrap">
    <div class="sig-bar">
      <span>{{ label || "请在下方框内手写签名" }}</span>
      <button type="button" class="clear-btn" @click="clear">清空重写</button>
    </div>
    <canvas
      ref="canvasEl"
      class="sig-canvas"
      :aria-label="label || '手写签名区'"
      @pointerdown="start"
      @pointermove="move"
      @pointerup="end"
      @pointercancel="end"
    />
  </div>
</template>

<style scoped>
.sig-wrap {
  border: 1px dashed #9fc9c0;
  border-radius: 10px;
  background: #fbfefd;
  padding: 8px 10px;
}
.sig-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: #547572;
  margin-bottom: 6px;
}
.clear-btn {
  padding: 3px 8px;
  font-size: 12px;
  color: #0b7a6f;
  background: #eaf6f3;
}
.sig-canvas {
  display: block;
  width: 100%;
  height: 132px;
  background: white;
  border: 1px solid #e1ecea;
  border-radius: 8px;
  touch-action: none;
  cursor: crosshair;
}
@media (pointer: coarse) {
  .sig-canvas {
    height: 172px;
  }
}
</style>
