<script setup lang="ts">
import { ref, watch } from "vue";
import { api } from "../api/client";
import type { DirectoryEntry } from "../api/types";
import NeuButton from "../ui/NeuButton.vue";
import NeuInput from "../ui/NeuInput.vue";
import NeuModal from "../ui/NeuModal.vue";

const props = defineProps<{ open: boolean; mode: "dir" | "files"; title?: string }>();
const emit = defineEmits<{ close: []; select: [value: string[]] }>();
const roots = ref<string[]>([]);
const home = ref("");
const current = ref("");
const address = ref("");
const entries = ref<DirectoryEntry[]>([]);
const parent = ref("");
const selected = ref<string[]>([]);
const error = ref("");

async function load(path: string): Promise<void> {
  error.value = "";
  try {
    const body = await api<{ path: string; parent: string; entries: DirectoryEntry[] }>(
      `/api/paths/list?path=${encodeURIComponent(path)}`,
    );
    current.value = body.path;
    address.value = body.path;
    parent.value = body.parent;
    entries.value = body.entries;
    selected.value = [];
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err);
  }
}

watch(
  () => props.open,
  async (open) => {
    if (!open) return;
    try {
      const info = await api<{ roots: string[]; home: string }>("/api/paths/roots");
      roots.value = info.roots;
      home.value = info.home;
      await load(current.value || info.home);
    } catch (err) {
      error.value = err instanceof Error ? err.message : String(err);
    }
  },
);

function choose(entry: DirectoryEntry): void {
  if (entry.is_dir) void load(entry.path);
  else if (props.mode === "files") selected.value = [entry.path];
}

function confirm(): void {
  if (props.mode === "dir") emit("select", [current.value]);
  else emit("select", selected.value.length ? selected.value : []);
  emit("close");
}
</script>

<template>
  <NeuModal :open="open" :title="title ?? (mode === 'dir' ? '选择服务器目录' : '选择图像文件')" width="760px" @close="emit('close')">
    <div class="picker">
      <div class="picker__roots">
        <NeuButton v-for="root in roots" :key="root" size="sm" @click="load(root)">{{ root }}</NeuButton>
        <NeuButton size="sm" @click="load(home)">主目录</NeuButton>
      </div>
      <form class="picker__address" @submit.prevent="load(address)">
        <NeuInput v-model="address" placeholder="输入绝对路径后回车" />
      </form>
      <div class="picker__list neu-inset" data-testid="path-entries">
        <div v-if="error" class="picker__error">{{ error }}</div>
        <div v-if="parent && parent !== current" class="picker__entry" @click="load(parent)">↩ ..</div>
        <div
          v-for="entry in entries"
          :key="entry.path"
          class="picker__entry"
          :class="{ 'is-image': entry.is_image, 'is-selected': selected.includes(entry.path) }"
          @dblclick="choose(entry)"
          @click="entry.is_dir ? load(entry.path) : (selected = [entry.path])"
        >
          <span>{{ entry.is_dir ? "📁" : entry.is_image ? "🖼" : "📄" }}</span>
          <span class="picker__name">{{ entry.name }}</span>
        </div>
        <div v-if="!entries.length && !error" class="picker__empty">空目录</div>
      </div>
    </div>
    <template #footer>
      <span class="picker__current" data-testid="picker-current">{{ current }}</span>
      <NeuButton variant="primary" :disabled="mode === 'files' && !selected.length" @click="confirm">
        {{ mode === "dir" ? "选择此目录" : `选择 ${selected.length} 个文件` }}
      </NeuButton>
    </template>
  </NeuModal>
</template>

<style scoped>
.picker {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-8);
}

.picker__roots {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.picker__list {
  height: 320px;
  overflow: auto;
  padding: 8px;
}

.picker__entry {
  display: flex;
  gap: 8px;
  padding: 6px 10px;
  border-radius: 8px;
  cursor: pointer;
}

.picker__entry:hover {
  box-shadow: var(--shadow-inset-soft);
}

.picker__entry.is-selected {
  box-shadow: var(--shadow-inset);
}

.picker__entry.is-image .picker__name::after {
  content: " 图像";
  font-size: 11px;
  color: var(--color-mint);
}

.picker__error,
.picker__empty {
  color: var(--color-coral);
  padding: 8px;
}

.picker__current {
  flex: 1;
  color: var(--color-text-muted);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>

