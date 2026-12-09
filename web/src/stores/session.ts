import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { api } from "../api/client";
import type { SessionInfo } from "../api/types";

const LAST_SESSION_KEY = "calibrate-tool.last-session";

function sessionIdFromUrl(): string | null {
  const match = location.hash.match(/^#\/s\/([A-Z0-9]+)/);
  return match ? match[1] : null;
}

export const useSessionStore = defineStore("session", () => {
  const current = ref<SessionInfo | null>(null);
  const items = ref<SessionInfo[]>([]);
  const error = ref("");

  const currentId = computed(() => current.value?.id ?? null);

  function syncUrl(id: string | null): void {
    history.replaceState(null, "", id ? `#/s/${id}` : location.pathname + location.search);
    if (id) localStorage.setItem(LAST_SESSION_KEY, id);
  }

  async function refresh(): Promise<void> {
    items.value = await api<SessionInfo[]>("/api/sessions");
  }

  async function open(id: string): Promise<SessionInfo> {
    const info = await api<SessionInfo>(`/api/sessions/${id}`);
    current.value = info;
    syncUrl(id);
    return info;
  }

  async function create(title = ""): Promise<SessionInfo> {
    const info = await api<SessionInfo>("/api/sessions", { method: "POST", body: JSON.stringify({ title }) });
    await refresh();
    return open(info.id);
  }

  /** 启动：URL 带会话 id → 打开；否则恢复最近一次；都没有 → 新建。 */
  async function initialize(): Promise<void> {
    try {
      await refresh();
      const fromUrl = sessionIdFromUrl();
      if (fromUrl) {
        await open(fromUrl);
        return;
      }
      const last = localStorage.getItem(LAST_SESSION_KEY);
      if (last && items.value.some((item) => item.id === last)) {
        await open(last);
        return;
      }
      if (items.value.length) {
        await open(items.value[0].id);
        return;
      }
      await create();
    } catch (err) {
      error.value = err instanceof Error ? err.message : String(err);
    }
  }

  async function rename(id: string, title: string): Promise<void> {
    const info = await api<SessionInfo>(`/api/sessions/${id}`, { method: "PATCH", body: JSON.stringify({ title }) });
    if (current.value?.id === id) current.value = info;
    await refresh();
  }

  async function remove(id: string): Promise<void> {
    await api(`/api/sessions/${id}`, { method: "DELETE" });
    await refresh();
    if (current.value?.id === id) {
      current.value = null;
      syncUrl(null);
      if (items.value.length) await open(items.value[0].id);
      else await create();
    }
  }

  return { current, currentId, items, error, initialize, refresh, create, open, rename, remove };
});
