<script setup lang="ts">
import { computed } from "vue";
import type { BoardConfig } from "../api/types";
import NeuInput from "../ui/NeuInput.vue";
import NeuSelect from "../ui/NeuSelect.vue";

const props = defineProps<{ modelValue: BoardConfig }>();
const emit = defineEmits<{ "update:modelValue": [value: BoardConfig] }>();

const KINDS = [
  { value: "chessboard", label: "棋盘格" },
  { value: "circles", label: "圆点标定板" },
  { value: "charuco", label: "ChArUco" },
];
const DICTIONARIES = [
  "DICT_4X4_50",
  "DICT_4X4_100",
  "DICT_4X4_250",
  "DICT_4X4_1000",
  "DICT_5X5_50",
  "DICT_5X5_100",
  "DICT_5X5_250",
  "DICT_5X5_1000",
  "DICT_6X6_50",
  "DICT_6X6_100",
  "DICT_6X6_250",
  "DICT_6X6_1000",
  "DICT_7X7_50",
  "DICT_7X7_100",
  "DICT_7X7_250",
  "DICT_7X7_1000",
].map((item) => ({ value: item, label: item }));
const COLORS = [
  { value: "black", label: "黑" },
  { value: "white", label: "白" },
];

const board = computed(() => props.modelValue);
const isCharuco = computed(() => board.value.kind === "charuco");
const isCircles = computed(() => board.value.kind === "circles");
const oddRowsWarning = computed(
  () => isCircles.value && board.value.asymmetric && board.value.rows % 2 === 0,
);

function patch(partial: Partial<BoardConfig>): void {
  emit("update:modelValue", { ...board.value, ...partial });
}

function numberFrom(value: string, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}
</script>

<template>
  <div class="board-editor">
    <div class="board-editor__row">
      <NeuSelect :model-value="board.kind" :options="KINDS" label="标定板类型" @update:model-value="patch({ kind: $event as BoardConfig['kind'] })" />
      <NeuInput :model-value="board.rows" type="number" label="行" :min="1" @update:model-value="patch({ rows: Math.max(1, Math.round(numberFrom($event, board.rows))) })" />
      <NeuInput :model-value="board.cols" type="number" label="列" :min="1" @update:model-value="patch({ cols: Math.max(1, Math.round(numberFrom($event, board.cols))) })" />
      <NeuInput :model-value="board.square_size_mm" type="number" label="间距 (mm)" :min="0.001" :step="0.1" @update:model-value="patch({ square_size_mm: numberFrom($event, board.square_size_mm) })" />
      <slot name="compact-extra" />
    </div>
    <div v-if="isCharuco" class="board-editor__row">
      <NeuInput :model-value="board.marker_size_mm" type="number" label="码边长 (mm)" :min="0.001" :step="0.1" @update:model-value="patch({ marker_size_mm: numberFrom($event, board.marker_size_mm) })" />
      <NeuSelect :model-value="board.dictionary" :options="DICTIONARIES" label="字典" @update:model-value="patch({ dictionary: $event })" />
      <NeuInput :model-value="board.charuco_min_marker_id" type="number" label="最小 marker ID" :min="0" @update:model-value="patch({ charuco_min_marker_id: Math.max(0, Math.round(numberFrom($event, board.charuco_min_marker_id))) })" />
      <NeuSelect :model-value="board.charuco_origin_black ? 'black' : 'white'" :options="COLORS" label="起始格颜色" @update:model-value="patch({ charuco_origin_black: $event === 'black' })" />
      <NeuInput :model-value="board.charuco_min_markers" type="number" label="最少 marker" :min="1" @update:model-value="patch({ charuco_min_markers: Math.max(1, Math.round(numberFrom($event, board.charuco_min_markers))) })" />
      <NeuInput :model-value="board.charuco_min_corners" type="number" label="最少角点" :min="4" @update:model-value="patch({ charuco_min_corners: Math.max(4, Math.round(numberFrom($event, board.charuco_min_corners))) })" />
    </div>
    <div v-if="isCircles" class="board-editor__row">
      <NeuSelect :model-value="board.circle_black ? 'black' : 'white'" :options="COLORS" label="圆点颜色" @update:model-value="patch({ circle_black: $event === 'black' })" />
      <NeuSelect
        :model-value="board.asymmetric ? 'asymmetric' : 'symmetric'"
        :options="[
          { value: 'symmetric', label: '对称圆点' },
          { value: 'asymmetric', label: '非对称圆点' },
        ]"
        label="圆点排布"
        @update:model-value="patch({ asymmetric: $event === 'asymmetric' })"
      />
      <span v-if="oddRowsWarning" class="board-editor__warning">非对称圆点标定板需要奇数行：偶数行时首末行错位，OpenCV 无法闭合网格。</span>
    </div>
    <p v-if="isCharuco" class="board-editor__hint">ChArUco 支持局部遮挡：只要求足够数量的可见 marker 与角点，不要求完整边界。</p>
  </div>
</template>

<style scoped>
.board-editor {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-8);
}

.board-editor__row {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 6px;
  align-items: end;
}

.board-editor__row :deep(.neu-inset) {
  padding: 6px 8px;
}

.board-editor__warning {
  color: var(--color-coral);
  align-self: center;
}

.board-editor__hint {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-label);
}
</style>
