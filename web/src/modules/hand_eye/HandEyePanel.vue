<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { api, apiUpload } from "../../api/client";
import type { BoardConfig, IntrinsicsSource, ResultMeta, SampleRecord } from "../../api/types";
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
import NeuTextarea from "../../ui/NeuTextarea.vue";

interface HandEyeConfig {
  board: BoardConfig;
  min_area_ratio: number;
  hand_eye_type: string;
  method: string;
  rotation_format: string;
  pose_convention: string;
  intrinsics_source: IntrinsicsSource;
  pose_text: string;
}

const sessions = useSessionStore();
const jobs = useJobStore();
const workspace = useWorkspaceStore();
const config = ref<HandEyeConfig | null>(null);
const samples = ref<SampleRecord[]>([]);
const poseCount = ref<number | null>(null);
const poseError = ref("");
const pickerOpen = ref(false);
const fileInput = ref<HTMLInputElement | null>(null);
const message = ref("");
const running = ref(false);
const resultVersion = ref(0);
const saveEnabled = ref(false);
const sampleSeed = ref(0);

const TYPES = [
  { value: "eye_in_hand", label: "眼在手（相机装在法兰上）" },
  { value: "eye_to_hand", label: "眼在外（相机固定）" },
];
const METHODS = ["CALIB_HAND_EYE_TSAI", "CALIB_HAND_EYE_PARK", "CALIB_HAND_EYE_HORAUD", "CALIB_HAND_EYE_ANDREFF", "CALIB_HAND_EYE_DANIILIDIS"].map(
  (item) => ({ value: item, label: item.replace("CALIB_HAND_EYE_", "") }),
);
const FORMATS = [
  { value: "quat_xyzw", label: "四元数 x y z w" },
  { value: "quat_wxyz", label: "四元数 w x y z" },
  { value: "rpy_deg_xyz", label: "欧拉角 角度 (rx ry rz)" },
  { value: "rpy_rad_xyz", label: "欧拉角 弧度 (rx ry rz)" },
];
const CONVENTIONS = [
  { value: "flange_to_base", label: "flange_to_base（法兰在基座下的位姿）" },
  { value: "base_to_flange", label: "base_to_flange（基座在法兰下的位姿）" },
];
const sid = (): string => sessions.currentId ?? "";
const base = (): string => `/api/sessions/${sid()}/hand_eye`;
const consistent = computed(() => poseCount.value !== null && poseCount.value === samples.value.length && poseCount.value >= 3);

async function load(): Promise<void> {
  config.value = await api<HandEyeConfig>(`${base()}/config`);
  samples.value = await api<SampleRecord[]>(`${base()}/samples`);
  if (config.value.pose_text.trim()) await savePoses(config.value.pose_text);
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

async function savePoses(text: string): Promise<void> {
  try {
    const result = await api<HandEyeConfig & { pose_count: number }>(`${base()}/poses`, { method: "PUT", body: JSON.stringify({ text }) });
    poseCount.value = result.pose_count;
    poseError.value = "";
  } catch (err) {
    poseCount.value = null;
    poseError.value = err instanceof Error ? err.message : String(err);
  }
}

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
    const result = await api<{ pose_count: number; pose_text: string }>(`${base()}/sample-data`, {
      method: "POST",
      body: JSON.stringify({ hand_eye_type: config.value?.hand_eye_type ?? "eye_in_hand", seed: sampleSeed.value }),
    });
    config.value = await api<HandEyeConfig>(`${base()}/config`);
    samples.value = await api<SampleRecord[]>(`${base()}/samples`);
    poseCount.value = result.pose_count;
  }, `已加载示例（seed ${sampleSeed.value}）：${poseCount.value} 组位姿与对应图像，位姿文本已填入`);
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
  }, `已上传 ${files.length} 张图像（按位姿顺序添加）`);
}

async function removeSample(id: string): Promise<void> {
  await api(`${base()}/samples/${id}`, { method: "DELETE" });
  samples.value = samples.value.filter((item) => item.id !== id);
}

async function calibrate(): Promise<void> {
  running.value = true;
  message.value = "";
  try {
    const meta = await jobs.run<ResultMeta>("hand_eye.calibrate", { session_id: sid() });
    workspace.selectResult("hand_eye", meta.id);
    resultVersion.value += 1;
    samples.value = await api<SampleRecord[]>(`${base()}/samples`);
    message.value = "手眼标定完成：右侧“本次结果”可查看手眼矩阵与各法兰位姿";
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
    if (!capture || capture.module !== "hand_eye") return;
    await report(() => importPaths([capture.path]), capture.detection.ok ? "已把拍照帧追加为最后一个位姿的图像" : `已追加，但该帧未检测到标定板：${capture.detection.message}`);
  },
);

onMounted(async () => {
  await load();
  await nextTick();
  saveEnabled.value = true;
});
</script>

