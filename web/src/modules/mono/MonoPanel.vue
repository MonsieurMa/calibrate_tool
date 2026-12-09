<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from "vue";
import { api, apiUpload } from "../../api/client";
import type { BoardConfig, ResultMeta, SampleRecord } from "../../api/types";
import BoardEditor from "../../components/BoardEditor.vue";
import PathPicker from "../../components/PathPicker.vue";
import ResultList from "../../components/ResultList.vue";
import ResultValues from "../../components/ResultValues.vue";
import { useJobStore } from "../../stores/jobs";
import { useSessionStore } from "../../stores/session";
import { useWorkspaceStore } from "../../stores/workspace";
import NeuButton from "../../ui/NeuButton.vue";
import NeuCard from "../../ui/NeuCard.vue";
import NeuProgress from "../../ui/NeuProgress.vue";
import NeuRange from "../../ui/NeuRange.vue";
import NeuSelect from "../../ui/NeuSelect.vue";

interface MonoConfig {
  board: BoardConfig;
  model: string;
  min_area_ratio: number;
}

const sessions = useSessionStore();
const jobs = useJobStore();
const workspace = useWorkspaceStore();
const config = ref<MonoConfig | null>(null);
const samples = ref<SampleRecord[]>([]);
const pickerOpen = ref(false);
const fileInput = ref<HTMLInputElement | null>(null);
const message = ref("");
const running = ref(false);
const resultVersion = ref(0);
const saveEnabled = ref(false);
const sampleSeed = ref(0);

const MODELS = [
  { value: "radial_2", label: "2 参数径向（k1 k2，输出 5 值）" },
  { value: "radial_3", label: "3 参数径向（k1 k2 k3，输出 5 值）" },
  { value: "standard_5", label: "标准 5 参数（k1 k2 p1 p2 k3）" },
  { value: "rational_8", label: "有理 8 参数（+ k4 k5 k6，强畸变）" },
  { value: "fisheye", label: "鱼眼模型（超广角）" },
];

const sid = (): string => sessions.currentId ?? "";
const base = (): string => `/api/sessions/${sid()}/mono`;

async function load(): Promise<void> {
  config.value = await api<MonoConfig>(`${base()}/config`);
  samples.value = await api<SampleRecord[]>(`${base()}/samples`);
}

