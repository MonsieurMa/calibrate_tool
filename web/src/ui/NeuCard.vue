<script setup lang="ts">
defineProps<{ title?: string; subtitle?: string }>();
</script>

<template>
  <section class="neu-card">
    <header v-if="title || $slots.actions" class="neu-card__header">
      <div>
        <h3 v-if="title" class="neu-card__title">{{ title }}</h3>
        <p v-if="subtitle" class="neu-card__subtitle">{{ subtitle }}</p>
      </div>
      <div class="neu-card__actions"><slot name="actions" /></div>
    </header>
    <slot />
    <footer v-if="$slots.footer" class="neu-card__footer"><slot name="footer" /></footer>
  </section>
</template>

<style scoped>
.neu-card {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
}

.neu-card__header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--spacing-16);
}

.neu-card__title {
  margin: 0;
  font-size: var(--text-subheading);
  font-weight: 500;
  line-height: 1.4;
}

.neu-card__subtitle {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-body);
}

.neu-card__actions {
  display: flex;
  gap: var(--spacing-8);
  flex-wrap: wrap;
}

.neu-card__footer {
  display: flex;
  gap: var(--spacing-8);
  flex-wrap: wrap;
}
</style>
