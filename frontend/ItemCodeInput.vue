<script setup lang="ts">
import { ref, watch } from "vue";

const props = defineProps<{
  api: (path: string) => Promise<any>;
  categoryId?: number;
  busy: boolean;
}>();

// Only typed values enter the form. A preview never reserves a code.
const code = defineModel<string>();
const preview = ref("");
let requestId = 0;

async function refresh() {
  const id = ++requestId;
  preview.value = "";
  if (code.value || !props.categoryId) return;
  try {
    const result = await props.api(`items/next-code?category_id=${props.categoryId}`);
    if (id === requestId) preview.value = result?.code || "";
  } catch {
    // Saving with an empty code still allocates it in the write transaction.
    if (id === requestId) preview.value = "";
  }
}

watch([() => props.categoryId, () => !!code.value], refresh, { immediate: true });

function useAutomaticCode() {
  if (code.value) code.value = "";
  else void refresh();
}
</script>

<template>
  <label>
    物资编码
    <div class="input-with-btn">
      <input
        v-model="code"
        maxlength="80"
        :placeholder="preview ? `预览 ${preview}，保存时确定` : '留空保存时自动生成'"
        autocorrect="off"
        autocapitalize="none"
        spellcheck="false"
      />
      <button type="button" class="gen-btn" :disabled="busy" @click="useAutomaticCode">
        {{ code ? "改为自动" : "刷新预览" }}
      </button>
    </div>
  </label>
</template>
