<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import CameraPanel from "./camera/CameraPanel.vue";
import Onboarding from "./components/Onboarding.vue";
import SessionBar from "./components/SessionBar.vue";
import SplitPane from "./components/SplitPane.vue";
import UserMenu from "./components/UserMenu.vue";
import ModuleHost from "./modules/ModuleHost.vue";
import ExplainerPanel from "./explain/ExplainerPanel.vue";
import { MODULES, useWorkspaceStore } from "./stores/workspace";
import { useSessionStore } from "./stores/session";
import { useUserStore } from "./stores/user";
import NeuButton from "./ui/NeuButton.vue";
import NeuTabs from "./ui/NeuTabs.vue";

const workspace = useWorkspaceStore();
const sessions = useSessionStore();
const user = useUserStore();
const onboarding = ref(false);

const tabs = computed(() => MODULES.map((item) => ({ id: item.id, label: item.title })));

onMounted(async () => {
  await user.initialize();
  if (user.user && !localStorage.getItem("calibrate-tool.onboarded")) onboarding.value = true;
  if (user.user) await sessions.initialize();
});
</script>

<template>
  <div class="app">
    <header class="app__header">
      <h1 class="app__title">机器视觉标定工具</h1>
      <SessionBar v-if="user.user" />
      <span class="app__spacer"></span>
      <span v-if="sessions.error" class="app__error">{{ sessions.error }}</span>
      <span v-if="user.error" class="app__error">{{ user.error }}</span>
      <UserMenu v-if="user.user" />
    </header>
    <main class="app__main">
      <p v-if="!user.ready" class="app__loading">正在连接服务…</p>
      <template v-else-if="user.user && sessions.current">
        <SplitPane v-if="!workspace.rightCollapsed" :percent="workspace.leftPercent" @update:percent="workspace.setSplit($event)">
          <template #left>
            <CameraPanel />
            <nav class="app__tabs">
              <NeuTabs :model-value="workspace.activeModule" :tabs="tabs" @update:model-value="workspace.selectModule($event)" />
            </nav>
            <ModuleHost :module="workspace.activeModule" />
          </template>
          <template #right>
            <div class="app__right-bar">
              <NeuButton size="sm" data-testid="collapse-right" @click="workspace.rightCollapsed = true">收起 »</NeuButton>
            </div>
            <ExplainerPanel :module="workspace.activeModule" />
          </template>
        </SplitPane>
        <div v-else class="app__collapsed">
          <div class="app__collapsed-left">
            <CameraPanel />
            <nav class="app__tabs">
              <NeuTabs :model-value="workspace.activeModule" :tabs="tabs" @update:model-value="workspace.selectModule($event)" />
              <NeuButton size="sm" data-testid="expand-right" @click="workspace.rightCollapsed = false">« 标定原理解析</NeuButton>
            </nav>
            <ModuleHost :module="workspace.activeModule" />
          </div>
        </div>
      </template>
      <p v-else-if="user.ready" class="app__loading">无法连接服务：{{ user.error || "未知错误" }}</p>
    </main>
    <Onboarding :open="onboarding" @done="onboarding = false" />
  </div>
</template>

<style scoped>
.app {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.app__header {
  display: flex;
  align-items: center;
  gap: var(--spacing-16);
  padding: var(--spacing-16) var(--spacing-24);
  flex-wrap: wrap;
}

.app__title {
  margin: 0;
  font-size: var(--text-subheading);
  font-weight: 600;
}

.app__spacer {
  flex: 1;
}

.app__error {
  color: var(--color-coral);
}

.app__main {
  flex: 1;
  min-height: 0;
}

.app__loading {
  padding: var(--spacing-48);
  color: var(--color-text-muted);
}

.app__tabs {
  display: flex;
  align-items: center;
  gap: var(--spacing-8);
  flex-wrap: wrap;
}

.app__right-bar {
  display: flex;
  justify-content: flex-end;
  align-items: center;
}

.app__collapsed {
  height: 100%;
  padding: var(--spacing-16);
}

.app__collapsed-left {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
  height: 100%;
  overflow: auto;
}
</style>
