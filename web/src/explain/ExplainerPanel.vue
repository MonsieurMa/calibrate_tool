<script setup lang="ts">
import { computed, ref, watch } from "vue";
import * as THREE from "three";
import { api, apiBlob, apiFetchBlob } from "../api/client";
import type { Process } from "../api/types";
import CameraOpticsDiagram from "../components/CameraOpticsDiagram.vue";
import FramesDiagram from "../components/FramesDiagram.vue";
import { useSessionStore } from "../stores/session";
import { useWorkspaceStore } from "../stores/workspace";
import Scene3D from "../three/Scene3D.vue";
import type { ViewPreset } from "../three/opencv";
import { demoImageCanvas, intrinsicsFromMatrix, proceduralChecker, type BoardSpec, type Pose } from "../three/opencv";
import { DEFAULT_SCENE_LAYERS, handEyeScene, monoScene, ninePointScene, stereoScene, type SceneLayerState, type SceneSetup } from "../three/scenes";
import ProcessView from "./ProcessView.vue";
import { PRINCIPLES } from "./principle";
import NeuButton from "../ui/NeuButton.vue";
import NeuCard from "../ui/NeuCard.vue";
import NeuInput from "../ui/NeuInput.vue";
import NeuRange from "../ui/NeuRange.vue";
import NeuTabs from "../ui/NeuTabs.vue";
import NeuToggle from "../ui/NeuToggle.vue";
import katex from "katex";
import "katex/dist/katex.min.css";

const props = defineProps<{ module: string }>();
const sessions = useSessionStore();
const workspace = useWorkspaceStore();

const TABS = [
  { id: "principle", label: "原理" },
  { id: "calibration", label: "标定计算过程" },
  { id: "application", label: "应用计算过程" },
];
const tab = ref("principle");
const mode = ref<"demo" | "result">("demo");
const viewIndex = ref(0);
const scene3dRef = ref<InstanceType<typeof Scene3D> | null>(null);
const demoFx = ref(1216);
const demoK1 = ref(-0.25);
const demoTiltX = ref(22);
const demoTiltY = ref(28);
const note = ref("");

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const resultData = ref<Record<string, any> | null>(null);
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const groundTruth = ref<Record<string, any> | null>(null);
const calibrationProcess = ref<Process | null>(null);
const applicationProcess = ref<Process | null>(null);
const boardTexture = ref<THREE.Texture | null>(null);
const imageTexture = ref<THREE.Texture | null>(null);
const rightTexture = ref<THREE.Texture | null>(null);
const busy = ref(false);

const applicationForm = ref<Record<string, string>>({});
const layers = ref<SceneLayerState>({ ...DEFAULT_SCENE_LAYERS });
const activeLayers = computed<SceneLayerState>(() => ({ ...layers.value }));
const traceProcess = ref<Process | null>(null);
const principle = computed(() => PRINCIPLES[props.module] ?? PRINCIPLES.mono);
const frameVariant = computed(() => {
  if (props.module === "nine_point") return "nine" as const;
  if (props.module === "stereo") return "stereo" as const;
  if (props.module === "hand_eye") return "hand_eye" as const;
  return "chain4" as const;
});
const selectedId = computed(() => workspace.selectedResult[props.module] ?? null);
const sid = (): string => sessions.currentId ?? "";
const base = (): string => `/api/sessions/${sid()}/${props.module}`;

const DEMO_BOARD: BoardSpec = { kind: "chessboard", rows: 6, cols: 9, square_size_mm: 20 };
const DEMO_SIZE: [number, number] = [1280, 960];

const boardSpec = computed<BoardSpec>(() => {
  const board = resultData.value?.board_config as Partial<BoardSpec> | undefined;
  if (!board || !board.kind) return DEMO_BOARD;
  return { kind: board.kind, rows: Number(board.rows), cols: Number(board.cols), square_size_mm: Number(board.square_size_mm) };
});

function latex(formula: string): string {
  return katex.renderToString(formula, { throwOnError: false, displayMode: true });
}

