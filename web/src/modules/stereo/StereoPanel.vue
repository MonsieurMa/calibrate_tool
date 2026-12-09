<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from "vue";
import { api, apiUpload } from "../../api/client";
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
import NeuProgress from "../../ui/NeuProgress.vue";
import NeuSelect from "../../ui/NeuSelect.vue";

interface StereoConfig {
  board: BoardConfig;
  model: string;
  min_area_ratio: number;
  intrinsics_mode: "fix" | "guess";
  left_intrinsics_source: IntrinsicsSource;
  right_intrinsics_source: IntrinsicsSource;
}

interface Pair {
  left: string;
  right: string;
  left_ok: boolean | null;
  right_ok: boolean | null;
  message: string | null;
  reprojection_error_px: number | null;
}

const sessions = useSessionStore();
const jobs = useJobStore();
const workspace = useWorkspaceStore();
const config = ref<StereoConfig | null>(null);
const pairs = ref<Pair[]>([]);
const directory = ref<string | null>(null);
const pickerOpen = ref(false);
const dirInput = ref<HTMLInputElement | null>(null);
const message = ref("");
const running = ref(false);
const resultVersion = ref(0);
const saveEnabled = ref(false);
const sampleSeed = ref(0);

const MODELS = [
  { value: "radial_2", label: "2 参数径向（输出 5 值）" },
  { value: "radial_3", label: "3 参数径向（输出 5 值）" },
  { value: "standard_5", label: "标准 5 参数" },
  { value: "rational_8", label: "有理 8 参数" },
  { value: "fisheye", label: "鱼眼模型" },
];
const sid = (): string => sessions.currentId ?? "";
const base = (): string => `/api/sessions/${sid()}/stereo`;

async function load(): Promise<void> {
  config.value = await api<StereoConfig>(`${base()}/config`);
  const state = await api<{ directory: string | null; pairs: Pair[] }>(`${base()}/pairs`);
  pairs.value = state.pairs;
  directory.value = state.directory;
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

async function setDirectory(dir: string): Promise<void> {
  const state = await api<{ directory: string; pairs: Pair[] }>(`${base()}/pairs`, {
    method: "POST",
    body: JSON.stringify({ directory: dir }),
  });
  pairs.value = state.pairs;
  directory.value = state.directory;
}

async function loadSampleData(): Promise<void> {
  await report(async () => {
    const state = await api<{ directory: string; pairs: Pair[] }>(`${base()}/sample-data`, {
      method: "POST",
      body: JSON.stringify({ seed: sampleSeed.value, pair_count: 10 }),
    });
    pairs.value = state.pairs;
    directory.value = state.directory;
    config.value = await api<StereoConfig>(`${base()}/config`);
  }, `已加载示例（seed ${sampleSeed.value}）：10 对左右图（已知 60 mm 基线），可直接标定`);
}

async function nextSampleSet(): Promise<void> {
  sampleSeed.value += 1;
  await loadSampleData();
}

async function upload(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files ?? []).filter((file) => /\.(bmp|png|jpe?g|tiff?)$/i.test(file.name));
  input.value = "";
  if (!files.length) return;
  await report(async () => {
    const written = (await apiUpload(`/api/sessions/${sid()}/uploads`, files)) as { path: string }[];
    const parents = new Set(written.map((item) => item.path.split("/").slice(0, -1).join("/")));
    await setDirectory(parents.size === 1 ? [...parents][0] : "uploads");
  }, `已上传 ${files.length} 个文件（保留目录结构，left_NNNN / right_NNNN 自动配对）`);
}

async function calibrate(): Promise<void> {
  running.value = true;
  message.value = "";
  try {
    const meta = await jobs.run<ResultMeta>("stereo.calibrate", { session_id: sid() });
    workspace.selectResult("stereo", meta.id);
    resultVersion.value += 1;
    const state = await api<{ pairs: Pair[] }>(`${base()}/pairs`);
    pairs.value = state.pairs;
    message.value = `双目标定完成：RMS = ${meta.summary.rms.toFixed(4)} px，内参 ${meta.summary.intrinsics_mode === "internal" ? "独立求解" : meta.summary.intrinsics_mode === "fix" ? "固定（引用）" : "初值（引用）"}`;
  } catch (err) {
    message.value = err instanceof Error ? err.message : String(err);
  } finally {
    running.value = false;
  }
}

onMounted(async () => {
  await load();
  await nextTick();
  saveEnabled.value = true;
});
</script>

