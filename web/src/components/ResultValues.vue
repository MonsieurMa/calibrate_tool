<script setup lang="ts">
import { ref, watch } from "vue";
import { api } from "../api/client";
import type { ResultMeta, ResultValueEntry } from "../api/types";
import NeuButton from "../ui/NeuButton.vue";

const props = defineProps<{ sessionId: string; module: string; selected: string | null }>();
const entries = ref<ResultValueEntry[]>([]);
const meta = ref<ResultMeta | null>(null);
const error = ref("");
const copiedKey = ref("");

/** 结果字段保留原始 key 用于复制；界面显示中英双语名称。 */
const FIELD_LABELS: Record<string, string> = {
  schema_version: "格式版本 v",
  created_at: "创建时间",
  tool_version: "工具版本",
  calibration_type: "标定类型",
  reprojection_error: "重投影误差 RMS",
  distortion_model: "畸变模型",
  board_config: "标定板配置",
  sample_count: "样本数 N",
  pair_count: "图像对数 N",
  intrinsics_mode: "内参模式",
  frame_size: "图像尺寸 W×H",
  sample_paths: "样本路径",
  camera_matrix: "内参矩阵 K",
  new_camera_matrix: "新内参矩阵 K'",
  distortion_coefficients: "畸变系数 D",
  rvecs: "旋转向量 r",
  tvecs: "平移向量 t",
  per_view_errors: "每视图误差 eᵢ",
  homography: "单应矩阵 H",
  inverse_homography: "逆单应矩阵 H⁻¹",
  mapping: "映射方向",
  unit: "坐标单位",
  image_points: "图像点 p",
  fit_image_points: "去畸变图像点 p'",
  platform_points: "平台点 P",
  residuals: "平台残差 e",
  undistorted: "去畸变标记",
  left_camera_matrix: "左内参矩阵 K_L",
  right_camera_matrix: "右内参矩阵 K_R",
  left_distortion: "左畸变系数 D_L",
  right_distortion: "右畸变系数 D_R",
  rotation: "旋转矩阵 R",
  translation: "平移向量 T",
  essential_matrix: "本质矩阵 E",
  fundamental_matrix: "基础矩阵 F",
  rectification_left: "左校正旋转 R₁",
  rectification_right: "右校正旋转 R₂",
  projection_left: "左校正投影矩阵 P₁",
  projection_right: "右校正投影矩阵 P₂",
  q_matrix: "视差深度矩阵 Q",
  left_rectify_maps: "左校正映射 M_L",
  right_rectify_maps: "右校正映射 M_R",
  pairs: "双目图像对",
  hand_eye_type: "手眼拓扑",
  method: "求解方法",
  input_pose_convention: "输入位姿方向",
  pose_convention: "位姿方向",
  inverse_rotation: "逆旋转矩阵 X⁻¹_R",
  inverse_translation: "逆平移向量 X⁻¹_t",
  target_poses: "标定板位姿 O",
  robot_poses: "机器人位姿 F",
  rotation_error_deg: "AX=XB 旋转残差 δR",
  translation_error_mm: "AX=XB 平移残差 δt",
  rotation_error_deg_max: "最大旋转残差 δR_max",
  translation_error_mm_max: "最大平移残差 δt_max",
};

const KIND_LABELS: Record<ResultValueEntry["kind"], string> = {
  scalar: "标量",
  vector: "向量",
  matrix: "矩阵",
  json: "JSON 数据",
};

function fieldLabel(key: string): string {
  return FIELD_LABELS[key] ?? key;
}

function kindLabel(kind: ResultValueEntry["kind"]): string {
  return KIND_LABELS[kind];
}

async function load(): Promise<void> {
  entries.value = [];
  meta.value = null;
  error.value = "";
  if (!props.selected || !props.sessionId) return;
  try {
    const body = await api<{ meta: ResultMeta; entries: ResultValueEntry[] }>(
      `/api/sessions/${props.sessionId}/results/${props.selected}/values`,
    );
    meta.value = body.meta;
    entries.value = body.entries;
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err);
  }
}

watch(() => [props.selected, props.sessionId], load, { immediate: true });

async function copyText(text: string, key: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // 局域网 http 不是安全上下文，Clipboard API 不可用时退回 execCommand。
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    document.execCommand("copy");
    textarea.remove();
  }
  copiedKey.value = key;
  window.setTimeout(() => {
    if (copiedKey.value === key) copiedKey.value = "";
  }, 1500);
}

function copyAll(): void {
  const text = entries.value.map((entry) => `${entry.key}:\n${entry.text}`).join("\n\n");
  void copyText(text, "*");
}
</script>

<template>
  <section
    v-if="selected"
    class="values"
    data-testid="result-values-panel"
  >
    <header class="values__card-header">
      <div>
        <h4>{{ meta ? `结果数值 Result Values · ${meta.title}` : "结果数值 Result Values" }}</h4>
        <p>点“复制”可粘贴到 Excel / MATLAB / 脚本；矩阵按行、Tab 分隔 · Click “Copy” to paste into Excel / MATLAB / scripts; matrices are row-separated by tabs</p>
      </div>
      <NeuButton size="sm" variant="primary" data-testid="copy-all" @click="copyAll">
        {{ copiedKey === "*" ? "已复制" : "复制全部" }}
      </NeuButton>
    </header>
    <p v-if="error" class="values__error">{{ error }}</p>
    <div v-else-if="entries.length" class="values__list" data-testid="result-values">
      <section v-for="entry in entries" :key="entry.key" class="values__entry">
        <header class="values__header">
          <div class="values__label">
            <span>{{ fieldLabel(entry.key) }}</span>
            <code>{{ entry.key }}</code>
          </div>
          <span class="values__kind">{{ kindLabel(entry.kind) }}</span>
          <NeuButton size="sm" :data-testid="`copy-${entry.key}`" @click="copyText(entry.text, entry.key)">
            {{ copiedKey === entry.key ? "已复制" : "复制" }}
          </NeuButton>
        </header>
        <pre class="values__text neu-inset">{{ entry.text }}</pre>
      </section>
    </div>
    <p v-else class="values__hint">正在读取结果数值…</p>
  </section>
</template>

<style scoped>
.values {
  padding-top: var(--spacing-8);
  border-top: 1px solid rgb(184 188 194 / 35%);
}

.values__card-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--spacing-16);
  margin-bottom: var(--spacing-16);
}

.values__card-header h4 {
  margin: 0;
  font-size: var(--text-body-lg);
  font-weight: 500;
}

.values__card-header p {
  margin: 2px 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-label);
}

.values__list {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-8);
}

.values__entry {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.values__header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--spacing-8);
}

.values__label {
  display: flex;
  align-items: baseline;
  gap: 5px;
  min-width: 0;
}

.values__label > span {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--color-blurple);
  white-space: nowrap;
}

.values__label > code {
  color: var(--color-text-muted);
  font-family: ui-monospace, Consolas, monospace;
  font-size: 10px;
  line-height: 1;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.values__kind {
  color: var(--color-text-muted);
  font-size: var(--text-label);
  white-space: nowrap;
}

.values__text {
  margin: 0;
  padding: 8px 12px;
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: none;
  overflow: visible;
  user-select: text;
}

.values__hint,
.values__error {
  margin: 0;
  font-size: var(--text-body);
}

.values__hint {
  color: var(--color-text-muted);
}

.values__error {
  color: var(--color-coral);
}
</style>