/** 讲解正文只支持 **粗体** 一种标记，避免引入 markdown 依赖。 */
function bodySegments(text: string): { text: string; bold: boolean }[] {
  const segments: { text: string; bold: boolean }[] = [];
  let last = 0;
  for (const match of text.matchAll(/\*\*(.+?)\*\*/g)) {
    const start = match.index ?? 0;
    if (start > last) segments.push({ text: text.slice(last, start), bold: false });
    segments.push({ text: match[1], bold: true });
    last = start + match[0].length;
  }
  if (last < text.length) segments.push({ text: text.slice(last), bold: false });
  return segments;
}

async function textureFrom(blob: Blob): Promise<THREE.Texture> {
  const url = URL.createObjectURL(blob);
  try {
    return await new THREE.TextureLoader().loadAsync(url);
  } finally {
    URL.revokeObjectURL(url);
  }
}

async function loadResult(): Promise<void> {
  resultData.value = null;
  groundTruth.value = null;
  calibrationProcess.value = null;
  applicationProcess.value = null;
  boardTexture.value = null;
  imageTexture.value = null;
  rightTexture.value = null;
  if (!selectedId.value) return;
  busy.value = true;
  note.value = "";
  try {
    const response = await api<{ data: Record<string, unknown> }>(`/api/sessions/${sid()}/results/${selectedId.value}`);
    resultData.value = response.data;
    try {
      calibrationProcess.value = await api<Process>(`${base()}/results/${selectedId.value}/explain`);
    } catch {
      calibrationProcess.value = null;
    }
    try {
      groundTruth.value = await api<Record<string, unknown>>(`/api/sessions/${sid()}/ground-truth`);
    } catch {
      groundTruth.value = null;
    }
  } catch (err) {
    note.value = err instanceof Error ? err.message : String(err);
  } finally {
    busy.value = false;
  }
  await loadTextures();
  await loadApplication();
}

async function loadTextures(): Promise<void> {
  boardTexture.value = null;
  imageTexture.value = null;
  rightTexture.value = null;
  const data = resultData.value;
  if (!data) return;
  try {
    if (props.module === "mono") {
      const path = (data.sample_paths as string[] | undefined)?.[viewIndex.value];
      if (path) {
        const [board, image] = await Promise.all([
          apiBlob(`${base().replace(`/${props.module}`, "")}/board-texture`, { path, board: data.board_config }),
          apiBlob(`${base().replace(`/${props.module}`, "")}/image/preview`, { path, max_side: 1024 }),
        ]);
        boardTexture.value = await textureFrom(board);
        imageTexture.value = await textureFrom(image);
      }
    } else if (props.module === "stereo") {
      const pair = (data.pairs as { left: string; right: string }[] | undefined)?.[viewIndex.value];
      if (pair) {
        const root = base().replace(`/${props.module}`, "");
        const [board, left, right] = await Promise.all([
          apiBlob(`${root}/board-texture`, { path: pair.left, board: data.board_config }),
          apiBlob(`${root}/image/preview`, { path: pair.left, max_side: 1024 }),
          apiBlob(`${root}/image/preview`, { path: pair.right, max_side: 1024 }),
        ]);
        boardTexture.value = await textureFrom(board);
        imageTexture.value = await textureFrom(left);
        rightTexture.value = await textureFrom(right);
      }
    } else if (props.module === "hand_eye") {
      const path = (data.sample_paths as string[] | undefined)?.[viewIndex.value];
      if (path) {
        const root = base().replace(`/${props.module}`, "");
        const [board, image] = await Promise.all([
          apiBlob(`${root}/board-texture`, { path, board: data.board_config }),
          apiBlob(`${root}/image/preview`, { path, max_side: 1024 }),
        ]);
        boardTexture.value = await textureFrom(board);
        imageTexture.value = await textureFrom(image);
      }
    } else if (props.module === "nine_point" && data.image_path) {
      const root = base().replace(`/${props.module}`, "");
      const image = await apiBlob(`${root}/image/preview`, { path: data.image_path, max_side: 1024 });
      imageTexture.value = await textureFrom(image);
    }
  } catch (err) {
    note.value = `贴图加载失败（3D 仍可用程序化标定板显示）：${err instanceof Error ? err.message : String(err)}`;
  }
}

function poseFromArray(rvec: unknown, tvec: unknown): Pose {
  const r = Array.isArray(rvec) ? rvec.flat(2).map(Number) : [0, 0, 0];
  const t = Array.isArray(tvec) ? tvec.flat(2).map(Number) : [0, 0, 500];
  return { rvec: r.slice(0, 3), tvec: t.slice(0, 3) };
}