<template>
  <div v-if="config" class="stereo">
    <NeuCard title="标定板、模型与内参来源" subtitle="左右内参可同时引用张氏结果：固定（只解外参）或作为初值">
      <BoardEditor v-model="config.board" />
      <div class="stereo__row">
        <NeuSelect v-model="config.model" :options="MODELS" label="畸变模型" class="stereo__grow" />
        <NeuSelect
          v-model="config.intrinsics_mode"
          :options="[{ value: 'fix', label: '固定内参只解外参' }, { value: 'guess', label: '作为初值继续优化' }]"
          label="引用方式"
          class="stereo__grow"
        />
      </div>
      <div class="stereo__grid">
        <IntrinsicsSourceEditor v-model="config.left_intrinsics_source" :session-id="sid()" label="左相机内参" />
        <IntrinsicsSourceEditor v-model="config.right_intrinsics_source" :session-id="sid()" label="右相机内参" />
      </div>
    </NeuCard>

    <NeuCard title="左右图像对" subtitle="目录内按 left_NNNN / right_NNNN 编号一一配对，编号缺失或重复会直接报错">
      <template #actions>
        <NeuButton size="sm" variant="primary" data-testid="load-sample" @click="loadSampleData">加载示例</NeuButton>
        <NeuButton size="sm" data-testid="next-sample" @click="nextSampleSet">换一组</NeuButton>
      </template>
      <div class="stereo__row">
        <NeuButton size="sm" @click="pickerOpen = true">选择服务器目录…</NeuButton>
        <label class="neu-btn neu-raised is-sm" data-testid="upload-label">
          上传目录…
          <input ref="dirInput" type="file" webkitdirectory multiple hidden @change="upload" />
        </label>
        <span class="stereo__hint" data-testid="stereo-directory">{{ directory ?? "尚未选择目录" }} · {{ pairs.length }} 对</span>
      </div>
      <div class="stereo__table-wrap">
        <table class="neu-table" data-testid="pair-table">
          <thead><tr><th>#</th><th>左图</th><th>右图</th><th>检测</th><th>误差 (px)</th></tr></thead>
          <tbody>
            <tr v-for="(pair, index) in pairs" :key="index">
              <td>{{ index + 1 }}</td>
              <td :title="pair.left">{{ pair.left.split("/").pop() }}</td>
              <td :title="pair.right">{{ pair.right.split("/").pop() }}</td>
              <td>
                <span v-if="pair.left_ok === null" class="neu-badge is-muted">未检测</span>
                <span v-else-if="pair.left_ok && pair.right_ok" class="neu-badge is-success">左右都检测到</span>
                <span v-else class="neu-badge is-danger">{{ pair.message }}</span>
              </td>
              <td>{{ pair.reprojection_error_px ?? "—" }}</td>
            </tr>
            <tr v-if="!pairs.length"><td colspan="5" class="stereo__hint">还没有图像对。</td></tr>
          </tbody>
        </table>
      </div>
      <div class="stereo__row">
        <NeuButton variant="primary" :loading="running" :disabled="pairs.length < 3" data-testid="calibrate" @click="calibrate">开始双目标定</NeuButton>
        <span v-if="pairs.length < 3" class="stereo__hint">至少需要 3 对有效图像，推荐 12–20 对。</span>
        <NeuProgress v-if="jobs.active" :value="jobs.active.progress" :label="jobs.active.message" class="stereo__grow" />
      </div>
    </NeuCard>

    <ResultList :session-id="sid()" module="stereo" :selected="workspace.selectedResult.stereo" :refresh-key="resultVersion" @select="workspace.selectResult('stereo', $event?.id ?? null)">
      <template #values>
        <ResultValues :session-id="sid()" module="stereo" :selected="workspace.selectedResult.stereo" />
      </template>
    </ResultList>
    <p v-if="message" class="stereo__message" data-testid="stereo-message">{{ message }}</p>
    <PathPicker :open="pickerOpen" mode="dir" title="选择包含 left_/right_ 图像的目录" @close="pickerOpen = false" @select="report(() => setDirectory($event[0]), '已配对')" />
  </div>
</template>

<style scoped>
.stereo {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
}

.stereo__row {
  display: flex;
  gap: var(--spacing-8);
  align-items: flex-end;
  flex-wrap: wrap;
}

.stereo__grow {
  flex: 1;
  min-width: 180px;
}

.stereo__grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: var(--spacing-16);
}

.stereo__hint {
  color: var(--color-text-muted);
  font-size: var(--text-body);
}

.stereo__table-wrap {
  /* 同上：配对表不设内层纵向滚动，避免滚动陷阱。 */
  overflow-x: auto;
}

.stereo__message {
  margin: 0;
  padding: 10px 14px;
  border-radius: 8px;
  box-shadow: var(--shadow-inset-soft);
}
</style>

