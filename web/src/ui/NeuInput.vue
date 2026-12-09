<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue?: string | number;
    type?: string;
    placeholder?: string;
    min?: number;
    max?: number;
    step?: number | string;
    disabled?: boolean;
    label?: string;
  }>(),
  { modelValue: "", type: "text", placeholder: "", disabled: false, label: "" },
);

const emit = defineEmits<{ "update:modelValue": [value: string] }>();

function onInput(event: Event): void {
  emit("update:modelValue", (event.target as HTMLInputElement).value);
}
</script>

<template>
  <label class="neu-field">
    <span v-if="label" class="neu-label">{{ label }}</span>
    <input
      class="neu-inset"
      :value="modelValue"
      :type="type"
      :placeholder="placeholder"
      :min="min"
      :max="max"
      :step="step"
      :disabled="disabled"
      @input="onInput"
    />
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
