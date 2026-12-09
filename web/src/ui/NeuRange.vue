<script setup lang="ts">
defineProps<{ modelValue: number; min: number; max: number; step?: number; label?: string; unit?: string }>();
const emit = defineEmits<{ "update:modelValue": [value: number] }>();
</script>

<template>
  <label class="neu-range-field">
    <span class="neu-range-field__label">
      <span class="neu-label">{{ label }}</span>
      <span class="neu-range-field__value">{{ Number(modelValue).toFixed(step && step < 1 ? 2 : 0) }}{{ unit ?? "" }}</span>
    </span>
    <input
      class="neu-range"
      type="range"
      :min="min"
      :max="max"
      :step="step ?? 1"
      :value="modelValue"
      @input="emit('update:modelValue', Number(($event.target as HTMLInputElement).value))"
    />
  </label>
</template>

<style scoped>
.neu-range-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.neu-range-field__label {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}

.neu-range-field__value {
  font-variant-numeric: tabular-nums;
  color: var(--color-blurple);
  font-weight: 500;
}
</style>
