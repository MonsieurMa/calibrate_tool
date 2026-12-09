<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useCameraStore } from "../stores/camera";
import { useSessionStore } from "../stores/session";
import { useUserStore } from "../stores/user";
import { useWorkspaceStore } from "../stores/workspace";
import PathPicker from "../components/PathPicker.vue";
import NeuButton from "../ui/NeuButton.vue";
import NeuCard from "../ui/NeuCard.vue";
import NeuInput from "../ui/NeuInput.vue";
import NeuSelect from "../ui/NeuSelect.vue";

const camera = useCameraStore();
const sessions = useSessionStore();
const user = useUserStore();
const workspace = useWorkspaceStore();
const pickerOpen = ref(false);
const notice = ref("");
const deviceKey = ref("");

const deviceOptions = computed(() =>
  camera.devices.map((device, index) => ({
    value: String(index),
    label: `${device.kind === "genicam" ? "工业相机" : device.kind === "opencv" ? "普通相机" : "模拟"}：${device.label || `#${device.index}`}`,
  })),
);

const overlayPoints = computed(() => camera.previewHeader?.overlay.points ?? []);
const overlayMessage = computed(() => camera.previewHeader?.overlay.message ?? "");
const metrics = computed(() => {
  const overlay = camera.previewHeader?.overlay;
  if (!overlay || !overlay.ok) return "";
  return `清晰度 ${overlay.sharpness?.toFixed(1) ?? "-"} · 面积 ${(overlay.area_ratio ?? 0).toFixed(3)} · 分布 ${(overlay.spread ?? 0).toFixed(2)} · ${
    overlay.accepted ? "可用作候选" : overlay.rejection_reason ?? "质量不达标"
  }`;
});

function selectDevice(index: string): void {
  deviceKey.value = index;
  camera.selected = camera.devices[Number(index)] ?? null;
}

async function start(): Promise<void> {
  notice.value = "";
  if (!camera.selected && camera.devices.length) selectDevice("0");
  if (!camera.selected) {
    notice.value = "没有可用相机：请检查连接、CTI 目录，或点“刷新设备”。";
    return;
  }
  await camera.lease(camera.selected);
  if (camera.error) notice.value = camera.error;
}

async function capture(): Promise<void> {
  notice.value = "";
  if (!sessions.currentId) {
    notice.value = "请先选择或新建会话";
    return;
  }
  if (!camera.status.mine) {
    notice.value = "请先启动实时流，再点击拍照";
    return;
  }
  try {
    const info = await camera.capture(sessions.currentId);
    workspace.emitCapture({ module: workspace.activeModule, path: info.path, detection: info.detection });
    notice.value = info.detection.ok ? `已拍照：识别到 ${info.detection.points.length} 个点，已交给当前模块` : `已拍照，但当前帧未识别到标定板：${info.detection.message}`;
  } catch (err) {
    notice.value = err instanceof Error ? err.message : String(err);
  }
}

async function saveCti(): Promise<void> {
  try {
    await camera.saveCti(camera.ctiDirs);
    await camera.loadDevices();
    notice.value = "CTI 目录已更新，设备列表已刷新";
  } catch (err) {
    notice.value = err instanceof Error ? err.message : String(err);
  }
}

onMounted(async () => {
  await Promise.all([camera.refreshStatus(), camera.loadDevices(), camera.loadCti()]);
  if (camera.devices.length) selectDevice("0");
  camera.startPolling();
});
</script>

