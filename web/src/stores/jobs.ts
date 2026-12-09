import { defineStore } from "pinia";
import { ref } from "vue";
import { api, connectJob } from "../api/client";
import type { JobSnapshot } from "../api/types";

export const useJobStore = defineStore("jobs", () => {
  const active = ref<JobSnapshot | null>(null);

  /** 提交后台任务并通过 WebSocket 跟踪到终态；失败时抛出带用户文案的错误。 */
  async function run<T>(kind: string, payload: Record<string, unknown>): Promise<T> {
    const created = await api<JobSnapshot>("/api/jobs", { method: "POST", body: JSON.stringify({ kind, payload }) });
    active.value = created;
    const connection = connectJob(
      localStorage.getItem("calibrate-tool.user-id") ?? "",
      created.id,
      (snapshot) => {
        active.value = snapshot;
      },
    );
    const final = await connection.done;
    connection.close();
    if (final.status === "failed") throw new Error(final.error ?? "任务失败");
    return final.result as T;
  }

  return { active, run };
});
