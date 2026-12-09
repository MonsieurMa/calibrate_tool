<script setup lang="ts">
import { ref } from "vue";

const props = defineProps<{ percent: number }>();
const emit = defineEmits<{ "update:percent": [value: number] }>();
const container = ref<HTMLElement | null>(null);
let dragging = false;

function startDrag(event: MouseEvent): void {
  dragging = true;
  event.preventDefault();
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", stopDrag);
}

function onMove(event: MouseEvent): void {
  if (!dragging || !container.value) return;
  const rect = container.value.getBoundingClientRect();
  emit("update:percent", ((event.clientX - rect.left) / rect.width) * 100);
}

function stopDrag(): void {
  dragging = false;
  window.removeEventListener("mousemove", onMove);
  window.removeEventListener("mouseup", stopDrag);
}
</script>

<template>
  <div ref="container" class="split">
    <div class="split__left" :style="{ width: props.percent + '%' }">
      <slot name="left" />
    </div>
    <div class="split__handle" role="separator" aria-orientation="vertical" title="拖动调整左右比例" @mousedown="startDrag"></div>
    <div class="split__right">
      <slot name="right" />
    </div>
  </div>
</template>

<style scoped>
.split {
  display: flex;
  height: 100%;
  min-height: 0;
}

.split__left {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
  padding: var(--spacing-16);
  overflow: auto;
}

.split__handle {
  width: 10px;
  cursor: col-resize;
  flex: none;
  position: relative;
}

.split__handle::after {
  content: "";
  position: absolute;
  top: 50%;
  left: 3px;
  width: 4px;
  height: 48px;
  transform: translateY(-50%);
  border-radius: var(--radius-pills);
  background: var(--color-shadow-grey);
  opacity: 0.6;
}

.split__right {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
  padding: var(--spacing-16);
  overflow: auto;
}
</style>
