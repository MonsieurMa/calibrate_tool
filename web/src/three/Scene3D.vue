<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { CSS2DRenderer } from "three/addons/renderers/CSS2DRenderer.js";
import NeuButton from "../ui/NeuButton.vue";
import { PALETTE, disposeObject } from "./opencv";
import type { SceneDebugInfo, SceneSetup, SceneViewPreset } from "./scenes";

const props = defineProps<{ setup: SceneSetup | null }>();
const container = ref<HTMLElement | null>(null);
const error = ref("");
let renderer: THREE.WebGLRenderer | null = null;
let labelRenderer: CSS2DRenderer | null = null;
let camera: THREE.PerspectiveCamera | null = null;
let controls: OrbitControls | null = null;
let scene: THREE.Scene | null = null;
let cleanup: (() => void) | null = null;
let viewFrame: ((camera: THREE.PerspectiveCamera, controls: OrbitControls, preset?: SceneViewPreset) => void) | null = null;
let fittedModule: string | null = null;
let frame = 0;
let resizeObserver: ResizeObserver | null = null;

interface LabelDebugBox {
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
  centerX: number;
  centerY: number;
  anchorX: number;
  anchorY: number;
}

interface ScreenLabel {
  outer: HTMLElement;
  inner: HTMLElement;
  text: string;
  anchorX: number;
  anchorY: number;
}

declare global {
  interface Window {
    __CALIBRATE_3D_LABELS__?: LabelDebugBox[];
    __CALIBRATE_3D_SCENE__?: SceneDebugInfo | null;
    __CALIBRATE_3D_VIEW__?: { position: number[]; target: number[] };
  }
}

/** CSS2DRenderer 已把 outer 精确锚到 3D 点；标签始终显示，超出画布由容器裁剪。 */
function collectLabels(labelElement: HTMLElement, canvas: HTMLElement): LabelDebugBox[] {
  const canvasRect = canvas.getBoundingClientRect();
  const labels: ScreenLabel[] = [];
  for (const child of Array.from(labelElement.children)) {
    if (!(child instanceof HTMLElement)) continue;
    const text = child.dataset.labelText;
    const inner = child.firstElementChild;
    if (!text || !(inner instanceof HTMLElement)) continue;
    child.style.visibility = "visible";
    inner.style.transform = "translate3d(0, 0, 0)";
    const anchor = child.getBoundingClientRect();
    const anchorX = anchor.left + anchor.width / 2 - canvasRect.left;
    const anchorY = anchor.top + anchor.height / 2 - canvasRect.top;
    const anchorLeft = anchor.left - canvasRect.left;
    const anchorTop = anchor.top - canvasRect.top;
    labels.push({
      outer: child,
      inner,
      text,
      anchorX,
      anchorY,
    });
  }
  return labels.map((label) => {
    const actual = label.inner.getBoundingClientRect();
    const centerX = actual.left + actual.width / 2 - canvasRect.left;
    const centerY = actual.top + actual.height / 2 - canvasRect.top;
    return {
      text: label.text,
      x: centerX - actual.width / 2,
      y: centerY - actual.height / 2,
      width: actual.width,
      height: actual.height,
      centerX,
      centerY,
      anchorX: label.anchorX,
      anchorY: label.anchorY,
    };
  });
}

function apply(): void {
  if (!scene || !camera || !controls || !labelRenderer) return;
  window.__CALIBRATE_3D_LABELS__ = [];
  window.__CALIBRATE_3D_SCENE__ = null;
  viewFrame = null;
  labelRenderer.domElement.replaceChildren();
  if (cleanup) {
    cleanup();
    cleanup = null;
  }
  // 清掉场景里除灯光/网格以外的旧内容
  for (const child of [...scene.children]) {
    if (child instanceof THREE.Light || child instanceof THREE.GridHelper) continue;
    scene.remove(child);
    disposeObject(child);
  }
  error.value = "";
  if (!props.setup) return;
  try {
    const result = props.setup({ scene, camera, controls });
    cleanup = result.dispose;
    viewFrame = result.frame ?? null;
    window.__CALIBRATE_3D_SCENE__ = scene.userData.explainerScene ?? null;
    const module = scene.userData.explainerScene?.module ?? null;
    if (fittedModule !== module) {
      viewFrame?.(camera, controls, "fit");
      fittedModule = module;
    }
    setViewDebug();
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err);
  }
}

function setViewDebug(): void {
  if (!camera || !controls) return;
  window.__CALIBRATE_3D_VIEW__ = {
    position: camera.position.toArray(),
    target: controls.target.toArray(),
  };
}