function demoPose(): Pose {
  const ax = (demoTiltX.value * Math.PI) / 180;
  const ay = (demoTiltY.value * Math.PI) / 180;
  const rx = [[1, 0, 0], [0, Math.cos(ax), -Math.sin(ax)], [0, Math.sin(ax), Math.cos(ax)]];
  const ry = [[Math.cos(ay), 0, Math.sin(ay)], [0, 1, 0], [-Math.sin(ay), 0, Math.cos(ay)]];
  const r = rx.map((row) => ry[0].map((_, c) => row[0] * ry[0][c] + row[1] * ry[1][c] + row[2] * ry[2][c]));
  const trace = r[0][0] + r[1][1] + r[2][2];
  const angle = Math.acos(Math.min(1, Math.max(-1, (trace - 1) / 2)));
  const axis = angle > 1e-9 ? [(r[2][1] - r[1][2]) / (2 * Math.sin(angle)), (r[0][2] - r[2][0]) / (2 * Math.sin(angle)), (r[1][0] - r[0][1]) / (2 * Math.sin(angle))] : [0, 0, 1];
  return { rvec: axis.map((item) => item * angle), tvec: [-90, -60, 330] };
}

function applyScenePreset(preset: ViewPreset): void {
  scene3dRef.value?.applyPreset(preset);
}