<template>
  <NeuCard title="相机" subtitle="实时流只做预览；点“拍照”才把这一帧交给当前模块">
    <template #actions>
      <span v-if="camera.status.mine" class="neu-badge is-success">占用中</span>
      <span v-else-if="camera.status.leased_by" class="neu-badge is-danger">被 {{ camera.status.leased_by }} 占用</span>
      <span v-else class="neu-badge is-muted">空闲</span>
    </template>
    <div class="camera-panel">
      <div class="camera-panel__row">
        <NeuSelect
          v-if="camera.devices.length"
          :model-value="deviceKey"
          :options="deviceOptions"
          label="设备（服务端共享）"
          class="camera-panel__device"
          @update:model-value="selectDevice"
        />
        <span v-else class="camera-panel__hint">未发现设备</span>
        <NeuButton size="sm" :disabled="camera.status.mine" @click="camera.loadDevices().then(() => selectDevice('0'))">刷新设备</NeuButton>
        <NeuButton v-if="!camera.status.mine" variant="primary" size="sm" :loading="camera.busy" data-testid="start-stream" @click="start">启动实时流</NeuButton>
        <template v-else>
          <NeuButton variant="primary" size="sm" data-testid="capture" @click="capture">拍照</NeuButton>
          <NeuButton size="sm" @click="camera.release()">停止</NeuButton>
        </template>
      </div>
      <div class="camera-panel__preview neu-inset" data-testid="preview">
        <template v-if="camera.previewUrl">
          <img :src="camera.previewUrl" alt="实时预览" class="camera-panel__image" />
          <svg
            v-if="camera.previewHeader"
            class="camera-panel__overlay"
            :viewBox="`0 0 ${camera.previewHeader.w} ${camera.previewHeader.h}`"
            preserveAspectRatio="xMidYMid meet"
          >
            <g>
              <circle v-for="(point, index) in overlayPoints" :key="index" :cx="point[0]" :cy="point[1]" :r="camera.previewHeader.w / 160" fill="#6d5dfc" fill-opacity="0.85" stroke="#ffffff" :stroke-width="camera.previewHeader.w / 640" />
            </g>
          </svg>
        </template>
        <div v-else class="camera-panel__placeholder">
          <p v-if="camera.status.leased_by && !camera.status.mine">
            相机被 <strong>{{ camera.status.leased_by }}</strong>（{{ camera.status.leased_by_ip }}）占用。
          </p>
          <p v-else>启动实时流后在这里预览。</p>
          <NeuButton v-if="camera.status.leased_by && !camera.status.mine" size="sm" data-testid="retry-lease" @click="start">重试</NeuButton>
        </div>
      </div>
      <div class="camera-panel__status">
        <span>{{ overlayMessage }}</span>
        <span v-if="metrics" class="camera-panel__metrics">{{ metrics }}</span>
      </div>
      <p v-if="notice || camera.error" class="camera-panel__notice" data-testid="camera-notice">{{ notice || camera.error }}</p>
      <p v-if="user.user" class="camera-panel__hint">
        {{ user.user.nickname }} · 预览为压缩帧，拍照保存的是相机位深原始 BMP
      </p>
      <details class="camera-panel__advanced">
        <summary>CTI 目录（GenTL producer，服务端路径，用 ; 分隔多个）</summary>
        <div class="camera-panel__row">
          <NeuInput v-model="camera.ctiDirs" placeholder="C:\Program Files\MVS\Runtime\Win64_x64" class="camera-panel__device" />
          <NeuButton size="sm" @click="pickerOpen = true">浏览…</NeuButton>
          <NeuButton size="sm" :disabled="camera.status.leased_by !== null" @click="saveCti">保存</NeuButton>
        </div>
        <p class="camera-panel__hint">更换厂商 CTI 后无需重新打包；有人在占用相机时不能修改。</p>
      </details>
    </div>
    <PathPicker :open="pickerOpen" mode="dir" @close="pickerOpen = false" @select="((paths) => (camera.ctiDirs = paths[0] ?? camera.ctiDirs))" />
  </NeuCard>
</template>

<style scoped>
.camera-panel {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-8);
}

.camera-panel__row {
  display: flex;
  gap: var(--spacing-8);
  align-items: flex-end;
  flex-wrap: wrap;
}

.camera-panel__device {
  flex: 1;
  min-width: 220px;
}

.camera-panel__preview {
  position: relative;
  aspect-ratio: 4 / 3;
  max-height: 46vh;
  margin: 0;
  padding: 0;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}

.camera-panel__image,
.camera-panel__overlay {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.camera-panel__overlay {
  pointer-events: none;
}

.camera-panel__placeholder {
  color: var(--color-text-muted);
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--spacing-8);
}

.camera-panel__placeholder p {
  margin: 0;
}

.camera-panel__status {
  display: flex;
  justify-content: space-between;
  gap: var(--spacing-16);
  font-size: var(--text-body);
  color: var(--color-text-muted);
}

.camera-panel__notice {
  margin: 0;
  padding: 8px 12px;
  border-radius: 8px;
  box-shadow: var(--shadow-inset-soft);
  color: var(--color-text);
}

.camera-panel__hint {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-label);
}

.camera-panel__advanced summary {
  cursor: pointer;
  color: var(--color-text-muted);
  font-size: var(--text-body);
}

.camera-panel__advanced[open] > *:not(summary) {
  margin-top: var(--spacing-8);
}
</style>

