import { defineStore } from "pinia";
import { reactive, ref } from "vue";

export interface ModuleDescriptor {
  id: string;
  title: string;
}

/** 四个标定模块的注册表：面板与原理解析都按模块懒加载，模块之间互不引用。 */
export const MODULES: ModuleDescriptor[] = [
  { id: "mono", title: "张氏标定" },
  { id: "nine_point", title: "九点标定" },
  { id: "stereo", title: "双目标定" },
  { id: "hand_eye", title: "手眼标定" },
];

export interface CaptureEvent {
  module: string;
  path: string;
  detection: { ok: boolean; message: string; points: [number, number][] };
  counter: number;
}

export const useWorkspaceStore = defineStore("workspace", () => {
  const activeModule = ref<string>(localStorage.getItem("calibrate-tool.module") ?? "mono");
  // 右侧 3D 需要更多横向空间；老默认 42% 迁移一次，用户后续拖动的新值仍然保留。
  const storedSplit = localStorage.getItem("calibrate-tool.split");
  const leftPercent = ref(storedSplit === "42" ? 36 : Number(storedSplit ?? "36"));
  const rightCollapsed = ref(false);
  const lastCapture = ref<CaptureEvent | null>(null);
  const selectedResult = reactive<Record<string, string | null>>({ mono: null, nine_point: null, stereo: null, hand_eye: null });
  let captureCounter = 0;

  function selectModule(id: string): void {
    activeModule.value = id;
    localStorage.setItem("calibrate-tool.module", id);
  }

  function setSplit(percent: number): void {
    leftPercent.value = Math.min(70, Math.max(30, percent));
    localStorage.setItem("calibrate-tool.split", String(leftPercent.value));
  }

  function emitCapture(capture: Omit<CaptureEvent, "counter">): void {
    captureCounter += 1;
    lastCapture.value = { ...capture, counter: captureCounter };
  }

  function selectResult(module: string, id: string | null): void {
    selectedResult[module] = id;
  }

  return { activeModule, leftPercent, rightCollapsed, lastCapture, selectedResult, selectModule, setSplit, emitCapture, selectResult };
});
