<script setup lang="ts">
withDefaults(defineProps<{ modelValue?: string; rows?: number; placeholder?: string; label?: string; disabled?: boolean }>(), {
  modelValue: "",
  rows: 6,
  placeholder: "",
  label: "",
  disabled: false,
});

const emit = defineEmits<{ "update:modelValue": [value: string] }>();
</script>

<template>
  <label class="neu-field">
    <span v-if="label" class="neu-label">{{ label }}</span>
    <textarea
      class="neu-inset neu-textarea"
 :value="modelValue"
      :rows="rows"
      :placeholder="placeholder"
      :disabled="disabled"
      spellcheck="false"
      @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)"
    />
  </label>
</template>

<style scoped>
.neu-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.neu-textarea {
  resize: vertical;
  font-family: ui-monospace, Consolas, "Courier New", monospace;
  font-size: 13px;
  line-height: 1.5;
}
</style>
