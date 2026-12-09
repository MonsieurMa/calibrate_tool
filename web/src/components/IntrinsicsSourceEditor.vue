<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api } from "../api/client";
import type { IntrinsicsSource, ResultMeta } from "../api/types";
import NeuSelect from "../ui/NeuSelect.vue";
import NeuTextarea from "../ui/NeuTextarea.vue";

const props = defineProps<{ modelValue: IntrinsicsSource; sessionId: string; label?: string }>();
const emit = defineEmits<{ "update:modelValue": [value: IntrinsicsSource] }>();
const results = ref<ResultMeta[]>([]);

const KINDS = [
  { value: "none", label: "不使用内参" },
  { value: "result", label: "引用张氏标定结果" },
  { value: "manual", label: "手动输入内参" },
];
const resultOptions = computed(() => [
  { value: "", label: results.value.length ? "请选择结果" : "暂无张氏结果" },
  ...results.value.map((item) => ({ value: item.id, label: `${item.title} · RMS ${item.summary.rms.toFixed(3)} · ${item.created_at.slice(5, 16)}` })),
]);

onMounted(async () => {
  results.value = await api<ResultMeta[]>(`/api/sessions/${props.sessionId}/results?module=mono`);
});

function patch(partial: Partial<IntrinsicsSource>): void {
  emit("update:modelValue", { ...props.modelValue, ...partial });
}
</script>

<template>
  <div class="intrinsics">
    <NeuSelect :model-value="modelValue.kind" :options="KINDS" :label="label ?? '内参来源'" @update:model-value="patch({ kind: $event as IntrinsicsSource['kind'], result_id: $event === 'result' ? modelValue.result_id : null })" />
    <NeuSelect
      v-if="modelValue.kind === 'result'"
      :model-value="modelValue.result_id ?? ''"
      :options="resultOptions"
      label="选择本会话的张氏结果"
      @update:model-value="patch({ result_id: $event || null })"
    />
    <NeuTextarea
      v-if="modelValue.kind === 'manual'"
      :model-value="modelValue.text"
      :rows="4"
      label="粘贴内参：3×3 矩阵（行主序），其后可选 4/5/8 个畸变系数"
      placeholder="1216 0 640 0 1216 480 0 0 1 -0.25 0.08 0.0005 -0.0003 0"
      @update:model-value="patch({ text: $event })"
    />
    <p v-if="modelValue.kind === 'result'" class="intrinsics__hint">引用的是结果里的 K 和畸变系数（畸变模型参数），不会对输入角点做去畸变。</p>
    <p v-else-if="modelValue.kind === 'manual'" class="intrinsics__hint">示例数据相机的真值：fx = fy = 1216，cx = 640，cy = 480，畸变 (−0.25, 0.08, 0.0005, −0.0003, 0)。</p>
  </div>
</template>

<style scoped>
.intrinsics {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-8);
}

.intrinsics__hint {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-label);
}
</style>
