<script setup lang="ts">
import { onBeforeUnmount, watch } from "vue";

const props = defineProps<{ open: boolean; title: string; width?: string }>();
const emit = defineEmits<{ close: [] }>();

function onKey(event: KeyboardEvent): void {
  if (event.key === "Escape" && props.open) emit("close");
}

watch(
  () => props.open,
  (value) => {
    if (value) window.addEventListener("keydown", onKey);
    else window.removeEventListener("keydown", onKey);
  },
);
onBeforeUnmount(() => window.removeEventListener("keydown", onKey));
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="neu-modal" @click.self="emit('close')">
      <div class="neu-modal__dialog neu-card" :style="{ maxWidth: width ?? '560px' }" role="dialog" aria-modal="true">
        <header class="neu-modal__header">
          <h3>{{ title }}</h3>
          <button type="button" class="neu-modal__close" aria-label="关闭" @click="emit('close')">×</button>
        </header>
        <div class="neu-modal__body"><slot /></div>
        <footer v-if="$slots.footer" class="neu-modal__footer"><slot name="footer" /></footer>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.neu-modal {
  position: fixed;
  inset: 0;
  background: rgba(224, 229, 236, 0.7);
  backdrop-filter: blur(4px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 50;
  padding: var(--spacing-24);
}

.neu-modal__dialog {
  width: 100%;
  max-height: 90vh;
  overflow: auto;
}

.neu-modal__header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.neu-modal__header h3 {
  margin: 0;
  font-size: var(--text-subheading);
  font-weight: 500;
}

.neu-modal__close {
  border: none;
  background: transparent;
  font-size: 24px;
  line-height: 1;
  cursor: pointer;
  color: var(--color-text-muted);
}

.neu-modal__body {
  margin: var(--spacing-16) 0;
}

.neu-modal__footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--spacing-8);
}
</style>
