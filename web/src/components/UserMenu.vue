<script setup lang="ts">
import { ref } from "vue";
import { formatUserId } from "../api/client";
import { useUserStore } from "../stores/user";
import NeuButton from "../ui/NeuButton.vue";
import NeuInput from "../ui/NeuInput.vue";
import NeuModal from "../ui/NeuModal.vue";

const userStore = useUserStore();
const open = ref(false);
const switching = ref(false);
const newId = ref("");
const nickname = ref(userStore.user?.nickname ?? "");
const message = ref("");

async function saveNickname(): Promise<void> {
  try {
    await userStore.rename(nickname.value.trim());
    message.value = "昵称已更新";
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err);
  }
}

async function switchUser(): Promise<void> {
  try {
    await userStore.switchUser(newId.value.replace(/-/g, "").trim().toUpperCase());
    message.value = "已切换用户";
    location.reload();
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err);
  }
}

async function createNew(): Promise<void> {
  await userStore.createNewUser();
  location.reload();
}
</script>

<template>
  <div class="user-menu">
    <NeuButton size="sm" data-testid="user-menu-button" @click="open = true">
      {{ userStore.user?.nickname ?? "未注册" }}
    </NeuButton>
    <NeuModal :open="open" title="用户" width="520px" @close="open = false">
      <div class="user-menu__body">
        <p>
          用户 ID：<code data-testid="user-menu-id">{{ formatUserId(userStore.user?.id ?? "") }}</code>
          <span class="user-menu__hint">（换设备后输入此 ID 可找回历史会话）</span>
        </p>
        <div class="user-menu__row">
          <NeuInput v-model="nickname" label="昵称" />
          <NeuButton variant="primary" @click="saveNickname">保存</NeuButton>
        </div>
        <hr />
        <template v-if="!switching">
          <div class="user-menu__row">
            <NeuButton @click="switching = true">切换用户</NeuButton>
            <NeuButton variant="danger" @click="createNew">新建用户</NeuButton>
          </div>
        </template>
        <template v-else>
          <div class="user-menu__row">
            <NeuInput v-model="newId" label="已有用户 ID（如 7QK2-X9MF）" placeholder="输入后回车" @keyup.enter="switchUser" />
            <NeuButton variant="primary" @click="switchUser">切换</NeuButton>
          </div>
        </template>
        <p v-if="message" class="user-menu__message">{{ message }}</p>
      </div>
    </NeuModal>
  </div>
</template>

<style scoped>
.user-menu__body {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
}

.user-menu__body p {
  margin: 0;
}

.user-menu__body code {
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--color-blurple);
}

.user-menu__hint,
.user-menu__message {
  color: var(--color-text-muted);
  font-size: var(--text-body);
}

.user-menu__row {
  display: flex;
  gap: var(--spacing-16);
  align-items: flex-end;
}

.user-menu__row > :first-child {
  flex: 1;
}

hr {
  border: none;
  height: 1px;
  background: var(--color-shadow-grey);
  opacity: 0.5;
}
</style>
