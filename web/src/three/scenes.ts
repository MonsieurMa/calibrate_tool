import * as THREE from "three";
import type { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import type { OrbitControls } from "three/addons/controls/OrbitControls.js";
import {
  PALETTE,
  INTERSECTION_MARKER_RADIUS,
  applyViewPreset,
  type BoardSpec,
  type Intrinsics,
  type Pose,
  boardTextureSizeMm,
  displayIntrinsics,
  fitCamera,
  frameAxesWithLabels,
  imageAxes,
  imagePlaneCorners,
  intrinsicsFromMatrix,
  line,
  makeBoardMesh,
  makeCameraModel,
  makeFrustum,
  makeImagePlane,
  opencvGroup,
  pixelAxes,
  poseMatrix,
  projectPoint,
  scaleIntrinsics,
  screenLabel,
  doubleHeadedArrow,
  type OpticalAxis,
  type ViewPreset,
} from "./opencv";
import type { CameraModelInfo } from "./opencv";

export interface SceneContext {
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
}

export interface SceneSetupResult {
  dispose: () => void;
  frame?: (camera: THREE.PerspectiveCamera, controls: OrbitControls, preset?: ViewPreset) => void;
}

export type SceneSetup = (ctx: SceneContext) => SceneSetupResult;

export interface SceneLayerState {
  cameras: boolean;
  frames: boolean;
  boards: boolean;
  imagePlanes: boolean;
  rays: boolean;
  truth: boolean;
  rectification: boolean;
  platformGrid: boolean;
  labels: boolean;
}

export const DEFAULT_SCENE_LAYERS: SceneLayerState = {
  cameras: true,
  frames: true,
  boards: true,
  imagePlanes: true,
  rays: true,
  truth: true,
  rectification: true,
  platformGrid: true,
  labels: true,
};

export interface SceneDebugInfo {
  module: "mono" | "nine_point" | "stereo" | "hand_eye";
  frameNames: string[];
  hasCameraBody: boolean;
  opticalAxis?: OpticalAxis;
  cameraModel?: CameraModelInfo;
  pointTrace: { from: string; to: string; point: [number, number, number] } | null;
  projectionRays?: { board: [number, number, number]; image: [number, number, number]; pixel: [number, number] }[];
  imageCanvas?: HTMLCanvasElement | null;
}

function pivot(matrix: THREE.Matrix4): THREE.Group {
  const group = new THREE.Group();
  group.matrixAutoUpdate = false;
  group.matrix.copy(matrix);
  return group;
}

function worldPoints(group: THREE.Object3D, local: THREE.Vector3[]): THREE.Vector3[] {
  group.updateMatrixWorld(true);
  return local.map((point) => point.clone().applyMatrix4(group.matrixWorld));
}

function boardCorners(board: BoardSpec): THREE.Vector3[] {
  const [width, height, offsetX, offsetY] = boardTextureSizeMm(board);
  return [
    new THREE.Vector3(-offsetX, -offsetY, 0),
    new THREE.Vector3(width - offsetX, -offsetY, 0),
    new THREE.Vector3(width - offsetX, height - offsetY, 0),
    new THREE.Vector3(-offsetX, height - offsetY, 0),
  ];
}

function frameLabel(text: string, position: THREE.Vector3, size = 30): CSS2DObject {
  const label = screenLabel(text, "#3d4451", size / 920);
  label.position.copy(position);
  return label;
}

function transformLabel(text: string, position: THREE.Vector3, color = "#b36b00"): CSS2DObject {
  const label = screenLabel(text, color, 0.026);
  label.position.copy(position);
  return label;
}

function coordinateFrame(name: string, size: number, layers: SceneLayerState): THREE.Group | null {
  if (!layers.frames) return null;
  const frame = name.includes("像素坐标系")
    ? pixelAxes(size, layers.labels)
    : name.includes("图像坐标系")
      ? imageAxes(size, layers.labels)
      : frameAxesWithLabels(name, size, layers.labels);
  frame.userData.frameName = name;
  return frame;
}

function setGroupOpacity(group: THREE.Object3D, factor: number): void {
  group.traverse((object) => {
    const material = (object as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined;
    const materials = Array.isArray(material) ? material : material ? [material] : [];
    for (const item of materials) {
      if (item.userData.baseOpacity === undefined) item.userData.baseOpacity = item.opacity;
      item.opacity = item.userData.baseOpacity * factor;
      item.transparent = true;
    }
  });
}

function setSceneInfo(scene: THREE.Scene, info: SceneDebugInfo): void {
  scene.userData.explainerScene = info;
}

export interface MonoSceneParams {
  k: Intrinsics;
  distortion: number[];
  distortionModel?: string;
  width: number;
  height: number;
  board: BoardSpec;
  pose: Pose;
  truthPose?: Pose | null;
  boardTexture?: THREE.Texture | null;
  imageTexture?: THREE.Texture | null;
  imageCanvas?: HTMLCanvasElement | null;
  showRays?: boolean;
  layers?: Partial<SceneLayerState>;
  poses?: Pose[];
  selectedPose?: number;
  tracePoint?: [number, number, number];
}

/** 张氏 / 成像模型：相机本体 + 完整坐标链 + 多视图淡化轮廓 + 选点追踪。 */
export function monoScene(params: MonoSceneParams): SceneSetup {
  return ({ scene, camera, controls }) => {
    const layers = { ...DEFAULT_SCENE_LAYERS, ...params.layers };
    const root = opencvGroup();
    scene.add(root);
    const depth = Math.max(1, params.pose.tvec[2]);
    const display = displayIntrinsics(params.k, params.width, params.height, depth);
    const worldPose = params.poses?.[0] ?? params.pose;
    const sameWorld =
      worldPose.rvec.every((value, index) => Math.abs(value - params.pose.rvec[index]) < 1e-9) &&
      worldPose.tvec.every((value, index) => Math.abs(value - params.pose.tvec[index]) < 1e-9);
    const cameraAxisSize = THREE.MathUtils.clamp(depth * 0.3, 80, 180);
    const cameraFrame = coordinateFrame("相机坐标系", cameraAxisSize, layers);
    if (cameraFrame) root.add(cameraFrame);
    const cameraModel = makeCameraModel(display, display.width, display.height, display.fx, params.imageTexture ?? null, depth, layers.labels);
    if (layers.cameras) root.add(cameraModel);
    if (layers.labels) root.add(frameLabel("相机坐标系 O_c", new THREE.Vector3(0, cameraAxisSize * 1.15, 0), 34));
    if (layers.imagePlanes) {
      root.add(makeImagePlane(display, display.width, display.height, params.imageTexture ?? null, 0.55));
      const pixelAxisSize = Math.min(display.width, display.height) * 0.18;
      const pixelFrame = coordinateFrame("像素坐标系", pixelAxisSize, layers);
      if (pixelFrame) {
        pixelFrame.position.set(-display.cx, -display.cy, display.fx);
        root.add(pixelFrame);
      }
      if (layers.labels) root.add(frameLabel("像素坐标系 O-uv", new THREE.Vector3(-display.cx, -display.cy - 27, display.fx), 30));
      const imageFrame = coordinateFrame("图像坐标系", pixelAxisSize * 0.8, layers);
      if (imageFrame) {
        imageFrame.position.set(0, 0, display.fx);
        root.add(imageFrame);
      }
      const principal = new THREE.Vector3(0, 0, display.fx);
      const principalMarker = new THREE.Mesh(
        new THREE.SphereGeometry(INTERSECTION_MARKER_RADIUS, 12, 12),
        new THREE.MeshBasicMaterial({ color: PALETTE.coral }),
      );
      principalMarker.position.copy(principal);
      root.add(principalMarker);
      if (layers.labels) {
        root.add(transformLabel("图像坐标系 O-xy（主点）", principal.clone().add(new THREE.Vector3(0, 32, 0)), "#9aa4b5"));
      }
    }

    const boardPivot = pivot(poseMatrix(params.pose));
    if (layers.boards) boardPivot.add(makeBoardMesh(params.board, params.boardTexture ?? null));
    const boardExtent = Math.max(params.board.cols, params.board.rows) * params.board.square_size_mm;
    // 教学约定：板面坐标系的 Z 轴指向相机——把框架绕板 x 轴翻转（仍为右手系），位姿数据不动。
    const boardFrame = coordinateFrame("标定板坐标系", boardExtent * 0.55, layers);
    if (boardFrame) {
      const flipped = new THREE.Group();
      flipped.rotation.x = Math.PI;
      flipped.add(boardFrame);
      boardPivot.add(flipped);
    }
    if (layers.labels) {
      boardPivot.add(
        frameLabel(
          sameWorld ? "世界/标定板坐标系 O_w/O_b" : "标定板坐标系 O_b",
          new THREE.Vector3(
            (params.board.cols * params.board.square_size_mm) / 2,
            -(params.board.rows * params.board.square_size_mm) / 2,
            0,
          ),
          30,
        ),
      );
    }
    root.add(boardPivot);
    if (!sameWorld) {
      const worldPivot = pivot(poseMatrix(worldPose));
      const worldFrame = coordinateFrame("世界坐标系", boardExtent * 0.5, layers);
      if (worldFrame) {
        const flipped = new THREE.Group();
        flipped.rotation.x = Math.PI;
        flipped.add(worldFrame);
        worldPivot.add(flipped);
      }
      if (layers.labels) {
        worldPivot.add(
          frameLabel(
            "世界坐标系 O_w（固定）",
            new THREE.Vector3(
              (params.board.cols * params.board.square_size_mm) / 2,
              -(params.board.rows * params.board.square_size_mm) / 2,
              0,
            ),
            28,
          ),
        );
      }
      root.add(worldPivot);
    }
    if (params.truthPose && layers.truth) {
      const ghost = pivot(poseMatrix(params.truthPose));
      const corners = boardCorners(params.board);
      ghost.add(line([...corners, corners[0]], PALETTE.mint, true));
      const truthFrame = coordinateFrame("真值标定板坐标系", boardExtent * 0.45, { ...layers, labels: false });
      if (truthFrame) {
        const flipped = new THREE.Group();
        flipped.rotation.x = Math.PI;
        flipped.add(truthFrame);
        ghost.add(flipped);
      }
      if (layers.labels) {
        const truthLabel = screenLabel("真值板位姿", "#4ecdc4", 0.03);
        truthLabel.position.set(corners[2].x, corners[2].y, corners[2].z);
        ghost.add(truthLabel);
      }
      root.add(ghost);
    }
    (params.poses ?? []).forEach((other, index) => {
      if (index === (params.selectedPose ?? 0)) return;
      const outline = pivot(poseMatrix(other));
      const corners = boardCorners(params.board);
      outline.add(line([...corners, corners[0]], PALETTE.shadow, true, 0.45));
      setGroupOpacity(outline, 0.45);
      root.add(outline);
    });
    const rotation = poseMatrix(params.pose);
    const boardPoints = boardCorners(params.board);
    const local = boardPoints.map((corner) => corner.clone().applyMatrix4(rotation));
    const principal = new THREE.Vector3(0, 0, display.fx);
    const projectionRays: NonNullable<SceneDebugInfo["projectionRays"]> = [];
    if (layers.rays) {
      for (const [index, corner] of local.entries()) {
        // corner 已经是相机坐标系下的板角点；投影必须使用原始板坐标，不能再叠加一次位姿。
        const boardPoint = boardPoints[index];
        const [u, v] = projectPoint(params.k, params.distortion, params.pose, [boardPoint.x, boardPoint.y, boardPoint.z], params.distortionModel);
        const onPlane = new THREE.Vector3(
          (u - params.k.cx) * display.scale,
          (v - params.k.cy) * display.scale,
          params.k.fx * display.scale,
        );
        projectionRays.push({
          board: [corner.x, corner.y, corner.z],
          image: [onPlane.x, onPlane.y, onPlane.z],
          pixel: [u, v],
        });
        root.add(line([corner, onPlane], PALETTE.primary, false, 0.8));
        root.add(line([onPlane, new THREE.Vector3(0, 0, 0)], PALETTE.coral, true, 0.6));
      }
    }
    let pointTrace: SceneDebugInfo["pointTrace"] = null;
    if (params.tracePoint) {
      const boardPoint = new THREE.Vector3(...params.tracePoint).applyMatrix4(rotation);
      const [u, v] = projectPoint(params.k, params.distortion, params.pose, params.tracePoint, params.distortionModel);
      const pixelPoint = new THREE.Vector3(
        (u - params.k.cx) * display.scale,
        (v - params.k.cy) * display.scale,
        params.k.fx * display.scale,
      );
      const marker = new THREE.Mesh(new THREE.SphereGeometry(INTERSECTION_MARKER_RADIUS, 14, 14), new THREE.MeshBasicMaterial({ color: PALETTE.coral }));
      marker.position.copy(boardPoint);
      const marker2 = new THREE.Mesh(new THREE.SphereGeometry(INTERSECTION_MARKER_RADIUS, 14, 14), new THREE.MeshBasicMaterial({ color: PALETTE.coral }));
      marker2.position.copy(pixelPoint);
      if (layers.labels) {
        // 标签锚在小球上，但用屏幕空间固定上移，保证任何视角下都在小球正上方。
        const boardLabel = screenLabel("P", "#a93232", 0.032);
        (boardLabel.element.firstElementChild as HTMLElement | null)?.style.setProperty("transform", "translateY(-14px)");
        marker.add(boardLabel);
        const pixelLabel = screenLabel("P′", "#a93232", 0.032);
        (pixelLabel.element.firstElementChild as HTMLElement | null)?.style.setProperty("transform", "translateY(-14px)");
        marker2.add(pixelLabel);
      }
      root.add(marker, marker2, line([boardPoint, pixelPoint], PALETTE.coral, false, 0.9));
      pointTrace = { from: "板点", to: "像素点", point: params.tracePoint };
    }
    // 物距 u、像距 v、焦距 f：机械图样式的尺寸标注——延长线引出 + 偏置双头箭头 + 文字（1/f = 1/u + 1/v）。
    // v 的尺寸线在上方、f 在下方，u 在更上方，避免三者重叠。
    if (layers.labels) {
      const info = cameraModel.userData.cameraModel;
      const objectDistanceZ = Math.max(1, params.pose.tvec[2]);
      const annotationGray = 0x9aa4b5;
      // 偏移量不超过芯片高度的一半（u/v 错开避免重叠）。
      const halfChip = info.sensor.height / 2;
      const dimension = (z0: number, z1: number, offsetY: number, text: string): void => {
        root.add(doubleHeadedArrow(new THREE.Vector3(0, offsetY, z0), new THREE.Vector3(0, offsetY, z1), annotationGray));
        root.add(line([new THREE.Vector3(0, 0, z0), new THREE.Vector3(0, offsetY, z0)], annotationGray, false, 0.5));
        root.add(line([new THREE.Vector3(0, 0, z1), new THREE.Vector3(0, offsetY, z1)], annotationGray, false, 0.5));
        const label = screenLabel(text, "#3d4451", 0.032);
        label.position.set(0, offsetY + (offsetY < 0 ? -9 : 9), (z0 + z1) / 2);
        root.add(label);
      };
      dimension(0, objectDistanceZ, -display.height * 1.2, "物距u");
      dimension(0, -display.fx, -halfChip * 0.75, "像距v");
      dimension(0, -info.focalLength, halfChip, "焦距f");
    }
    setSceneInfo(scene, {
      module: "mono",
      frameNames: ["相机坐标系", "世界坐标系", "标定板坐标系", "图像坐标系", "像素坐标系"],
      hasCameraBody: layers.cameras,
      cameraModel: cameraModel.userData.cameraModel,
      opticalAxis: { origin: new THREE.Vector3(), direction: new THREE.Vector3(0, 0, -1) },
      pointTrace,
      projectionRays,
      imageCanvas: params.imageCanvas ?? null,
    });
    const fitPoints = worldPoints(root, [...local, new THREE.Vector3(0, 0, 0), ...imagePlaneCorners(display, display.width, display.height)]);
    return {
      dispose: () => {
      scene.remove(root);
      },
      frame: (camera, controls, preset = "fit") => {
        if (preset === "fit") fitCamera(camera, controls, fitPoints);
        else applyViewPreset(camera, controls, fitPoints, preset, { origin: new THREE.Vector3(), direction: new THREE.Vector3(0, 0, -1) });
      },
    };
  };
}

export interface NineSceneParams {
  width: number;
  height: number;
  imagePoints: [number, number][];
  platformPoints: [number, number][];
  homography?: number[][] | null;
  imageTexture?: THREE.Texture | null;
  layers?: Partial<SceneLayerState>;
  tracePixel?: [number, number];
}

/** 九点：竖直的像平面与水平的平台平面，9 组对应点连线；有 H 时在平台上画出被单应扭曲的网格。 */
export function ninePointScene(params: NineSceneParams): SceneSetup {
  return ({ scene, camera, controls }) => {
    const layers = { ...DEFAULT_SCENE_LAYERS, ...params.layers };
    const group = new THREE.Group();
    scene.add(group);
    const scale = 0.35;
    const planeW = params.width * scale;
    const planeH = params.height * scale;
    const planeX = -planeW / 2 - 160;
    const planeY = planeH / 2 + 20;
    const material = new THREE.MeshBasicMaterial({ map: params.imageTexture ?? null, color: params.imageTexture ? 0xffffff : PALETTE.primary, transparent: true, opacity: params.imageTexture ? 0.75 : 0.15, side: THREE.DoubleSide });
    if (layers.imagePlanes) {
      const plane = new THREE.Mesh(new THREE.PlaneGeometry(planeW, planeH), material);
      plane.position.set(planeX, planeY, 0);
      group.add(plane);
    }
    const cameraPivot = new THREE.Group();
    cameraPivot.position.set(planeX, planeY, -Math.max(180, planeW * 0.22));
    const cameraModel = makeCameraModel(
      { fx: 900, fy: 900, cx: planeW / 2, cy: planeH / 2 },
      params.width,
      params.height,
      Math.max(180, planeW * 0.22),
      params.imageTexture ?? null,
      Math.max(180, planeW * 0.22),
      layers.labels,
    );
    if (layers.cameras) cameraPivot.add(cameraModel);
    const cameraFrame = coordinateFrame("相机坐标系", 54, layers);
    if (cameraFrame) cameraPivot.add(cameraFrame);
    group.add(cameraPivot);
    group.add(line([new THREE.Vector3(planeX - planeW / 2, planeY - planeH / 2, 0), new THREE.Vector3(planeX + planeW / 2, planeY - planeH / 2, 0), new THREE.Vector3(planeX + planeW / 2, planeY + planeH / 2, 0), new THREE.Vector3(planeX - planeW / 2, planeY + planeH / 2, 0), new THREE.Vector3(planeX - planeW / 2, planeY - planeH / 2, 0)], PALETTE.primary));

    const platformX = 220;
    const platformY = -60;
    const platformSize = 420;
    if (layers.platformGrid) {
      const platform = new THREE.Mesh(new THREE.PlaneGeometry(platformSize, platformSize), new THREE.MeshStandardMaterial({ color: 0xf4f6f9, transparent: true, opacity: 0.9, side: THREE.DoubleSide }));
      platform.rotation.x = -Math.PI / 2;
      platform.position.set(platformX, platformY, 0);
      group.add(platform);
    }
    const planeOrigin = new THREE.Vector3(planeX - planeW / 2, planeY + planeH / 2, 0.5);
    const pixelFrame = coordinateFrame("像素坐标系", 72, layers);
    if (pixelFrame) {
      pixelFrame.position.copy(planeOrigin);
      pixelFrame.rotation.x = Math.PI;
      group.add(pixelFrame);
    }
    if (layers.labels) {
      group.add(frameLabel("u", planeOrigin.clone().add(new THREE.Vector3(80, 0, 0)), 16));
      group.add(frameLabel("v", planeOrigin.clone().add(new THREE.Vector3(0, -80, 0)), 16));
      group.add(frameLabel("像素坐标系", new THREE.Vector3(planeX, planeY + planeH / 2 + 30, 0), 26));
      group.add(frameLabel("九点链路不经过相机坐标系", new THREE.Vector3(planeX, planeY - planeH / 2 - 36, 0), 22));
    }
    const platformCenter = params.platformPoints.length
      ? params.platformPoints.reduce((acc, point) => [acc[0] + point[0] / params.platformPoints.length, acc[1] + point[1] / params.platformPoints.length], [0, 0])
      : [0, 0];
    const toPlatform = (x: number, y: number): THREE.Vector3 => new THREE.Vector3(platformX + (x - platformCenter[0]), platformY + 1, y - platformCenter[1]);
    const toImage = (u: number, v: number): THREE.Vector3 => new THREE.Vector3(planeX + (u - params.width / 2) * scale, planeY + (params.height / 2 - v) * scale, 1);

    const platformOrigin = toPlatform(platformCenter[0], platformCenter[1]);
    const platformFrame = coordinateFrame("平台坐标系", 80, layers);
    if (platformFrame) {
      platformFrame.position.copy(platformOrigin);
      // 平台是水平面：平台 X/Y 轴必须落在水平面内，Z 轴为平台法向。
      platformFrame.rotation.x = Math.PI / 2;
      group.add(platformFrame);
    }
    if (layers.labels) {
      group.add(frameLabel("X", platformOrigin.clone().add(new THREE.Vector3(92, 0, 0)), 16));
      group.add(frameLabel("Y", platformOrigin.clone().add(new THREE.Vector3(0, 0, 92)), 16));
      group.add(frameLabel("平台坐标系", platformOrigin.clone().add(new THREE.Vector3(0, 34, -120)), 26));
    }

    params.imagePoints.forEach((point, index) => {
      const image = toImage(point[0], point[1]);
      const target = params.platformPoints[index];
      const marker = new THREE.Mesh(new THREE.SphereGeometry(INTERSECTION_MARKER_RADIUS, 12, 12), new THREE.MeshBasicMaterial({ color: PALETTE.coral }));
      marker.position.copy(image);
      if (layers.imagePlanes) group.add(marker, ...(layers.labels ? [labelAt(`${index + 1}`, image, 14)] : []));
      if (target) {
        const plat = toPlatform(target[0], target[1]);
        const marker2 = new THREE.Mesh(new THREE.SphereGeometry(INTERSECTION_MARKER_RADIUS, 12, 12), new THREE.MeshBasicMaterial({ color: PALETTE.mint }));
        marker2.position.copy(plat);
        group.add(marker2, ...(layers.labels ? [labelAt(`${index + 1}`, plat, 14)] : []), line([image, plat], PALETTE.primary, false, 0.45));
      }
    });
    if (params.homography && layers.rectification) {
      const h = params.homography;
      const map = (u: number, v: number): [number, number] => {
        const w = h[2][0] * u + h[2][1] * v + h[2][2];
        return [(h[0][0] * u + h[0][1] * v + h[0][2]) / w, (h[1][0] * u + h[1][1] * v + h[1][2]) / w];
      };
      const segments: THREE.Vector3[] = [];
      for (let u = 0; u <= params.width; u += 80) {
        for (let v = 0; v < params.height; v += 40) {
          const a = map(u, v);
          const b = map(u, v + 40);
          segments.push(toPlatform(a[0], a[1]), toPlatform(b[0], b[1]));
        }
      }
      for (let v = 0; v <= params.height; v += 80) {
        for (let u = 0; u < params.width; u += 40) {
          const a = map(u, v);
          const b = map(u + 40, v);
          segments.push(toPlatform(a[0], a[1]), toPlatform(b[0], b[1]));
        }
      }
      const geometry = new THREE.BufferGeometry().setFromPoints(segments);
      group.add(new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color: PALETTE.mint, transparent: true, opacity: 0.6 })));
    }
    let pointTrace: SceneDebugInfo["pointTrace"] = null;
    if (params.tracePixel && params.homography) {
      const image = toImage(params.tracePixel[0], params.tracePixel[1]);
      const h = params.homography;
      const denominator = h[2][0] * params.tracePixel[0] + h[2][1] * params.tracePixel[1] + h[2][2];
      const mappedX = (h[0][0] * params.tracePixel[0] + h[0][1] * params.tracePixel[1] + h[0][2]) / denominator;
      const mappedY = (h[1][0] * params.tracePixel[0] + h[1][1] * params.tracePixel[1] + h[1][2]) / denominator;
      const platformPoint = toPlatform(mappedX, mappedY);
      const marker = new THREE.Mesh(new THREE.SphereGeometry(INTERSECTION_MARKER_RADIUS, 14, 14), new THREE.MeshBasicMaterial({ color: PALETTE.coral }));
      marker.position.copy(platformPoint);
      group.add(marker, line([image, platformPoint], PALETTE.coral, false, 0.9));
      pointTrace = { from: "像素点", to: "平台点", point: [mappedX, mappedY, 0] };
    }
    const opticalAxis: OpticalAxis = {
      origin: cameraPivot.position.clone(),
      direction: new THREE.Vector3(0, 0, 1),
    };
    setSceneInfo(scene, {
      module: "nine_point",
      frameNames: ["相机坐标系", "像素坐标系", "平台坐标系"],
      hasCameraBody: layers.cameras,
      opticalAxis,
      cameraModel: cameraModel.userData.cameraModel,
      pointTrace,
    });
    const fitPoints = [
      new THREE.Vector3(planeX, planeY, 0),
      new THREE.Vector3(platformX, platformY, 0),
      new THREE.Vector3(planeX + planeW, planeY + planeH, 0),
      new THREE.Vector3(platformX + platformSize / 2, platformY, platformSize / 2),
    ];
    return {
      dispose: () => {
      scene.remove(group);
      },
      frame: (camera, controls, preset = "fit") => {
        if (preset === "fit") fitCamera(camera, controls, fitPoints);
        else applyViewPreset(camera, controls, fitPoints, preset, opticalAxis);
      },
    };
  };
}