let saveTimer: number | null = null;
watch(
  config,
  (value) => {
    if (!value || !saveEnabled.value) return;
    if (saveTimer) window.clearTimeout(saveTimer);
    saveTimer = window.setTimeout(() => {
      void api(`${base()}/config`, { method: "PUT", body: JSON.stringify(value) });
    }, 400);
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

async function importPaths(paths: string[]): Promise<void> {
  samples.value = await api<SampleRecord[]>(`${base()}/samples`, { method: "POST", body: JSON.stringify({ paths }) });
}

async function loadSampleData(): Promise<void> {
  await report(async () => {
    const boardKind = config.value?.board.kind ?? "chessboard";
    samples.value = await api<SampleRecord[]>(`${base()}/sample-data`, {
      method: "POST",
      body: JSON.stringify({ board_kind: boardKind, seed: sampleSeed.value }),
    });
    config.value = await api<MonoConfig>(`${base()}/config`);
  }, `已加载示例（seed ${sampleSeed.value}）：12 张带透视与畸变的合成标定板图，可直接开始标定`);
}

async function nextSampleSet(): Promise<void> {
  sampleSeed.value += 1;
  await loadSampleData();
}

async function upload(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  input.value = "";
  if (!files.length) return;
  await report(async () => {
    const written = (await apiUpload(`/api/sessions/${sid()}/uploads`, files)) as { path: string }[];
    await importPaths(written.map((item) => item.path));
  }, `已上传 ${files.length} 张图像（原始字节，不压缩）`);
}

async function removeSample(id: string): Promise<void> {
  await api(`${base()}/samples/${id}`, { method: "DELETE" });
  samples.value = samples.value.filter((item) => item.id !== id);
}

async function calibrate(): Promise<void> {
  running.value = true;
  message.value = "";
  try {
    const meta = await jobs.run<ResultMeta>("mono.calibrate", { session_id: sid() });
    workspace.selectResult("mono", meta.id);
    resultVersion.value += 1;
    samples.value = await api<SampleRecord[]>(`${base()}/samples`);
    message.value = `张氏标定完成：RMS = ${meta.summary.rms.toFixed(4)} px`;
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
    if (!capture || capture.module !== "mono") return;
    await report(() => importPaths([capture.path]), capture.detection.ok ? "已把拍照帧加入样本" : `已加入样本，但该帧未检测到标定板：${capture.detection.message}`);
  },
);

onMounted(async () => {
  await load();
  await nextTick();
  saveEnabled.value = true;
});
</script>

<template>
  <div class="mono" v-if="config">
    <NeuCard title="标定板与畸变模型" subtitle="参数改动会自动保存；同一会话的九点 / 双目 / 手眼可引用这里的结果">
      <BoardEditor v-model="config.board">
        <template #compact-extra>
          <NeuSelect v-model="config.model" :options="MODELS" label="畸变模型" />
          <NeuRange v-model="config.min_area_ratio" :min="0.02" :max="0.3" :step="0.01" label="最小占比" unit="" />
        </template>
      </BoardEditor>
    </NeuCard>

    <NeuCard title="样本图像" subtitle="拍照帧、导入或上传的图都会走真实的检测与标定流程">
      <template #actions>
        <NeuButton size="sm" variant="primary" data-testid="load-sample" @click="loadSampleData">加载示例</NeuButton>
        <NeuButton size="sm" data-testid="next-sample" @click="nextSampleSet">换一组</NeuButton>
      </template>
      <div class="mono__row">
        <NeuButton size="sm" @click="pickerOpen = true">导入服务器图像…</NeuButton>
        <NeuButton size="sm" @click="fileInput?.click()">上传图像…</NeuButton>
        <input ref="fileInput" type="file" accept="image/*" multiple hidden data-testid="upload-input" @change="upload" />
        <span class="mono__hint">共 {{ samples.length }} 张，检测到标定板 {{ samples.filter((s) => s.ok).length }} 张；至少 6 张有效样本</span>
      </div>
      <div class="mono__table-wrap">
        <table class="neu-table" data-testid="sample-table">
          <thead>
            <tr><th>图像</th><th>来源</th><th>检测</th><th>点数</th><th>重投影误差 (px)</th><th></th></tr>
          </thead>
          <tbody>
            <tr v-for="item in samples" :key="item.id">
              <td :title="item.path">{{ item.name }}</td>
              <td>{{ item.source === "sample_data" ? "示例" : item.source === "import" ? "导入" : item.source }}</td>
              <td>
                <span v-if="item.ok === null" class="neu-badge is-muted">未检测</span>
                <span v-else-if="item.ok" class="neu-badge is-success">检测到</span>
                <span v-else class="neu-badge is-danger">{{ item.message || "未检测到" }}</span>
              </td>
              <td>{{ item.point_count ?? "—" }}</td>
              <td>{{ item.reprojection_error_px ?? "—" }}</td>
              <td><NeuButton size="sm" variant="danger" @click="removeSample(item.id)">移除</NeuButton></td>
            </tr>
            <tr v-if="!samples.length"><td colspan="6" class="mono__hint">还没有样本：点“拍照”、导入或“加载示例”。</td></tr>
          </tbody>
        </table>
      </div>
      <div class="mono__row">
        <NeuButton variant="primary" :loading="running" :disabled="samples.length < 6" data-testid="calibrate" @click="calibrate">开始张氏标定</NeuButton>
        <NeuProgress v-if="jobs.active" :value="jobs.active.progress" :label="jobs.active.message" class="mono__grow" />
      </div>
    </NeuCard>

    <ResultList :session-id="sid()" module="mono" :selected="workspace.selectedResult.mono" :refresh-key="resultVersion" @select="workspace.selectResult('mono', $event?.id ?? null)">
      <template #values>
        <ResultValues :session-id="sid()" module="mono" :selected="workspace.selectedResult.mono" />
      </template>
    </ResultList>

    <p v-if="message" class="mono__message" data-testid="mono-message">{{ message }}</p>
    <PathPicker :open="pickerOpen" mode="files" @close="pickerOpen = false" @select="report(() => importPaths($event), `已导入 ${$event.length} 张图像`)" />
  </div>
</template>

<style scoped>
.mono {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
}

.mono__row {
  display: flex;
  gap: var(--spacing-8);
  align-items: flex-end;
  flex-wrap: wrap;
}

.mono__grow {
  flex: 1;
  min-width: 200px;
}

.mono__hint {
  color: var(--color-text-muted);
  font-size: var(--text-body);
}

.mono__table-wrap {
  /* 不要内层纵向滚动：滚轮停在列表上会把页面“卡住”（左栏才是唯一滚动容器）。 */
  overflow-x: auto;
}

.mono__message {
  margin: 0;
  padding: 10px 14px;
  border-radius: 8px;
  box-shadow: var(--shadow-inset-soft);
}
</style>

