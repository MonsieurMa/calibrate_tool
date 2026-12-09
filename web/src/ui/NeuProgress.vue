<script setup lang="ts">
defineProps<{ value: number; label?: string }>();
</script>

<template>
  <div class="neu-progress" role="progressbar" :aria-valuenow="Math.round(value * 100)" aria-valuemin="0" aria-valuemax="100">
    <div class="neu-progress__track"><div class="neu-progress__bar" :style="{ width: `${Math.round(value * 100)}%` }"></div></div>
    <span v-if="label" class="neu-progress__label">{{ label }}</span>
  </div>
</template>

<style scoped>
.neu-progress {
  display: flex;
  align-items: center;
  gap: 12px;
}

.neu-progress__track {
  flex: 1;
  height: 12px;
  border-radius: var(--radius-pills);
  box-shadow: var(--shadow-inset-soft);
  overflow: hidden;
}

.neu-progress__bar {
  height: 100%;
  background: var(--color-blurple);
  border-radius: var(--radius-pills);
  transition: width 200ms ease-out;
}

.neu-progress__label {
  font-size: var(--text-label);
  color: var(--color-text-muted);
  white-space: nowrap;
}
</style>