function labelAt(text: string, position: THREE.Vector3, size: number): CSS2DObject {
  const label = screenLabel(text, "#3d4451", size / 920);
  label.position.copy(position.clone().add(new THREE.Vector3(0, 12, 0)));
  return label;
}

export interface StereoSceneParams {
  leftK: Intrinsics;
  rightK: Intrinsics;
  leftDistortion?: number[];
  rightDistortion?: number[];
  distortionModel?: string;
  width: number;
  height: number;
  rotation: number[][];
  translation: number[];
  fundamental?: number[][] | null;
  board: BoardSpec;
  pose?: Pose | null;
  boardTexture?: THREE.Texture | null;
  leftTexture?: THREE.Texture | null;
  rightTexture?: THREE.Texture | null;
  cornerIndex?: number;
  layers?: Partial<SceneLayerState>;
  rectification?: { leftRotation: number[][]; rightRotation: number[][]; baseline: number } | null;
}

/** 双目：左右两个视锥（右相机按 R、T 摆位）+ 左图贴图的板 + 某角点的极线。 */
export function stereoScene(params: StereoSceneParams): SceneSetup {
  return ({ scene, camera, controls }) => {
    const layers = { ...DEFAULT_SCENE_LAYERS, ...params.layers };
    const root = opencvGroup();
    scene.add(root);
    const depth = Math.max(1, params.pose?.tvec[2] ?? 500);
    const leftDisplay = displayIntrinsics(params.leftK, params.width, params.height, depth);
    const rightDisplay = scaleIntrinsics(params.rightK, params.width, params.height, leftDisplay.scale);
    const leftCameraModel = makeCameraModel(leftDisplay, leftDisplay.width, leftDisplay.height, leftDisplay.fx, params.leftTexture ?? null, depth, layers.labels);
    if (layers.cameras) root.add(leftCameraModel);
    const leftFrame = coordinateFrame("左相机坐标系", 60, layers);
    if (leftFrame) root.add(leftFrame);
    if (layers.imagePlanes) {
      const leftPlane = makeImagePlane(leftDisplay, leftDisplay.width, leftDisplay.height, params.leftTexture ?? null, 0.85);
      root.add(leftPlane);
      const leftPixel = coordinateFrame("左像素坐标系", 46, layers);
      if (leftPixel) {
        leftPixel.position.set(-leftDisplay.cx, -leftDisplay.cy, leftDisplay.fx);
        root.add(leftPixel);
      }
    }
    const r = params.rotation;
    const t = params.translation;
    // 右相机在左相机坐标系下的位姿：P_R = R P_L + T ⇒ 左相机原点在右相机系为 -RᵀT，右相机姿态为 Rᵀ。
    const rightRotation = new THREE.Matrix4().set(
      r[0][0], r[1][0], r[2][0], 0,
      r[0][1], r[1][1], r[2][1], 0,
      r[0][2], r[1][2], r[2][2], 0,
      0, 0, 0, 1,
    );
    const rightPosition = new THREE.Vector3(
      -(r[0][0] * t[0] + r[1][0] * t[1] + r[2][0] * t[2]),
      -(r[0][1] * t[0] + r[1][1] * t[1] + r[2][1] * t[2]),
      -(r[0][2] * t[0] + r[1][2] * t[1] + r[2][2] * t[2]),
    );
    const rightPivot = pivot(rightRotation);
    rightPivot.position.copy(rightPosition);
    rightPivot.matrixAutoUpdate = true;
    const rightFrame = coordinateFrame("右相机坐标系", 60, layers);
    if (rightFrame) rightPivot.add(rightFrame);
    const rightCameraModel = makeCameraModel(rightDisplay, rightDisplay.width, rightDisplay.height, rightDisplay.fx, params.rightTexture ?? null, depth, layers.labels);
    if (layers.cameras) rightPivot.add(rightCameraModel);
    if (layers.imagePlanes) {
      const rightPlane = makeImagePlane(rightDisplay, rightDisplay.width, rightDisplay.height, params.rightTexture ?? null, 0.38);
      const rightMaterial = rightPlane.material as THREE.MeshBasicMaterial;
      rightMaterial.color.set(0x9fd8ff);
      rightMaterial.depthWrite = false;
      rightPlane.renderOrder = 2;
      rightPivot.add(rightPlane);
      const rightPixel = coordinateFrame("右像素坐标系", 46, layers);
      if (rightPixel) {
        rightPixel.position.set(-rightDisplay.cx, -rightDisplay.cy, rightDisplay.fx);
        rightPivot.add(rightPixel);
      }
    }
    root.add(rightPivot);
    if (layers.labels) {
      root.add(frameLabel("左相机坐标系 O_cL", new THREE.Vector3(-36, 76, 0), 28));
      root.add(frameLabel("右相机坐标系 O_cR", rightPosition.clone().add(new THREE.Vector3(36, 104, 0)), 28));
    }

    let local: THREE.Vector3[] = [];
    const projectionRays: NonNullable<SceneDebugInfo["projectionRays"]> = [];
    const pose = params.pose;
    const rightMatrix = rightRotation.clone().setPosition(rightPosition);
    const stereoRotation = new THREE.Matrix4().set(
      r[0][0], r[0][1], r[0][2], t[0],
      r[1][0], r[1][1], r[1][2], t[1],
      r[2][0], r[2][1], r[2][2], t[2],
      0, 0, 0, 1,
    );
    if (pose) {
      const boardPivot = pivot(poseMatrix(pose));
      if (layers.boards) boardPivot.add(makeBoardMesh(params.board, params.boardTexture ?? null));
      const boardFrame = coordinateFrame("标定板坐标系", Math.max(params.board.cols, params.board.rows) * params.board.square_size_mm * 0.25, layers);
      if (boardFrame) boardPivot.add(boardFrame);
      root.add(boardPivot);
      const boardPoints = boardCorners(params.board);
      local = boardPoints.map((corner) => corner.clone().applyMatrix4(poseMatrix(pose)));
      local.forEach((corner, index) => {
        const boardPoint = boardPoints[index];
        const rightPoint = corner.clone().applyMatrix4(stereoRotation);
        const [leftU, leftV] = projectPoint(
          params.leftK, params.leftDistortion ?? [0, 0, 0, 0, 0], pose,
          [boardPoint.x, boardPoint.y, boardPoint.z], params.distortionModel,
        );
        const [rightU, rightV] = projectPoint(
          params.rightK, params.rightDistortion ?? [0, 0, 0, 0, 0],
          { rvec: [0, 0, 0], tvec: [0, 0, 0] },
          [rightPoint.x, rightPoint.y, rightPoint.z], params.distortionModel,
        );
        const leftImage = new THREE.Vector3(
          (leftU - params.leftK.cx) * leftDisplay.scale,
          (leftV - params.leftK.cy) * leftDisplay.scale,
          params.leftK.fx * leftDisplay.scale,
        );
        const rightImage = new THREE.Vector3(
          (rightU - params.rightK.cx) * rightDisplay.scale,
          (rightV - params.rightK.cy) * rightDisplay.scale,
          params.rightK.fx * rightDisplay.scale,
        ).applyMatrix4(rightMatrix);
        const selected = index === (params.cornerIndex ?? 0);
        root.add(line([corner, leftImage], PALETTE.primary, false, selected ? 0.95 : 0.5));
        root.add(line([corner, rightImage], PALETTE.coral, true, selected ? 0.9 : 0.45));
        if (selected) {
          root.add(line([leftImage, new THREE.Vector3(0, 0, 0)], PALETTE.mint, true, 0.7));
          root.add(line([rightImage, rightPosition], PALETTE.mint, true, 0.7));
        }
        for (const image of [leftImage, rightImage]) {
          const marker = new THREE.Mesh(
            new THREE.SphereGeometry(INTERSECTION_MARKER_RADIUS, 10, 10),
            new THREE.MeshBasicMaterial({ color: selected ? PALETTE.coral : PALETTE.primary }),
          );
          marker.position.copy(image);
          root.add(marker);
        }
        projectionRays.push(
          { board: [corner.x, corner.y, corner.z], image: [leftImage.x, leftImage.y, leftImage.z], pixel: [leftU, leftV] },
          { board: [corner.x, corner.y, corner.z], image: [rightImage.x, rightImage.y, rightImage.z], pixel: [rightU, rightV] },
        );
      });
    }
    if (params.rectification && layers.rectification) {
      const rectified = new THREE.Group();
      const baseline = THREE.MathUtils.clamp(params.rectification.baseline, 45, 110);
      const leftRectified = coordinateFrame("校正坐标系", 48, layers);
      const rightRectified = coordinateFrame("校正坐标系", 48, layers);
      if (leftRectified) rectified.add(leftRectified);
      if (rightRectified) {
        rightRectified.position.x = baseline;
        rectified.add(rightRectified);
      }
      rectified.add(line([new THREE.Vector3(), new THREE.Vector3(baseline, 0, 0)], PALETTE.mint, true, 0.7));
      if (layers.labels) {
        rectified.add(frameLabel("校正坐标系 / 基线", new THREE.Vector3(baseline / 2, 36, 0), 26));
      }
      root.add(rectified);
    }
    let pointTrace: SceneDebugInfo["pointTrace"] = null;
    if (pose && params.cornerIndex !== undefined) {
      const point = local[Math.min(params.cornerIndex, local.length - 1)];
      pointTrace = { from: "标定板角点", to: "左右相机光线", point: [point.x, point.y, point.z] };
    }
    setSceneInfo(scene, {
      module: "stereo",
      frameNames: ["左相机坐标系", "右相机坐标系", "左像素坐标系", "右像素坐标系", "标定板坐标系", "校正坐标系"],
      hasCameraBody: layers.cameras,
      cameraModel: leftCameraModel.userData.cameraModel,
      opticalAxis: { origin: new THREE.Vector3(), direction: new THREE.Vector3(0, 0, -1) },
      pointTrace,
      projectionRays,
    });
    const leftImageCorners = imagePlaneCorners(leftDisplay, leftDisplay.width, leftDisplay.height);
    const rightImageCorners = imagePlaneCorners(rightDisplay, rightDisplay.width, rightDisplay.height)
      .map((corner) => corner.clone().applyMatrix4(rightMatrix));
    const fitPoints = worldPoints(root, [...local, new THREE.Vector3(), rightPosition, ...leftImageCorners, ...rightImageCorners]);
    return {
      dispose: () => {
      scene.remove(root);
      },
      frame: (camera, controls, preset = "fit") => {
        if (preset === "fit") fitCamera(camera, controls, fitPoints);
        else applyViewPreset(camera, controls, fitPoints, preset, { origin: new THREE.Vector3(), direction: new THREE.Vector3(0, 0, -1) });
      },
    };
  };
}

