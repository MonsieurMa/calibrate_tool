<script setup lang="ts">
withDefaults(
  defineProps<{
    variant?: "default" | "primary" | "danger";
    size?: "sm" | "md";
    disabled?: boolean;
    loading?: boolean;
    type?: "button" | "submit";
  }>(),
  { variant: "default", size: "md", disabled: false, loading: false, type: "button" },
);
</script>

<template>
  <button
    :type="type"
    class="neu-btn neu-raised"
    :class="[`is-${variant}`, `is-${size}`, { 'is-loading': loading }]"
    :disabled="disabled || loading"
  >
    <span v-if="loading" class="neu-btn__spinner" aria-hidden="true"></span>
    <slot />
  </button>
</template>

<style scoped>
.neu-btn {
  padding: 10px 20px;
  font-size: 14px;
  font-weight: 500;
  color: var(--color-text);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  line-height: 1.2;
}

.neu-btn.is-sm {
  padding: 6px 14px;
  font-size: 12px;
}

.neu-btn.is-primary {
  color: #fff;
  background: var(--color-blurple);
  box-shadow: 6px 6px 12px var(--color-shadow-grey), -6px -6px 12px var(--color-highlight);
}

.neu-btn.is-danger {
  color: #fff;
  background: var(--color-coral);
}

.neu-btn__spinner {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 2px solid currentColor;
  border-top-color: transparent;
  animation: neu-spin 700ms linear infinite;
}

@keyframes neu-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