<template>
  <div v-if="config" class="hand-eye">
    <NeuCard title="拓扑、方法与内参" subtitle="手眼标定必须有内参：引用张氏结果或手动粘贴">
      <div class="hand-eye__row">
        <NeuSelect v-model="config.hand_eye_type" :options="TYPES" label="相机拓扑" class="hand-eye__grow" />
        <NeuSelect v-model="config.method" :options="METHODS" label="求解方法" class="hand-eye__grow" />
        <NeuSelect v-model="config.rotation_format" :options="FORMATS" label="位姿旋转格式" class="hand-eye__grow" />
        <NeuSelect v-model="config.pose_convention" :options="CONVENTIONS" label="位姿方向" class="hand-eye__grow" />
      </div>
      <BoardEditor v-model="config.board" />
      <IntrinsicsSourceEditor v-model="config.intrinsics_source" :session-id="sid()" label="内参（必需）" />
    </NeuCard>

    <NeuCard title="机器人位姿" subtitle="每行一个位姿：x y z + 旋转；顺序与下方图像顺序一一对应">
      <NeuTextarea
        :model-value="config.pose_text"
        :rows="8"
        placeholder="x y z qx qy qz qw"
        label="粘贴位姿文本（支持空格 / 逗号 / Tab 分隔）"
        @update:model-value="((config.pose_text = $event), savePoses($event))"
      />
      <p v-if="poseError" class="hand-eye__error" data-testid="pose-error">{{ poseError }}</p>
      <p v-else-if="poseCount !== null" class="hand-eye__hint">已解析 {{ poseCount }} 个位姿。</p>
    </NeuCard>

    <NeuCard title="各位姿的标定板图像" subtitle="第 i 张图对应位姿文本第 i 行">
      <template #actions>
        <NeuButton size="sm" variant="primary" data-testid="load-sample" @click="loadSampleData">加载示例</NeuButton>
        <NeuButton size="sm" data-testid="next-sample" @click="nextSampleSet">换一组</NeuButton>
      </template>
      <div class="hand-eye__row">
        <NeuButton size="sm" @click="pickerOpen = true">按顺序导入图像…</NeuButton>
        <NeuButton size="sm" @click="fileInput?.click()">按顺序上传图像…</NeuButton>
        <input ref="fileInput" type="file" accept="image/*" multiple hidden @change="upload" />
        <span class="hand-eye__hint">{{ samples.length }} 张图{{ poseCount !== null ? ` / ${poseCount} 个位姿` : "" }}</span>
      </div>
      <div class="hand-eye__table-wrap">
        <table class="neu-table" data-testid="hand-eye-samples">
          <thead><tr><th>#</th><th>图像</th><th>检测</th><th></th></tr></thead>
          <tbody>
            <tr v-for="(item, index) in samples" :key="item.id">
              <td>{{ index + 1 }}</td>
              <td :title="item.path">{{ item.name }}</td>
              <td>
                <span v-if="item.ok === null" class="neu-badge is-muted">未检测</span>
                <span v-else-if="item.ok" class="neu-badge is-success">检测到</span>
                <span v-else class="neu-badge is-danger">{{ item.message || "未检测到" }}</span>
              </td>
              <td><NeuButton size="sm" variant="danger" @click="removeSample(item.id)">移除</NeuButton></td>
            </tr>
            <tr v-if="!samples.length"><td colspan="4" class="hand-eye__hint">还没有图像。</td></tr>
          </tbody>
        </table>
      </div>
      <div class="hand-eye__row">
        <NeuButton variant="primary" :loading="running" :disabled="!consistent" data-testid="calibrate" @click="calibrate">开始手眼标定</NeuButton>
        <span v-if="!consistent" class="hand-eye__hint">需要至少 3 个位姿，且图像数量与位姿数量一致。</span>
        <NeuProgress v-if="jobs.active" :value="jobs.active.progress" :label="jobs.active.message" class="hand-eye__grow" />
      </div>
    </NeuCard>

    <ResultList :session-id="sid()" module="hand_eye" :selected="workspace.selectedResult.hand_eye" :refresh-key="resultVersion" @select="workspace.selectResult('hand_eye', $event?.id ?? null)">
      <template #values>
        <ResultValues :session-id="sid()" module="hand_eye" :selected="workspace.selectedResult.hand_eye" />
      </template>
    </ResultList>
    <p v-if="message" class="hand-eye__message" data-testid="hand-eye-message">{{ message }}</p>
    <PathPicker :open="pickerOpen" mode="files" @close="pickerOpen = false" @select="report(() => importPaths($event), `已导入 ${$event.length} 张图像`)" />
  </div>
</template>

<style scoped>
.hand-eye {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
}

.hand-eye__row {
  display: flex;
  gap: var(--spacing-8);
  align-items: flex-end;
  flex-wrap: wrap;
}

.hand-eye__grow {
  flex: 1;
  min-width: 170px;
}

.hand-eye__hint,
.hand-eye__error {
  margin: 0;
  font-size: var(--text-body);
}

.hand-eye__hint {
  color: var(--color-text-muted);
}

.hand-eye__error {
  color: var(--color-coral);
}

.hand-eye__table-wrap {
  /* 同上：位姿图像表不设内层纵向滚动，避免滚动陷阱。 */
  overflow-x: auto;
}

.hand-eye__message {
  margin: 0;
  padding: 10px 14px;
  border-radius: 8px;
  box-shadow: var(--shadow-inset-soft);
}
</style>

