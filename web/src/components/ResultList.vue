<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { api } from "../api/client";
import type { ResultMeta } from "../api/types";
import NeuButton from "../ui/NeuButton.vue";
import NeuCard from "../ui/NeuCard.vue";
import { formatLocalTime } from "../utils/datetime";

const props = defineProps<{ sessionId: string; module: string; selected: string | null; refreshKey: number }>();
const emit = defineEmits<{ select: [meta: ResultMeta | null]; changed: [] }>();
const items = ref<ResultMeta[]>([]);

async function refresh(): Promise<void> {
  items.value = await api<ResultMeta[]>(`/api/sessions/${props.sessionId}/results?module=${props.module}`);
  if (props.selected && !items.value.some((item) => item.id === props.selected)) emit("select", null);
}

onMounted(refresh);
watch(() => props.refreshKey, refresh);

function summary(item: ResultMeta): string {
  const parts = item.summary.calibration_type === "hand_eye" ? ["AX=XB 残差见计算过程"] : [`RMS ${item.summary.rms.toFixed(3)}`];
  if (item.summary.distortion_model) parts.push(item.summary.distortion_model);
  if (item.summary.undistorted !== undefined) parts.push(item.summary.undistorted ? "已去畸变" : "原始图像点");
  if (item.summary.intrinsics_mode) parts.push(`内参 ${item.summary.intrinsics_mode}`);
  if (item.summary.sample_count) parts.push(`${item.summary.sample_count} 样本`);
  if (item.summary.pair_count) parts.push(`${item.summary.pair_count} 对`);
  return parts.join(" · ");
}

async function remove(item: ResultMeta): Promise<void> {
  if (!window.confirm(`删除结果「${item.title}」？`)) return;
  await api(`/api/sessions/${props.sessionId}/results/${item.id}`, { method: "DELETE" });
  if (props.selected === item.id) emit("select", null);
  await refresh();
  emit("changed");
}
</script>

<template>
  <NeuCard
    title="标定结果 Calibration Results"
    subtitle="结果 YAML/JSON 与会话一起保存，可被其他模块引用 · Result YAML/JSON is saved with the session and can be referenced by other modules"
  >
    <p v-if="!items.length" class="result-list__empty">还没有结果。</p>
    <ul v-else class="result-list" data-testid="result-list">
      <li
        v-for="item in items"
        :key="item.id"
        class="result-list__item"
        :class="{ 'is-selected': item.id === selected }"
        @click="emit('select', item.id === selected ? null : item)"
      >
        <div class="result-list__main">
          <strong>{{ item.title }}</strong>
          <span class="result-list__summary">{{ summary(item) }}</span>
          <span class="result-list__time" :title="`创建时间（UTC）：${item.created_at}`">
            创建 {{ formatLocalTime(item.created_at) }}
          </span>
        </div>
        <NeuButton size="sm" variant="danger" @click.stop="remove(item)">删除</NeuButton>
      </li>
    </ul>
    <slot name="values" />
  </NeuCard>
</template>

<style scoped>
.result-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--spacing-8);
}

.result-list__item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--spacing-8);
  padding: 10px 14px;
  border-radius: var(--radius-buttons);
  cursor: pointer;
  transition: box-shadow 200ms;
}

.result-list__item:hover {
  box-shadow: var(--shadow-inset-soft);
}

.result-list__item.is-selected {
  box-shadow: var(--shadow-inset);
}

.result-list__main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.result-list__summary,
.result-list__time,
.result-list__empty {
  color: var(--color-text-muted);
  font-size: var(--text-label);
}

.result-list__empty {
  margin: 0;
}
</style>
