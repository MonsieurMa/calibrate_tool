import { defineStore } from "pinia";
import { ref } from "vue";
import { api, connectPreview, getUserId, type PreviewConnection } from "../api/client";
import type { CameraStatus, DeviceRef, PreviewHeader } from "../api/types";

export interface CaptureInfo {
  path: string;
  width: number;
  height: number;
  channels: number;
  dtype: string;
  compression: string;
  captured_at: string;
  detection: {
    ok: boolean;
    message: string;
    points: [number, number][];
    ids: number[];
  };
}

type Status = CameraStatus & { mine: boolean };

export const useCameraStore = defineStore("camera", () => {
  const status = ref<Status>({ leased_by: null, leased_by_ip: null, device: null, mine: false });
  const devices = ref<DeviceRef[]>([]);
  const selected = ref<DeviceRef | null>(null);
  const ctiDirs = ref("");
  const previewUrl = ref<string | null>(null);
  const previewHeader = ref<PreviewHeader | null>(null);
  const socketStatus = ref("closed");
  const error = ref("");
  const busy = ref(false);
  let connection: PreviewConnection | null = null;
  let heartbeatTimer: number | null = null;
  let pollTimer: number | null = null;

  function fail(err: unknown): void {
    error.value = err instanceof Error ? err.message : String(err);
  }

  async function refreshStatus(): Promise<void> {
    try {
      status.value = await api<Status>("/api/camera");
      if (status.value.mine && !connection) startPreview();
      if (!status.value.mine && connection) stopPreview();
    } catch (err) {
      fail(err);
    }
  }

  async function loadDevices(): Promise<void> {
    try {
      const response = await api<{ devices: DeviceRef[] }>("/api/camera/devices", { method: "POST" });
      devices.value = response.devices;
      if (!selected.value && devices.value.length) selected.value = devices.value[0];
    } catch (err) {
      fail(err);
    }
  }

  async function loadCti(): Promise<void> {
    try {
      ctiDirs.value = (await api<{ dirs: string[] }>("/api/camera/cti")).dirs.join(";");
    } catch (err) {
      fail(err);
    }
  }

  async function saveCti(text: string): Promise<void> {
    const response = await api<{ dirs: string[] }>("/api/camera/cti", { method: "PUT", body: JSON.stringify({ dirs: text }) });
    ctiDirs.value = response.dirs.join(";");
  }

  function startPreview(): void {
    if (connection) return;
    connection = connectPreview(
      getUserId() ?? "",
      (header, jpeg) => {
        if (previewUrl.value) URL.revokeObjectURL(previewUrl.value);
        previewUrl.value = URL.createObjectURL(jpeg);
        previewHeader.value = header;
      },
      (state) => {
        socketStatus.value = state;
      },
    );
  }

  function stopPreview(): void {
    connection?.close();
    connection = null;
    if (previewUrl.value) URL.revokeObjectURL(previewUrl.value);
    previewUrl.value = null;
    previewHeader.value = null;
  }

  async function lease(device: DeviceRef): Promise<void> {
    busy.value = true;
    error.value = "";
    try {
      await api("/api/camera/lease", { method: "POST", body: JSON.stringify(device) });
      await refreshStatus();
      if (!heartbeatTimer) heartbeatTimer = window.setInterval(() => api("/api/camera/heartbeat", { method: "POST" }).catch(() => undefined), 3000);
    } catch (err) {
      fail(err);
    } finally {
      busy.value = false;
    }
  }

  async function release(): Promise<void> {
    try {
      await api("/api/camera/lease", { method: "DELETE" });
    } catch (err) {
      fail(err);
    } finally {
      stopPreview();
      if (heartbeatTimer) window.clearInterval(heartbeatTimer);
      heartbeatTimer = null;
      await refreshStatus();
    }
  }

  async function capture(sessionId: string): Promise<CaptureInfo> {
    return api<CaptureInfo>("/api/camera/capture", { method: "POST", body: JSON.stringify({ session_id: sessionId }) });
  }

  function startPolling(): void {
    if (pollTimer) return;
    pollTimer = window.setInterval(() => void refreshStatus(), 5000);
  }

  return {
    status,
    devices,
    selected,
    ctiDirs,
    previewUrl,
    previewHeader,
    socketStatus,
    error,
    busy,
    refreshStatus,
    loadDevices,
    loadCti,
    saveCti,
    lease,
    release,
    capture,
    startPolling,
  };
});