const sceneSetup = computed<SceneSetup | null>(() => {
  const data = mode.value === "result" ? resultData.value : null;
  const demoImageTexture = proceduralChecker(boardSpec.value);
  const k = data?.camera_matrix ? intrinsicsFromMatrix(data.camera_matrix as number[][]) : { fx: demoFx.value, fy: demoFx.value, cx: DEMO_SIZE[0] / 2, cy: DEMO_SIZE[1] / 2 };
  const size = ((Array.isArray(data?.frame_size) ? data.frame_size : DEMO_SIZE) as number[]).slice(0, 2) as [number, number];
  if (props.module === "mono") {
    const poses = data?.rvecs as unknown[] | undefined;
    const index = Math.min(viewIndex.value, Math.max(0, (poses?.length ?? 1) - 1));
    const pose = poses ? poseFromArray(poses[index], (data?.tvecs as unknown[])[index]) : demoPose();
    const truth = groundTruth.value?.rvecs ? poseFromArray((groundTruth.value.rvecs as unknown[])[index], (groundTruth.value.tvecs as unknown[])[index]) : null;
    // 演示模式图像面：按演示 K、畸变、位姿渲染标定板成像；结果模式用真实照片，不动。
    let demoCanvas: HTMLCanvasElement | null = null;
    let demoImage: THREE.Texture | null = null;
    if (!data) {
      demoCanvas = demoImageCanvas(k, [demoK1.value, 0, 0, 0, 0], pose, boardSpec.value, size[0], size[1]);
      demoImage = new THREE.CanvasTexture(demoCanvas);
      demoImage.colorSpace = THREE.SRGBColorSpace;
    }
    return monoScene({
      k,
      distortion: data?.distortion_coefficients ? (data.distortion_coefficients as number[]) : [demoK1.value, 0, 0, 0, 0],
      distortionModel: (data?.distortion_model as string | undefined) ?? "standard_5",
      width: size[0],
      height: size[1],
      board: boardSpec.value,
      pose,
      truthPose: truth,
      boardTexture: data ? boardTexture.value : proceduralChecker(boardSpec.value),
      imageTexture: data ? imageTexture.value : demoImage,
      imageCanvas: demoCanvas,
      layers: activeLayers.value,
      poses: poses ? (poses as unknown[]).map((_, index) => poseFromArray((data?.rvecs as unknown[])[index], (data?.tvecs as unknown[])[index])) : [],
      selectedPose: index,
      tracePoint: [40, 60, 0],
    });
  }
  if (props.module === "nine_point") {
    const points = data?.image_points as [number, number][] | undefined;
    const imagePoints = points ?? [
      [340, 300], [640, 300], [940, 300],
      [340, 480], [640, 480], [940, 480],
      [340, 660], [640, 660], [940, 660],
    ];
    return ninePointScene({
      width: size[0],
      height: size[1],
      imagePoints,
      platformPoints: (data?.platform_points as [number, number][] | undefined) ?? [
        [0, 0], [50, 0], [100, 0],
        [0, 50], [50, 50], [100, 50],
        [0, 100], [50, 100], [100, 100],
      ],
      homography: data?.homography ?? null,
      imageTexture: imageTexture.value ?? demoImageTexture,
      layers: activeLayers.value,
      tracePixel: [640, 480],
    });
  }
  if (props.module === "stereo") {
    const poses = data?.rvecs as unknown[] | undefined;
    const index = Math.min(viewIndex.value, Math.max(0, (poses?.length ?? 1) - 1));
    const leftK = data?.left_camera_matrix
      ? intrinsicsFromMatrix(data.left_camera_matrix as number[][])
      : k;
    const rightK = data?.right_camera_matrix ? intrinsicsFromMatrix(data.right_camera_matrix as number[][]) : k;
    return stereoScene({
      leftK,
      rightK,
      leftDistortion: (data?.left_distortion as number[] | undefined) ?? [0, 0, 0, 0, 0],
      rightDistortion: (data?.right_distortion as number[] | undefined) ?? [0, 0, 0, 0, 0],
      distortionModel: (data?.distortion_model as string | undefined) ?? "standard_5",
      width: size[0],
      height: size[1],
      rotation: (data?.rotation as number[][]) ?? [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
      translation: ((data?.translation as number[]) ?? []).length === 3 ? ((data?.translation as number[]).flat?.() as number[]) : (Array.isArray(data?.translation) ? (data.translation as number[][]).map((row) => row[0]) : [-60, 0, 0]),
      board: boardSpec.value,
      pose: poses ? poseFromArray(poses[index], (data?.tvecs as unknown[])[index]) : demoPose(),
      boardTexture: data ? boardTexture.value : proceduralChecker(boardSpec.value),
      leftTexture: data ? imageTexture.value : demoImageTexture,
      rightTexture: data ? rightTexture.value : demoImageTexture,
      layers: activeLayers.value,
      rectification: {
        leftRotation: (data?.rectification_left as number[][]) ?? [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        rightRotation: (data?.rectification_right as number[][]) ?? [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        baseline: Math.min(110, Math.max(45, Math.abs(((data?.translation as number[]) ?? [-60, 0, 0])[0]))),
      },
      cornerIndex: 0,
    });
  }
  const robot = (data?.robot_poses as { rotation: number[][]; translation: number[] }[] | undefined) ?? [
    { rotation: [[1, 0, 0], [0, 1, 0], [0, 0, 1]], translation: [0, 0, 0] },
    { rotation: [[0, 1, 0], [-1, 0, 0], [0, 0, 1]], translation: [120, 40, 0] },
    { rotation: [[1, 0, 0], [0, 0, -1], [0, 1, 0]], translation: [-60, 110, 30] },
  ];
  return handEyeScene({
    k,
    width: size[0],
    height: size[1],
    handEyeType: (data?.hand_eye_type as "eye_in_hand" | "eye_to_hand") ?? "eye_in_hand",
    x: { rotation: (data?.rotation as number[][]) ?? [[1, 0, 0], [0, 1, 0], [0, 0, 1]], translation: Array.isArray(data?.translation) ? (data.translation as number[][]).map((row) => row[0]) : [40, -30, 60] },
    robotPoses: robot,
    targetPoses: ((data?.target_poses as Pose[] | undefined) ?? [demoPose()]).map((pose) => poseFromArray(pose.rvec, pose.tvec)),
    board: boardSpec.value,
    boardTexture: data ? boardTexture.value : proceduralChecker(boardSpec.value),
    imageTexture: data ? imageTexture.value : demoImageTexture,
    layers: activeLayers.value,
    selectedPose: viewIndex.value,
    tracePoint: [1, 2, 3],
  });
});

const APPLICATION_FIELDS: Record<string, { key: string; label: string; default: (data: Record<string, unknown> | null) => string }[]> = {
  mono: [
    { key: "view_index", label: "视图序号", default: () => "0" },
    { key: "point", label: "板点 X Y Z (mm)", default: () => "40 60 0" },
  ],
  nine_point: [{ key: "pixel", label: "像素 u v", default: () => "640 480" }],
  stereo: [
    { key: "pixel", label: "校正左图像素 u v", default: () => "640 480" },
    { key: "disparity", label: "视差 d (px)", default: () => "120" },
  ],
  hand_eye: [
    { key: "pose_line", label: "法兰位姿一行（x y z qx qy qz qw）", default: (data) => (data?.robot_poses ? `${(data.robot_poses as { translation: number[] }[])[0].translation.join(" ")} 0 0 0 1` : "0 0 0 0 0 0 1") },
    { key: "point", label: "相机坐标系下的点 X Y Z (mm)", default: () => "1 2 3" },
  ],
};

const applicationFields = computed(() => APPLICATION_FIELDS[props.module] ?? []);
const SCALAR_APPLICATION_FIELDS = new Set(["view_index", "disparity"]);
const LAYER_CONTROLS: { key: keyof SceneLayerState; label: string; testId: string }[] = [
  { key: "cameras", label: "相机本体", testId: "layer-cameras" },
  { key: "frames", label: "坐标系", testId: "layer-frames" },
  { key: "boards", label: "标定板", testId: "layer-boards" },
  { key: "imagePlanes", label: "像平面", testId: "layer-image-planes" },
  { key: "rays", label: "投影射线", testId: "layer-rays" },
  { key: "transforms", label: "坐标变换", testId: "layer-transforms" },
  { key: "truth", label: "真值", testId: "layer-truth" },
  { key: "rectification", label: "校正 / 单应网格", testId: "layer-rectification" },
  { key: "platformGrid", label: "平台", testId: "layer-platform" },
  { key: "labels", label: "标签", testId: "layer-labels" },
];

async function loadApplication(): Promise<void> {
  applicationProcess.value = null;
  if (!selectedId.value) return;
  const form: Record<string, string> = {};
  for (const field of applicationFields.value) form[field.key] = field.default(resultData.value);
  applicationForm.value = form;
  await runApplication();
}

async function requestApplication(): Promise<Process | null> {
  if (!selectedId.value) return null;
  const payload: Record<string, unknown> = { result_id: selectedId.value };
  for (const field of applicationFields.value) {
    const raw = (applicationForm.value[field.key] ?? "").trim();
    if (field.key === "pose_line") payload[field.key] = raw;
    else if (SCALAR_APPLICATION_FIELDS.has(field.key)) payload[field.key] = Number(raw);
    else payload[field.key] = raw.split(/[\s,]+/).filter(Boolean).map(Number);
  }
  try {
    return await api<Process>(`${base()}/explain/application`, { method: "POST", body: JSON.stringify(payload) });
  } catch (err) {
    note.value = err instanceof Error ? err.message : String(err);
  }
  return null;
}

async function runApplication(): Promise<void> {
  applicationProcess.value = await requestApplication();
}

async function runTrace(): Promise<void> {
  if (!selectedId.value) return;
  const data = resultData.value;
  const payload: Record<string, unknown> = { result_id: selectedId.value };
  if (props.module === "mono") {
    payload.view_index = viewIndex.value;
    payload.point = [40, 60, 0];
  } else if (props.module === "nine_point") {
    payload.pixel = [640, 480];
  } else if (props.module === "stereo") {
    payload.pixel = [640, 480];
    payload.disparity = 120;
  } else {
    const robot = (data?.robot_poses as { translation: number[] }[] | undefined)?.[viewIndex.value];
    payload.pose_line = robot ? `${robot.translation.join(" ")} 0 0 0 1` : "0 0 0 0 0 0 1";
    payload.point = [1, 2, 3];
  }
  try {
    traceProcess.value = await api<Process>(`${base()}/explain/application`, { method: "POST", body: JSON.stringify(payload) });
  } catch (err) {
    note.value = err instanceof Error ? err.message : String(err);
  }
}

watch([selectedId, () => props.module], () => {
  viewIndex.value = 0;
  if (mode.value === "result") void loadResult();
});
watch(mode, (value) => {
  if (value === "result" && selectedId.value) void loadResult();
});
watch(viewIndex, () => {
  if (mode.value === "result") void loadTextures();
});

const resultCount = computed(() => {
  const data = resultData.value;
  if (!data) return 1;
  if (Array.isArray(data.rvecs)) return data.rvecs.length;
  if (Array.isArray(data.robot_poses)) return data.robot_poses.length;
  return 1;
});
</script>

<template>
  <div class="explainer">
    <NeuCard :title="principle.title" :subtitle="principle.intro">
      <template #actions>
        <NeuTabs
          class="explainer__mode-tabs"
          :model-value="mode"
          :tabs="[{ id: 'demo', label: '通用演示' }, { id: 'result', label: '本次结果' }]"
          @update:model-value="((mode = $event as 'demo' | 'result'), $event === 'result' && !selectedId && (note = '尚未选择结果，先显示通用演示；在左侧选择一个结果即可切换到本次结果。'))"
        />
      </template>
      <div v-if="mode === 'demo'" class="explainer__sliders">
        <NeuRange v-model="demoFx" :min="600" :max="2400" :step="10" label="焦距 fx = fy (px)" />
        <NeuRange v-model="demoK1" :min="-0.6" :max="0.3" :step="0.01" label="径向畸变 k1" />
        <template v-if="module === 'mono' || module === 'stereo'">
          <NeuRange v-model="demoTiltX" :min="-45" :max="45" :step="1" label="板绕 X 倾斜 (°)" />
          <NeuRange v-model="demoTiltY" :min="-45" :max="45" :step="1" label="板绕 Y 倾斜 (°)" />
        </template>
      </div>
      <div v-else class="explainer__sliders">
        <NeuRange v-model="viewIndex" :min="0" :max="resultCount - 1" :step="1" label="视图 / 位姿序号" />
        <span v-if="groundTruth" class="neu-badge is-success">示例数据：虚线为真值位姿</span>
      </div>
      <div class="explainer__scene">
        <Scene3D ref="scene3dRef" :setup="sceneSetup" />
      </div>
      <p v-if="props.module === 'mono'" class="explainer__transform-legend" data-testid="transform-legend">
        橙色箭头：外参 [R|t]（O_w/O_b → O_c）；紫色箭头：内参 K（O_c → O-xy）；灰色虚线：主点相对像素原点的偏移。
      </p>
      <div class="explainer__scene-controls">
        <div class="explainer__view-controls">
          <NeuButton size="sm" data-testid="scene3d-reset-view" @click="applyScenePreset('fit')">重置</NeuButton>
          <NeuButton size="sm" data-testid="scene3d-view-side" @click="applyScenePreset('side')">侧视</NeuButton>
          <NeuButton size="sm" data-testid="scene3d-view-three-quarter" @click="applyScenePreset('three-quarter')">3/4</NeuButton>
          <NeuButton size="sm" data-testid="scene3d-view-top" @click="applyScenePreset('top')">俯视</NeuButton>
          <NeuButton size="sm" data-testid="scene3d-view-behind" @click="applyScenePreset('behind')">相机背后</NeuButton>
        </div>
        <div class="explainer__layers" data-testid="scene-layers">
          <NeuToggle
            v-for="control in LAYER_CONTROLS"
            :key="control.key"
            v-model="layers[control.key]"
            :label="control.label"
            :data-testid="control.testId"
          />
        </div>
        <div class="explainer__trace">
          <NeuButton variant="primary" size="sm" data-testid="run-trace" @click="runTrace">点追踪计算</NeuButton>
          <span class="explainer__scale" data-testid="display-scale-note">3D 显示比例非等比：几何关系正确，长度不可读数</span>
        </div>
        <div v-if="traceProcess" class="explainer__trace-process" data-testid="trace-process">
          <ProcessView :process="traceProcess" />
        </div>
      </div>
      <p v-if="note" class="explainer__note">{{ note }}</p>
    </NeuCard>

    <NeuCard title="讲解与计算过程">
      <template #actions>
        <NeuTabs v-model="tab" :tabs="TABS" />
      </template>
      <template v-if="tab === 'principle'">
        <section class="explainer__section explainer__section--conventions">
          <h4>坐标系与显示约定</h4>
          <p>
            记号约定：世界坐标系 O_w（点 P_w）、标定板坐标系 O_b（点 P_b）、相机坐标系 O_c（点 P_c）；图像坐标系 O-xy
            不用下标，原点在主点 (cx, cy)；像素坐标系 O-uv 原点在左上。外参 [R|t]：P_c = R P_w + t（世界 → 相机）；内参 K：s[u,v,1]^T =
            K P_c（相机 → 图像/像素）。所有坐标系都是右手系；旋转向量（rvec）按右手定则。相机 Z
            轴（光轴）与图像平面的交点是主点，不是像素左上角；因此 Z 轴不穿过像素坐标系原点。除像素外长度单位均为 mm。3D
            为了显示把 OpenCV 相机系映射成 y 朝上、z 朝观察者，各坐标系保持同一套轴色：红 = x、绿 = y、蓝 = z，轴端标签用规范记号（如 X_c / Y_c / Z_c、u / v）并与轴同色。
          </p>
          <FramesDiagram :variant="frameVariant" />
          <CameraOpticsDiagram v-if="props.module === 'mono'" />
        </section>
        <section v-for="section in principle.sections" :key="section.heading" class="explainer__section">
          <h4>{{ section.heading }}</h4>
          <div v-if="section.formula" class="explainer__formula" v-html="latex(section.formula)" />
          <p>
            <template v-for="(segment, index) in bodySegments(section.body)" :key="index">
              <strong v-if="segment.bold">{{ segment.text }}</strong>
              <template v-else>{{ segment.text }}</template>
            </template>
          </p>
        </section>
      </template>
      <template v-else-if="tab === 'calibration'">
        <ProcessView :process="calibrationProcess" empty-text="选择一个标定结果后，这里显示从输入到每视图误差的全部中间量。" />
      </template>
      <template v-else>
        <div v-if="selectedId" class="explainer__application">
          <div class="explainer__application-form">
            <NeuInput v-for="field in applicationFields" :key="field.key" v-model="applicationForm[field.key]" :label="field.label" />
            <NeuButton variant="primary" size="sm" data-testid="run-application" @click="runApplication">计算</NeuButton>
          </div>
          <ProcessView :process="applicationProcess" />
        </div>
        <p v-else class="explainer__note">先在左侧完成一次标定并选择结果，这里会把“参数怎么用”一步一步算给你看。</p>
      </template>
    </NeuCard>
    <span v-if="busy" class="explainer__note">正在加载结果与贴图…</span>
  </div>
</template>

<style scoped>
.explainer {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
}

.explainer__sliders {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--spacing-8);
}

.explainer__mode-tabs :deep(.neu-tabs__tab) {
  min-width: 108px;
  white-space: nowrap;
}

.explainer__sliders > .neu-badge {
  justify-self: start;
  align-self: center;
}

.explainer__scene {
  height: 56vh;
  min-height: 440px;
}

.explainer__transform-legend {
  margin: 4px 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-label);
  line-height: 1.5;
}

.explainer__scene-controls {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-8);
  padding: 10px 12px;
  border-radius: 8px;
  box-shadow: var(--shadow-inset-soft);
}

.explainer__view-controls {
  display: flex;
  flex-wrap: wrap;
  gap: var(--spacing-8);
}

.explainer__layers {
  display: flex;
  gap: var(--spacing-16);
  flex-wrap: wrap;
}

.explainer__trace {
  display: flex;
  gap: var(--spacing-16);
  align-items: center;
  flex-wrap: wrap;
}

.explainer__scale {
  color: var(--color-text-muted);
  font-size: var(--text-label);
}

.explainer__trace-process {
  max-height: 240px;
  overflow: auto;
  padding-right: 4px;
}

.explainer__note {
  margin: 0;
  color: var(--color-coral);
  font-size: var(--text-body);
}

.explainer__section h4 {
  margin: 0 0 4px;
  font-size: var(--text-body-lg);
  font-weight: 500;
}

.explainer__section p {
  margin: 0;
}

.explainer__formula {
  padding: 8px 12px;
  border-radius: 8px;
  overflow-x: auto;
  margin: 4px 0 8px;
}

.explainer__application {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-16);
}

.explainer__application-form {
  display: flex;
  gap: var(--spacing-8);
  align-items: flex-end;
  flex-wrap: wrap;
}

.explainer__application-form > :not(button) {
  flex: 1;
  min-width: 160px;
}
</style>