function applyPreset(preset: SceneViewPreset): void {
  if (!camera || !controls || !viewFrame) return;
  viewFrame(camera, controls, preset);
  setViewDebug();
}

function resize(): void {
  if (!container.value || !renderer || !camera || !labelRenderer) return;
  const width = container.value.clientWidth;
  const height = container.value.clientHeight;
  if (!width || !height) return;
  renderer.setSize(width, height, false);
  labelRenderer.setSize(width, height);
  camera.aspect = width / height;
  camera.updateProjectionMatrix();
}

onMounted(() => {
  if (!container.value) return;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    labelRenderer = new CSS2DRenderer();
  } catch (err) {
    error.value = `当前浏览器/显卡不支持 WebGL2，无法显示 3D 演示：${err instanceof Error ? err.message : String(err)}`;
    return;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setClearColor(PALETTE.base, 1);
  container.value.appendChild(renderer.domElement);
  labelRenderer.domElement.style.position = "absolute";
  labelRenderer.domElement.style.inset = "0";
  labelRenderer.domElement.style.pointerEvents = "none";
  labelRenderer.domElement.style.overflow = "hidden";
  container.value.appendChild(labelRenderer.domElement);
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(38, 1, 1, 20000);
  camera.position.set(300, 260, 500);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  scene.add(new THREE.HemisphereLight(0xffffff, 0xb8bcc2, 1.0));
  const sun = new THREE.DirectionalLight(0xffffff, 1.4);
  sun.position.set(-400, 500, 300); // 与界面一致：光源在左上
  scene.add(sun);
  const grid = new THREE.GridHelper(2000, 40, 0xc9ced6, 0xd6dae2);
  (grid.material as THREE.Material).transparent = true;
  (grid.material as THREE.Material).opacity = 0.5;
  grid.position.y = -200;
  scene.add(grid);
  resize();
  resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(container.value);
  const animate = (): void => {
    frame = requestAnimationFrame(animate);
    controls?.update();
    if (renderer && scene && camera && labelRenderer) {
      renderer.render(scene, camera);
      labelRenderer.render(scene, camera);
      window.__CALIBRATE_3D_LABELS__ = collectLabels(labelRenderer.domElement, renderer.domElement);
      setViewDebug();
    }
  };
  animate();
  apply();
});

watch(() => props.setup, apply);

onBeforeUnmount(() => {
  cancelAnimationFrame(frame);
  resizeObserver?.disconnect();
  cleanup?.();
  controls?.dispose();
  renderer?.dispose();
  renderer?.domElement.remove();
  labelRenderer?.domElement.remove();
});
</script>

<template>
  <div class="scene3d neu-inset" data-testid="scene3d">
    <div class="scene3d__toolbar">
      <NeuButton size="sm" data-testid="scene3d-reset-view" @click="applyPreset('fit')">重置</NeuButton>
      <NeuButton size="sm" data-testid="scene3d-view-side" @click="applyPreset('side')">侧视</NeuButton>
      <NeuButton size="sm" data-testid="scene3d-view-three-quarter" @click="applyPreset('three-quarter')">3/4</NeuButton>
      <NeuButton size="sm" data-testid="scene3d-view-top" @click="applyPreset('top')">俯视</NeuButton>
      <NeuButton size="sm" data-testid="scene3d-view-behind" @click="applyPreset('behind')">相机背后</NeuButton>
    </div>
    <div ref="container" class="scene3d__canvas"></div>
    <p v-if="error" class="scene3d__error" data-testid="scene3d-error">{{ error }}</p>
    <span class="scene3d__hint">拖动旋转 · 滚轮缩放 · 右键平移</span>
  </div>
</template>

<style scoped>
.scene3d {
  position: relative;
  height: 100%;
  min-height: 260px;
  padding: 0;
  overflow: hidden;
}

.scene3d__toolbar {
  position: absolute;
  left: 12px;
  top: 12px;
  z-index: 2;
  display: flex;
  flex-wrap: wrap;
  gap: var(--spacing-8);
  max-width: calc(100% - 24px);
}

.scene3d__canvas {
  position: absolute;
  inset: 0;
}

.scene3d__canvas :deep(canvas) {
  display: block;
  border-radius: var(--radius-inputs);
}

.scene3d__error {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--spacing-24);
  color: var(--color-coral);
  text-align: center;
  margin: 0;
}

.scene3d__hint {
  position: absolute;
  right: 12px;
  bottom: 8px;
  font-size: var(--text-label);
  color: var(--color-text-muted);
  pointer-events: none;
}
</style>