export interface HandEyeSceneParams {
  k: Intrinsics;
  width: number;
  height: number;
  handEyeType: "eye_in_hand" | "eye_to_hand";
  x: { rotation: number[][]; translation: number[] };
  robotPoses: { rotation: number[][]; translation: number[] }[];
  targetPoses: Pose[];
  board: BoardSpec;
  boardTexture?: THREE.Texture | null;
  imageTexture?: THREE.Texture | null;
  layers?: Partial<SceneLayerState>;
  selectedPose?: number;
  tracePoint?: [number, number, number];
}

/** 手眼：基座坐标系下的法兰位姿、相机位姿（F·X 或 X）与每个位姿处的标定板。 */
export function handEyeScene(params: HandEyeSceneParams): SceneSetup {
  return ({ scene, camera, controls }) => {
    const layers = { ...DEFAULT_SCENE_LAYERS, ...params.layers };
    const group = new THREE.Group();
    scene.add(group);
    const handEyeDepth = Math.max(1, params.targetPoses[params.selectedPose ?? 0]?.tvec[2] ?? 320);
    const display = displayIntrinsics(params.k, params.width, params.height, handEyeDepth);
    const baseFrame = coordinateFrame("基座坐标系", 120, layers);
    if (baseFrame) group.add(baseFrame);
    if (layers.labels) group.add(frameLabel("基座坐标系", new THREE.Vector3(0, 150, 0), 30));
    const xMatrix = new THREE.Matrix4().set(
      params.x.rotation[0][0], params.x.rotation[0][1], params.x.rotation[0][2], params.x.translation[0],
      params.x.rotation[1][0], params.x.rotation[1][1], params.x.rotation[1][2], params.x.translation[1],
      params.x.rotation[2][0], params.x.rotation[2][1], params.x.rotation[2][2], params.x.translation[2],
      0, 0, 0, 1,
    );
    const points: THREE.Vector3[] = [new THREE.Vector3()];
    let selectedCameraMatrix: THREE.Matrix4 | null = null;
    const selectedCameraModelInfo: { value?: CameraModelInfo } = {};
    params.robotPoses.forEach((robot, index) => {
      const fMatrix = new THREE.Matrix4().set(
        robot.rotation[0][0], robot.rotation[0][1], robot.rotation[0][2], robot.translation[0],
        robot.rotation[1][0], robot.rotation[1][1], robot.rotation[1][2], robot.translation[1],
        robot.rotation[2][0], robot.rotation[2][1], robot.rotation[2][2], robot.translation[2],
        0, 0, 0, 1,
      );
      const flange = pivot(fMatrix);
      const flangeFrame = coordinateFrame("法兰坐标系", 40, layers);
      if (flangeFrame) flange.add(flangeFrame);
      group.add(flange);
      const cameraMatrix = params.handEyeType === "eye_in_hand" ? fMatrix.clone().multiply(xMatrix) : xMatrix.clone();
      if (index === (params.selectedPose ?? 0)) selectedCameraMatrix = cameraMatrix;
      const cameraPivot = pivot(cameraMatrix);
      const cv = opencvGroup();
      const cameraFrame = coordinateFrame("相机坐标系", 30, layers);
      if (cameraFrame) cv.add(cameraFrame);
      const cameraModel = makeCameraModel(display, display.width, display.height, display.fx, params.imageTexture ?? null, handEyeDepth, layers.labels);
      if (layers.cameras) cv.add(cameraModel);
      if (index === (params.selectedPose ?? 0)) selectedCameraModelInfo.value = cameraModel.userData.cameraModel;
      if (layers.imagePlanes && index === (params.selectedPose ?? 0)) {
        cv.add(makeImagePlane(display, display.width, display.height, null, 0.32));
        const pixelFrame = coordinateFrame("像素坐标系", 40, layers);
        if (pixelFrame) {
          pixelFrame.position.set(-display.cx, -display.cy, display.fx);
          cv.add(pixelFrame);
        }
      }
      const target = params.targetPoses[index];
      if (target) {
        const boardPivot = pivot(poseMatrix(target));
        if (layers.boards) boardPivot.add(makeBoardMesh(params.board, params.boardTexture ?? null));
        const boardFrame = coordinateFrame("标定板坐标系", Math.max(params.board.cols, params.board.rows) * params.board.square_size_mm * 0.22, layers);
        if (boardFrame) boardPivot.add(boardFrame);
        cv.add(boardPivot);
        const boardCenterWorld = new THREE.Vector3().setFromMatrixPosition(cameraMatrix.clone().multiply(poseMatrix(target)));
        points.push(boardCenterWorld);
      }
      cameraPivot.add(cv);
      group.add(cameraPivot);
      setGroupOpacity(cameraPivot, index === (params.selectedPose ?? 0) ? 1 : 0.32);
      setGroupOpacity(flange, index === (params.selectedPose ?? 0) ? 1 : 0.32);
      const cameraPosition = new THREE.Vector3().setFromMatrixPosition(cameraMatrix);
      points.push(cameraPosition, new THREE.Vector3(robot.translation[0], robot.translation[1], robot.translation[2]));
      if (index === (params.selectedPose ?? 0)) {
        points.push(...imagePlaneCorners(display, display.width, display.height).map((corner) => corner.clone().applyMatrix4(cameraMatrix)));
      }
      if (index === 0 && layers.labels) {
        group.add(frameLabel("法兰坐标系", new THREE.Vector3(robot.translation[0], robot.translation[1], robot.translation[2]).add(new THREE.Vector3(0, 55, 0)), 26));
        group.add(
          frameLabel(
            "相机坐标系 O_c",
            cameraPosition.clone().add(new THREE.Vector3(0, 85, 0)),
            26,
          ),
        );
      }
    });
    let pointTrace: SceneDebugInfo["pointTrace"] = null;
    if (params.tracePoint) {
      const robot = params.robotPoses[params.selectedPose ?? 0];
      const fMatrix = new THREE.Matrix4().set(
        robot.rotation[0][0], robot.rotation[0][1], robot.rotation[0][2], robot.translation[0],
        robot.rotation[1][0], robot.rotation[1][1], robot.rotation[1][2], robot.translation[1],
        robot.rotation[2][0], robot.rotation[2][1], robot.rotation[2][2], robot.translation[2],
        0, 0, 0, 1,
      );
      const cameraMatrix = params.handEyeType === "eye_in_hand" ? fMatrix.multiply(xMatrix) : xMatrix.clone();
      // tracePoint 本身就是相机坐标系下的点；cameraMatrix 已是 OpenCV 相机系 → 基座系。
      const cameraPoint = new THREE.Vector3(...params.tracePoint);
      const basePoint = cameraPoint.clone().applyMatrix4(cameraMatrix);
      group.add(line([cameraPoint, basePoint], PALETTE.coral, false, 0.9), new THREE.Mesh(new THREE.SphereGeometry(INTERSECTION_MARKER_RADIUS, 14, 14), new THREE.MeshBasicMaterial({ color: PALETTE.coral })).translateX(basePoint.x).translateY(basePoint.y).translateZ(basePoint.z));
      pointTrace = { from: "相机点", to: "基座点", point: params.tracePoint };
    }
    const opticalAxis: OpticalAxis | undefined = selectedCameraMatrix
      ? {
          origin: new THREE.Vector3().setFromMatrixPosition(selectedCameraMatrix),
          direction: new THREE.Vector3(0, 0, -1).transformDirection(selectedCameraMatrix),
        }
      : undefined;
    setSceneInfo(scene, {
      module: "hand_eye",
      frameNames: ["基座坐标系", "法兰坐标系", "相机坐标系", "标定板坐标系", "像素坐标系"],
      hasCameraBody: layers.cameras,
      cameraModel: selectedCameraModelInfo.value,
      opticalAxis,
      pointTrace,
    });
    return {
      dispose: () => {
      scene.remove(group);
      },
      frame: (camera, controls, preset = "fit") => {
        if (preset === "fit") fitCamera(camera, controls, points);
        else applyViewPreset(camera, controls, points, preset, opticalAxis);
      },
    };
  };
}
