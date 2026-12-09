import type { JobSnapshot, PreviewHeader, User } from "./types";

const USER_ID_KEY = "calibrate-tool.user-id";
const NICKNAME_KEY = "calibrate-tool.nickname";

export class ApiError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, detail: unknown, payload: unknown) {
    super(typeof detail === "string" ? detail : JSON.stringify(detail ?? "请求失败"));
    this.status = status;
    this.payload = payload;
  }
}

export const getUserId = (): string | null => localStorage.getItem(USER_ID_KEY);
export const setUserId = (id: string): void => localStorage.setItem(USER_ID_KEY, id);
export const getStoredNickname = (): string | null => localStorage.getItem(NICKNAME_KEY);
export const setStoredNickname = (nickname: string): void => localStorage.setItem(NICKNAME_KEY, nickname);

export const formatUserId = (id: string): string => (id.length === 8 ? `${id.slice(0, 4)}-${id.slice(4)}` : id);

function authHeaders(headers = new Headers()): Headers {
  const uid = getUserId();
  if (uid) headers.set("X-User-Id", uid);
  return headers;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = authHeaders(new Headers(init.headers));
  if (init.body !== undefined && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const response = await fetch(path, { ...init, headers });
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  let payload: unknown = null;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = text;
  }
  if (!response.ok) {
    const detail = (payload as { detail?: unknown } | null)?.detail ?? text;
    throw new ApiError(response.status, detail, payload);
  }
  return payload as T;
}

export async function apiBlob(path: string, body: unknown): Promise<Blob> {
  const response = await fetch(path, {
    method: "POST",
    headers: authHeaders(new Headers({ "Content-Type": "application/json" })),
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new ApiError(response.status, await response.text(), null);
  return response.blob();
}

/** 带用户头的 GET 取二进制（预览图等），返回 Blob。 */
export async function apiFetchBlob(path: string): Promise<Blob> {
  const response = await fetch(path, { headers: authHeaders() });
  if (!response.ok) throw new ApiError(response.status, await response.text(), null);
  return response.blob();
}

export async function apiUpload(path: string, files: File[]): Promise<unknown> {
  const form = new FormData();
  for (const file of files) form.append("files", file, (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name);
  const response = await fetch(path, { method: "POST", headers: authHeaders(), body: form });
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, payload?.detail ?? response.statusText, payload);
  return payload;
}

export async function ensureUser(): Promise<User> {
  const existing = getUserId();
  if (existing) {
    try {
      return await api<User>("/api/users/me");
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) throw error;
    }
  }
  const user = await api<User>("/api/users", { method: "POST" });
  setUserId(user.id);
  return user;
}

export async function switchUser(userId: string): Promise<User> {
  setUserId(userId);
  try {
    return await api<User>("/api/users/me");
  } catch (error) {
    localStorage.removeItem(USER_ID_KEY);
    throw error;
  }
}

export function decodePreviewMessage(buffer: ArrayBuffer): { header: PreviewHeader; jpeg: Blob } {
  const view = new DataView(buffer);
  const length = view.getUint32(0, true);
  const headerText = new TextDecoder().decode(new Uint8Array(buffer, 4, length));
  return {
    header: JSON.parse(headerText) as PreviewHeader,
    jpeg: new Blob([buffer.slice(4 + length)], { type: "image/jpeg" }),
  };
}

export interface PreviewConnection {
  close: () => void;
}

/** 实时预览 WebSocket：只占用者可看；返回关闭函数。 */
export function connectPreview(
  uid: string,
  onFrame: (header: PreviewHeader, jpeg: Blob) => void,
  onStatus: (status: string) => void,
): PreviewConnection {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(`${protocol}//${location.host}/ws/camera/preview?uid=${encodeURIComponent(uid)}`);
  socket.binaryType = "arraybuffer";
  socket.onopen = () => onStatus("connected");
  socket.onmessage = (event) => {
    if (typeof event.data === "string") {
      const message = JSON.parse(event.data) as { type?: string; code?: number; reason?: string };
      if (message.type === "error") onStatus(message.reason ?? `错误 ${message.code}`);
      return;
    }
    const { header, jpeg } = decodePreviewMessage(event.data as ArrayBuffer);
    onFrame(header, jpeg);
  };
  socket.onclose = (event) => onStatus(event.code === 1000 ? "closed" : `disconnected(${event.code})`);
  socket.onerror = () => onStatus("error");
  return {
    close: () => socket.close(),
  };
}

/** Job 进度 WebSocket：终态时回调；返回关闭函数。 */
export function connectJob(
  uid: string,
  jobId: string,
 onUpdate: (snapshot: JobSnapshot) => void,
): { done: Promise<JobSnapshot>; close: () => void } {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(`${protocol}//${location.host}/ws/jobs/${jobId}?uid=${encodeURIComponent(uid)}`);
  let resolveDone!: (snapshot: JobSnapshot) => void;
  let rejectDone!: (error: Error) => void;
  const done = new Promise<JobSnapshot>((resolve, reject) => {
    resolveDone = resolve;
    rejectDone = reject;
  });
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data as string) as JobSnapshot & { type?: string; code?: number; reason?: string };
    if (message.type === "error") {
      rejectDone(new Error(message.reason ?? `错误 ${message.code}`));
      return;
    }
    onUpdate(message);
    if (message.status === "done" || message.status === "failed") resolveDone(message);
  };
  socket.onerror = () => rejectDone(new Error("任务进度连接失败"));
  return { done, close: () => socket.close() };
}
