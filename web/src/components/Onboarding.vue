<script setup lang="ts">
import { computed, ref } from "vue";
import { formatUserId } from "../api/client";
import { useUserStore } from "../stores/user";
import NeuButton from "../ui/NeuButton.vue";
import NeuInput from "../ui/NeuInput.vue";
import NeuModal from "../ui/NeuModal.vue";

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ done: [] }>();
const userStore = useUserStore();
const nickname = ref(userStore.user?.nickname ?? "");
const copied = ref(false);

const displayId = computed(() => (userStore.user ? formatUserId(userStore.user.id) : ""));

async function copyId(): Promise<void> {
  await navigator.clipboard.writeText(displayId.value);
  copied.value = true;
  window.setTimeout(() => (copied.value = false), 1500);
}

async function finish(): Promise<void> {
  if (nickname.value.trim() && nickname.value !== userStore.user?.nickname) {
    await userStore.rename(nickname.value.trim());
  }
  localStorage.setItem("calibrate-tool.onboarded", "1");
  emit("done");
}

const show = computed({
  get: () => props.open,
  set: (value) => {
    if (!value) void finish();
  },
});
</script>

<template>
  <NeuModal :open="show" title="欢迎使用标定工具" width="520px" @close="finish">
    <div class="onboarding">
      <p>这是你的<strong>用户 ID</strong>，它是找回历史会话的唯一凭证，请记下来：</p>
      <div class="onboarding__id">
        <code data-testid="user-id">{{ displayId }}</code>
        <NeuButton size="sm" @click="copyId">{{ copied ? "已复制" : "复制" }}</NeuButton>
      </div>
      <p class="onboarding__hint">换电脑或清空浏览器后，在右上角用户菜单里输入这个 ID 即可继续。</p>
      <NeuInput v-model="nickname" label="昵称（同事看到的名字）" placeholder="例如：灰狼" />
    </div>
    <template #footer>
      <NeuButton variant="primary" @click="finish">开始使用</NeuButton>
    </template>
  </NeuModal>
</template>

<style scoped>
.onboarding {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
}

.onboarding p {
  margin: 0;
}

.onboarding__id {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-16);
  padding: 12px 20px;
  border-radius: var(--radius-inputs);
  box-shadow: var(--shadow-inset);
}

.onboarding__id code {
  font-size: var(--text-subheading);
  letter-spacing: 0.12em;
  font-weight: 600;
  color: var(--color-blurple);
}

.onboarding__hint {
  color: var(--color-text-muted);
  font-size: var(--text-body);
}
</style>
