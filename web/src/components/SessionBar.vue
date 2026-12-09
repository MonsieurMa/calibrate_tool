<script setup lang="ts">
import { computed, ref } from "vue";
import type { SessionInfo } from "../api/types";
import { useSessionStore } from "../stores/session";
import NeuButton from "../ui/NeuButton.vue";
import NeuInput from "../ui/NeuInput.vue";
import NeuModal from "../ui/NeuModal.vue";
import { formatLocalTime } from "../utils/datetime";

const store = useSessionStore();
const historyOpen = ref(false);
const renaming = ref<SessionInfo | null>(null);
const title = ref("");
const message = ref("");

const title_ = computed(() => store.current?.title ?? "未选择会话");

async function createSession(): Promise<void> {
  try {
    await store.create();
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err);
  }
}

async function confirmRename(): Promise<void> {
  if (!renaming.value) return;
  try {
    await store.rename(renaming.value.id, title.value.trim());
    renaming.value = null;
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err);
  }
}

async function remove(session: SessionInfo): Promise<void> {
  if (!window.confirm(`删除会话「${session.title}」？其图像与结果会一并删除，不可恢复。`)) return;
  try {
    await store.remove(session.id);
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err);
  }
}
</script>

<template>
  <div class="session-bar">
    <NeuButton size="sm" data-testid="new-session" @click="createSession">新建会话</NeuButton>
    <NeuButton size="sm" data-testid="history-sessions" @click="historyOpen = true">历史会话</NeuButton>
    <span class="session-bar__title" data-testid="session-title">{{ title_ }}</span>
    <span v-if="store.current?.is_sample" class="neu-badge">示例</span>
    <span v-if="message" class="session-bar__message">{{ message }}</span>
    <NeuModal :open="historyOpen" title="历史会话" width="720px" @close="historyOpen = false">
      <table class="neu-table">
        <thead>
          <tr><th>名称</th><th>最近使用</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="item in store.items" :key="item.id" :class="{ 'is-selected': item.id === store.currentId }">
            <td>
              {{ item.title }}
              <span v-if="item.is_sample" class="neu-badge">示例</span>
            </td>
            <td :title="`最近使用（UTC）：${item.updated_at}`">{{ formatLocalTime(item.updated_at) }}</td>
            <td class="session-bar__actions">
              <NeuButton size="sm" @click="store.open(item.id).then(() => (historyOpen = false))">打开</NeuButton>
              <NeuButton size="sm" @click="((renaming = item), (title = item.title))">改名</NeuButton>
              <NeuButton size="sm" variant="danger" @click="remove(item)">删除</NeuButton>
            </td>
          </tr>
          <tr v-if="!store.items.length"><td colspan="3" class="session-bar__empty">还没有会话，点“新建会话”开始。</td></tr>
        </tbody>
      </table>
    </NeuModal>
    <NeuModal :open="renaming !== null" title="重命名会话" width="420px" @close="renaming = null">
      <NeuInput v-model="title" label="会话名称" @keyup.enter="confirmRename" />
      <template #footer>
        <NeuButton variant="primary" @click="confirmRename">保存</NeuButton>
      </template>
    </NeuModal>
  </div>
</template>

<style scoped>
.session-bar {
  display: flex;
  align-items: center;
  gap: var(--spacing-8);
  flex-wrap: wrap;
}

.session-bar__title {
  font-weight: 500;
  padding: 0 var(--spacing-8);
}

.session-bar__message {
  color: var(--color-coral);
  font-size: var(--text-body);
}

.session-bar__actions {
  display: flex;
  gap: 6px;
  justify-content: flex-end;
}

.session-bar__empty {
  color: var(--color-text-muted);
  text-align: center;
}
</style>
