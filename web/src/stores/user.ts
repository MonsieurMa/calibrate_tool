import { defineStore } from "pinia";
import { ref } from "vue";
import { api, ensureUser, getStoredNickname, setStoredNickname, switchUser as switchUserApi } from "../api/client";
import type { User } from "../api/types";

export const useUserStore = defineStore("user", () => {
  const user = ref<User | null>(null);
  const ready = ref(false);
  const error = ref("");

  async function initialize(): Promise<void> {
    try {
      user.value = await ensureUser();
      error.value = "";
    } catch (err) {
      error.value = err instanceof Error ? err.message : String(err);
    } finally {
      ready.value = true;
    }
  }

  async function rename(nickname: string): Promise<void> {
    const updated = await api<User>("/api/users/me", { method: "PATCH", body: JSON.stringify({ nickname }) });
    user.value = updated;
    setStoredNickname(updated.nickname);
  }

  async function switchUser(userId: string): Promise<void> {
    user.value = await switchUserApi(userId);
    setStoredNickname(user.value.nickname);
  }

  async function createNewUser(): Promise<void> {
    localStorage.removeItem("calibrate-tool.user-id");
    user.value = await ensureUser();
  }

  return { user, ready, error, initialize, rename, switchUser, createNewUser, storedNickname: getStoredNickname() };
});
