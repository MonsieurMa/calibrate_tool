<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { api, apiFetchBlob, apiUpload } from "../../api/client";
import type { BoardConfig, IntrinsicsSource, ResultMeta } from "../../api/types";
import BoardEditor from "../../components/BoardEditor.vue";
import IntrinsicsSourceEditor from "../../components/IntrinsicsSourceEditor.vue";
import PathPicker from "../../components/PathPicker.vue";
import ResultList from "../../components/ResultList.vue";
import ResultValues from "../../components/ResultValues.vue";
import { useJobStore } from "../../stores/jobs";
import { useSessionStore } from "../../stores/session";
import { useWorkspaceStore } from "../../stores/workspace";
import NeuButton from "../../ui/NeuButton.vue";
import NeuCard from "../../ui/NeuCard.vue";
import NeuInput from "../../ui/NeuInput.vue";
import NeuProgress from "../../ui/NeuProgress.vue";
import NeuToggle from "../../ui/NeuToggle.vue";

interface NineConfig {
  board: BoardConfig;
  min_area_ratio: number;
  lattice: { auto: boolean; start_row: number; start_col: number; step_row: number; step_col: number };
  intrinsics_source: IntrinsicsSource;
}

type Point = [number, number] | null;
interface NinePoints {
  image_path: string | null;
  frame_size: [number, number] | null;
  image_points: Point[];
  platform_points: Point[];
  message: string | null;
}

const sessions = useSessionStore();
const jobs = useJobStore();
const workspace = useWorkspaceStore();
const config = ref<NineConfig | null>(null);
const points = ref<NinePoints | null>(null);
const previewUrl = ref<string | null>(null);
const previewVersion = ref(0);
const pickerOpen = ref(false);
const message = ref("");
const running = ref(false);
const resultVersion = ref(0);
const saveEnabled = ref(false);

const sid = (): string => sessions.currentId ?? "";
const base = (): string => `/api/sessions/${sid()}/nine_point`;
const ready = computed(() => Boolean(points.value?.image_points.every((p) => p) && points.value?.platform_points.every((p) => p)));

async function load(): Promise<void> {
  config.value = await api<NineConfig>(`${base()}/config`);
  points.value = await api<NinePoints>(`${base()}/points`);
  await refreshPreview();
}

async function refreshPreview(): Promise<void> {
  if (!points.value?.image_path) {
    previewUrl.value = null;
    return;
  }
  try {
    const blob = await apiFetchBlob(`${base()}/preview?v=${previewVersion.value}`);
    if (previewUrl.value) URL.revokeObjectURL(previewUrl.value);
    previewUrl.value = URL.createObjectURL(blob);
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err);
  }
}

let saveTimer: number | null = null;
watch(
  config,
  (value) => {
    if (!value || !saveEnabled.value) return;
    if (saveTimer) window.clearTimeout(saveTimer);
    saveTimer = window.setTimeout(() => void api(`${base()}/config`, { method: "PUT", body: JSON.stringify(value) }), 400);
  },
  { deep: true },
);

async function report(action: () => Promise<void>, success: string): Promise<void> {
  message.value = "";
  try {
    await action();
    message.value = success;
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err);
  }
}

async function setImage(path: string): Promise<void> {
  const result = await api<{ ok: boolean; message: string; image_points: Point[] }>(`${base()}/image`, {
    method: "POST",
    body: JSON.stringify({ path }),
  });
  points.value = await api<NinePoints>(`${base()}/points`);
  previewVersion.value += 1;
  await refreshPreview();
  if (!result.ok) throw new Error(result.message);
}

async function loadSampleData(): Promise<void> {
  await report(async () => {
    await api(`${base()}/sample-data`, { method: "POST" });
    config.value = await api<NineConfig>(`${base()}/config`);
    points.value = await api<NinePoints>(`${base()}/points`);
    previewVersion.value += 1;
    await refreshPreview();
  }, "已加载示例：自动识别 9 个图像点，平台坐标按已知位置填好，可直接计算");
}

async function upload(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  await report(async () => {
    const written = (await apiUpload(`/api/sessions/${sid()}/uploads`, [file])) as { path: string }[];
    await setImage(written[0].path);
  }, "已上传并识别");
}

let pointsTimer: number | null = null;
function platformChanged(index: number, axis: 0 | 1, value: string): void {
  if (!points.value) return;
  const parsed = Number(value);
  const current = points.value.platform_points[index] ?? [0, 0];
  const next: [number, number] = [Number(current[0] ?? 0), Number(current[1] ?? 0)];
  next[axis] = Number.isFinite(parsed) ? parsed : Number.NaN;
  points.value.platform_points[index] = Number.isFinite(next[0]) && Number.isFinite(next[1]) ? next : null;
  if (pointsTimer) window.clearTimeout(pointsTimer);
  pointsTimer = window.setTimeout(() => {
    void api(`${base()}/points`, { method: "PUT", body: JSON.stringify({ platform_points: points.value?.platform_points }) });
  }, 400);
}

async function calibrate(): Promise<void> {
  running.value = true;
  message.value = "";
  try {
    const meta = await jobs.run<ResultMeta>("nine_point.calibrate", { session_id: sid() });
    workspace.selectResult("nine_point", meta.id);
    resultVersion.value += 1;
    message.value = `九点标定完成：RMS = ${meta.summary.rms.toFixed(4)} mm${meta.summary.undistorted ? "（已去畸变）" : ""}`;
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err);
  } finally {
    running.value = false;
  }
}

