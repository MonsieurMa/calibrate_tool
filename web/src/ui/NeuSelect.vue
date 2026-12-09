<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue?: string;
    options: { value: string; label: string }[];
    label?: string;
    disabled?: boolean;
  }>(),
  { modelValue: "", label: "", disabled: false },
);

const emit = defineEmits<{ "update:modelValue": [value: string] }>();
</script>

<template>
  <label class="neu-field">
    <span v-if="label" class="neu-label">{{ label }}</span>
    <select
      class="neu-inset"
      :value="modelValue"
      :disabled="disabled"
      @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
    >
      <option v-for="option in options" :key="option.value" :value="option.value">{{ option.label }}</option>
    </select>
  </label>
</template>

<style scoped>
.neu-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
</style>
