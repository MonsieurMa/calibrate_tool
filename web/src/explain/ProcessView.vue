<script setup lang="ts">
import { computed } from "vue";
import katex from "katex";
import "katex/dist/katex.min.css";
import type { Process } from "../api/types";

const props = defineProps<{ process: Process | null; emptyText?: string }>();

function latex(formula: string): string {
  if (!formula) return "";
  try {
    return katex.renderToString(formula, { throwOnError: false, displayMode: true });
  } catch {
    return formula;
  }
}

function formatValue(value: unknown): string {
  if (Array.isArray(value)) return JSON.stringify(value);
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toPrecision(6);
  return String(value);
}

const steps = computed(() => props.process?.steps ?? []);
</script>

<template>
  <div class="process">
    <p v-if="!steps.length" class="process__empty">{{ emptyText ?? "选择一个标定结果后，这里显示每一步的中间量。" }}</p>
    <details v-for="(step, index) in steps" :key="step.id" class="process__step" :open="index < 2">
      <summary>
        <span class="process__index">{{ index + 1 }}</span>
        <span class="process__title">{{ step.title }}</span>
      </summary>
      <div class="process__body">
        <p class="process__text">{{ step.text }}</p>
        <div v-if="step.formula" class="process__formula" data-testid="formula" v-html="latex(step.formula)" />
        <div v-for="matrix in step.matrices.slice(0, 6)" :key="matrix.name" class="process__matrix">
          <span class="neu-label">{{ matrix.name }}<template v-if="matrix.note"> · {{ matrix.note }}</template></span>
          <table class="process__matrix-table">
            <tbody>
              <tr v-for="(row, r) in matrix.values" :key="r">
                <td v-for="(cell, c) in row" :key="c">{{ Number(cell).toPrecision(6) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <dl v-if="Object.keys(step.values).length" class="process__values">
          <template v-for="(value, key) in step.values" :key="key">
            <dt>{{ key }}</dt>
            <dd :class="{ 'is-long': formatValue(value).length > 60 }">{{ formatValue(value) }}</dd>
          </template>
        </dl>
      </div>
    </details>
  </div>
</template>

<style scoped>
.process {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-8);
}

.process__empty {
  color: var(--color-text-muted);
  margin: 0;
}

.process__step {
  border-radius: var(--radius-inputs);
  box-shadow: var(--shadow-raised);
  padding: 12px 16px;
  background: var(--color-base);
}

.process__step[open] {
  box-shadow: var(--shadow-inset-soft);
}

.process__step summary {
  cursor: pointer;
  display: flex;
  gap: 10px;
  align-items: baseline;
  font-weight: 500;
}

.process__index {
  color: var(--color-blurple);
  font-variant-numeric: tabular-nums;
}

.process__body {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-8);
  margin-top: var(--spacing-8);
}

.process__text {
  margin: 0;
  color: var(--color-text);
}

.process__formula {
  padding: 8px 12px;
  border-radius: 8px;
  overflow-x: auto;
  color: var(--color-text);
}

.process__matrix {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.process__matrix-table {
  border-collapse: collapse;
  font-variant-numeric: tabular-nums;
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
}

.process__matrix-table td {
  padding: 2px 10px;
  text-align: right;
}

.process__values {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 4px 12px;
  margin: 0;
  font-size: var(--text-body);
}

.process__values dt {
  color: var(--color-text-muted);
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
}

.process__values dd {
  margin: 0;
  font-variant-numeric: tabular-nums;
}

.process__values dd.is-long {
  max-height: 120px;
  overflow: auto;
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
}
</style>