watch(
  () => workspace.lastCapture?.counter,
  async () => {
    const capture = workspace.lastCapture;
    if (!capture || capture.module !== "nine_point") return;
    await report(() => setImage(capture.path), "已用拍照帧识别 9 个图像点，请填写或核对平台坐标");
  },
);

onMounted(async () => {
  await load();
  await nextTick();
  saveEnabled.value = true;
});
</script>

<template>
  <div v-if="config && points" class="nine">
    <NeuCard title="标定板与取点方式" subtitle="图像坐标由标定板自动识别；平台坐标（mm）手输">
      <BoardEditor v-model="config.board" />
      <div class="nine__row">
        <NeuToggle v-model="config.lattice.auto" label="自动取点（覆盖整板的 3×3 均匀子格）" />
        <template v-if="!config.lattice.auto">
          <NeuInput v-model="config.lattice.start_row" type="number" label="起始行" :min="0" />
          <NeuInput v-model="config.lattice.start_col" type="number" label="起始列" :min="0" />
          <NeuInput v-model="config.lattice.step_row" type="number" label="行步长" :min="1" />
          <NeuInput v-model="config.lattice.step_col" type="number" label="列步长" :min="1" />
        </template>
      </div>
      <IntrinsicsSourceEditor v-model="config.intrinsics_source" :session-id="sid()" label="内参（可选：启用后图像点先去畸变再解单应）" />
    </NeuCard>

    <NeuCard title="九个对应点" subtitle="编号 1–9 与预览图上的标注一一对应">
      <template #actions>
        <NeuButton size="sm" variant="primary" data-testid="load-sample" @click="loadSampleData">加载示例</NeuButton>
      </template>
      <div class="nine__row">
        <NeuButton size="sm" @click="pickerOpen = true">导入标定板图像…</NeuButton>
        <label class="neu-btn neu-raised is-sm" data-testid="upload-label">
          上传图像…
          <input type="file" accept="image/*" hidden @change="upload" />
        </label>
        <span class="nine__hint">或先在上方“启动实时流”再“拍照”，这一帧会自动取点。</span>
      </div>
      <div class="nine__body">
        <div class="nine__preview neu-inset">
          <img v-if="previewUrl" :src="previewUrl" alt="标定板预览（带 1–9 编号）" data-testid="nine-preview" />
          <p v-else class="nine__hint">尚未导入图像</p>
        </div>
        <table class="neu-table nine__table" data-testid="nine-table">
          <thead>
            <tr><th>#</th><th>图像 u (px)</th><th>图像 v (px)</th><th>平台 X (mm)</th><th>平台 Y (mm)</th></tr>
          </thead>
          <tbody>
            <tr v-for="(image, index) in points.image_points" :key="index">
              <td>{{ index + 1 }}</td>
              <td>{{ image ? image[0].toFixed(2) : "—" }}</td>
              <td>{{ image ? image[1].toFixed(2) : "—" }}</td>
              <td>
                <input
                  class="neu-inset nine__input"
                  type="number"
                  step="0.01"
                  :value="points.platform_points[index]?.[0] ?? ''"
                  placeholder="X"
                  @change="platformChanged(index, 0, ($event.target as HTMLInputElement).value)"
                />
              </td>
              <td>
                <input
                  class="neu-inset nine__input"
                  type="number"
                  step="0.01"
                  :value="points.platform_points[index]?.[1] ?? ''"
                  placeholder="Y"
                  @change="platformChanged(index, 1, ($event.target as HTMLInputElement).value)"
                />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="points.message" class="nine__hint">{{ points.message }}</p>
      <div class="nine__row">
        <NeuButton variant="primary" :loading="running" :disabled="!ready" data-testid="calibrate" @click="calibrate">计算单应</NeuButton>
        <span v-if="!ready" class="nine__hint">需要 9 行图像坐标与平台坐标都完整。</span>
        <NeuProgress v-if="jobs.active" :value="jobs.active.progress" :label="jobs.active.message" class="nine__grow" />
      </div>
    </NeuCard>

    <ResultList :session-id="sid()" module="nine_point" :selected="workspace.selectedResult.nine_point" :refresh-key="resultVersion" @select="workspace.selectResult('nine_point', $event?.id ?? null)">
      <template #values>
        <ResultValues :session-id="sid()" module="nine_point" :selected="workspace.selectedResult.nine_point" />
      </template>
    </ResultList>
    <p v-if="message" class="nine__message" data-testid="nine-message">{{ message }}</p>
    <PathPicker :open="pickerOpen" mode="files" @close="pickerOpen = false" @select="report(() => setImage($event[0]), '已识别图像点')" />
  </div>
</template>

<style scoped>
.nine {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
}

.nine__row {
  display: flex;
  gap: var(--spacing-8);
  align-items: flex-end;
  flex-wrap: wrap;
}

.nine__grow {
  flex: 1;
  min-width: 160px;
}

.nine__hint {
  color: var(--color-text-muted);
  font-size: var(--text-body);
}

.nine__body {
  display: grid;
  grid-template-columns: minmax(220px, 2fr) minmax(320px, 3fr);
  gap: var(--spacing-16);
  align-items: start;
}

.nine__preview {
  aspect-ratio: 4 / 3;
  padding: 0;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}

.nine__preview img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.nine__table {
  min-width: 100%;
}

.nine__input {
  padding: 6px 10px;
  min-width: 90px;
}

.nine__message {
  margin: 0;
  padding: 10px 14px;
  border-radius: 8px;
  box-shadow: var(--shadow-inset-soft);
}

@media (max-width: 1100px) {
  .nine__body {
    grid-template-columns: 1fr;
  }
}
</style>

