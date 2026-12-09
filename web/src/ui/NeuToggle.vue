<script setup lang="ts">
defineProps<{ modelValue: boolean; label?: string; disabled?: boolean }>();
const emit = defineEmits<{ "update:modelValue": [value: boolean] }>();
</script>

<template>
  <label class="neu-toggle-field" :class="{ 'is-disabled': disabled }">
    <button
      type="button"
      class="neu-toggle"
      :class="{ 'is-on': modelValue }"
      :disabled="disabled"
      role="switch"
      :aria-checked="modelValue"
      @click="emit('update:modelValue', !modelValue)"
    ></button>
    <span v-if="label">{{ label }}</span>
  </label>
</template>

<style scoped>
.neu-toggle-field {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
}

.neu-toggle-field.is-disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
