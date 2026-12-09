<script setup lang="ts">
defineProps<{ modelValue: string; tabs: { id: string; label: string }[] }>();
const emit = defineEmits<{ "update:modelValue": [value: string] }>();
</script>

<template>
  <div class="neu-tabs" role="tablist">
    <button
      v-for="tab in tabs"
      :key="tab.id"
      type="button"
      role="tab"
      class="neu-tabs__tab"
      :class="{ 'is-active': tab.id === modelValue }"
      :aria-selected="tab.id === modelValue"
      @click="emit('update:modelValue', tab.id)"
    >
      {{ tab.label }}
    </button>
  </div>
</template>

<style scoped>
.neu-tabs {
  display: inline-flex;
  gap: 4px;
  padding: 4px;
  border-radius: var(--radius-buttons);
  box-shadow: var(--shadow-inset-soft);
}

.neu-tabs__tab {
  border: none;
  background: transparent;
  padding: 8px 16px;
  border-radius: 8px;
  cursor: pointer;
  color: var(--color-text-muted);
  font-weight: 500;
  transition: box-shadow 200ms, color 200ms;
}

.neu-tabs__tab.is-active {
  color: var(--color-blurple);
  box-shadow: 4px 4px 8px var(--color-shadow-grey), -4px -4px 8px var(--color-highlight);
}
</style>

