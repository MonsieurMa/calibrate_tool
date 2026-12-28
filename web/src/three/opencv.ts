import * as THREE from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import type { OrbitControls } from "three/addons/controls/OrbitControls.js";

export const PALETTE = {
  primary: 0x6d5dfc,
  coral: 0xff6b6b,
  mint: 0x4ecdc4,
  shadow: 0xb8bcc2,
  text: 0x3d4451,
  base: 0xe0e5ec,
};

/** 所有“线与面相交”标记小球的统一半径（显示单位）：射线∩像平面、追踪示例点、主点、角点极线交点等。 */
export const INTERSECTION_MARKER_RADIUS = 2.4;

export interface BoardSpec {
  kind: "chessboard" | "circles" | "charuco";
  rows: number;
  cols: number;
  square_size_mm: number;
}

export interface Pose {
  rvec: number[];
  tvec: number[];
}

/** OpenCV 相机坐标系（x 右、y 下、z 前）→ Three.js（x 右、y 上、z 朝观察者）：绕 x 轴转 180°。 */
export function opencvGroup(): THREE.Group {
  const group = new THREE.Group();
  group.rotation.x = Math.PI;
  return group;
}

export function rodrigues(rvec: number[]): THREE.Matrix3 {
  const [x, y, z] = rvec;
  const theta = Math.hypot(x, y, z);
  if (theta < 1e-12) return new THREE.Matrix3();
  const kx = x / theta;
  const ky = y / theta;
  const kz = z / theta;
  const c = Math.cos(theta);
  const s = Math.sin(theta);
  const v = 1 - c;
  return new THREE.Matrix3(
    c + kx * kx * v, kx * ky * v - kz * s, kx * kz * v + ky * s,
    ky * kx * v + kz * s, c + ky * ky * v, ky * kz * v - kx * s,
    kz * kx * v - ky * s, kz * ky * v + kx * s, c + kz * kz * v,
  );
}

export function poseMatrix(pose: Pose): THREE.Matrix4 {
  const rotation = rodrigues(pose.rvec);
  return new THREE.Matrix4().set(
    rotation.elements[0], rotation.elements[3], rotation.elements[6], pose.tvec[0],
    rotation.elements[1], rotation.elements[4], rotation.elements[7], pose.tvec[1],
    rotation.elements[2], rotation.elements[5], rotation.elements[8], pose.tvec[2],
    0, 0, 0, 1,
  );
}

export interface Intrinsics {
  fx: number;
  fy: number;
  cx: number;
  cy: number;
}

export interface DisplayIntrinsics extends Intrinsics {
  width: number;
  height: number;
  scale: number;
}

/**
 * 把像素单位的针孔模型缩放到适合与毫米级标定板同场展示的比例。
 * 仅影响 3D 显示；投影关系保持不变，板位姿仍使用真实毫米坐标。
 */
export function displayIntrinsics(
  k: Intrinsics,
  width: number,
  height: number,
  depth: number,
  ratio = 0.22,
): DisplayIntrinsics {
  const scale = Math.max(0.04, Math.min(1, (Math.max(1, depth) * ratio) / Math.max(1, k.fx)));
  return scaleIntrinsics(k, width, height, scale);
}

export function scaleIntrinsics(k: Intrinsics, width: number, height: number, scale: number): DisplayIntrinsics {
  return {
    fx: k.fx * scale,
    fy: k.fy * scale,
    cx: k.cx * scale,
    cy: k.cy * scale,
    width: width * scale,
    height: height * scale,
    scale,
  };
}

export function intrinsicsFromMatrix(matrix: number[][]): Intrinsics {
  return { fx: matrix[0][0], fy: matrix[1][1], cx: matrix[0][2], cy: matrix[1][2] };
}

/**
 * 把板点投影到像素。畸变模型须与标定结果的 distortion_model 一致：
 * - standard（缺省）/ radial_2 / radial_3 / rational_8：径向 + 切向多项式，有理模型分子分母各一组；
 * - fisheye：θ 多项式，OpenCV 约定 x' = (θd/r)·a。
 */
export function projectPoint(
  k: Intrinsics,
  distortion: number[],
  pose: Pose,
  point: number[],
  model: string = "standard_5",
): [number, number] {
  const rotation = rodrigues(pose.rvec);
  const e = rotation.elements;
  const xc = e[0] * point[0] + e[3] * point[1] + e[6] * point[2] + pose.tvec[0];
  const yc = e[1] * point[0] + e[4] * point[1] + e[7] * point[2] + pose.tvec[1];
  const zc = e[2] * point[0] + e[5] * point[1] + e[8] * point[2] + pose.tvec[2];
  const x = xc / zc;
  const y = yc / zc;
  if (model === "fisheye") {
    const [k1 = 0, k2 = 0, k3 = 0, k4 = 0] = distortion;
    const r = Math.hypot(x, y);
    const theta = Math.atan(r);
    const theta2 = theta * theta;
    const thetaD = theta * (1 + k1 * theta2 + k2 * theta2 * theta2 + k3 * theta2 ** 3 + k4 * theta2 ** 4);
    const scale = r > 1e-12 ? thetaD / r : 1;
    return [k.fx * x * scale + k.cx, k.fy * y * scale + k.cy];
  }
  const r2 = x * x + y * y;
  let radial: number;
  let p1 = 0;
  let p2 = 0;
  if (model === "rational_8") {
    const [rk1 = 0, rk2 = 0, rp1 = 0, rp2 = 0, rk3 = 0, rk4 = 0, rk5 = 0, rk6 = 0] = distortion;
    radial =
      (1 + rk1 * r2 + rk2 * r2 * r2 + rk3 * r2 * r2 * r2) /
      (1 + rk4 * r2 + rk5 * r2 * r2 + rk6 * r2 * r2 * r2);
    p1 = rp1;
    p2 = rp2;
  } else {
    const [rk1 = 0, rk2 = 0, rp1 = 0, rp2 = 0, rk3 = 0] = distortion;
    radial = 1 + rk1 * r2 + rk2 * r2 * r2 + rk3 * r2 * r2 * r2;
    p1 = rp1;
    p2 = rp2;
  }
  const xd = x * radial + 2 * p1 * x * y + p2 * (r2 + 2 * x * x);
  const yd = y * radial + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y;
  return [k.fx * xd + k.cx, k.fy * yd + k.cy];
}

export function line(points: THREE.Vector3[], color: number, dashed = false, opacity = 1): THREE.Line {
  const geometry = new THREE.BufferGeometry().setFromPoints(points);
  const material = dashed
    ? new THREE.LineDashedMaterial({ color, dashSize: 12, gapSize: 8, transparent: opacity < 1, opacity })
    : new THREE.LineBasicMaterial({ color, transparent: opacity < 1, opacity });
  const object = new THREE.Line(geometry, material);
  if (dashed) object.computeLineDistances();
  return object;
}

/** 坐标轴统一使用线段 + 锥形箭头，保证每个轴方向可读。 */
function axisArrow(group: THREE.Group, direction: THREE.Vector3, size: number, color: number): void {
  const end = direction.clone().multiplyScalar(size);
  group.add(line([new THREE.Vector3(), end], color));
  const headLength = Math.min(Math.max(size * 0.1, 2.5), 26);
  const headRadius = Math.max(headLength * 0.3, 0.8);
  const cone = new THREE.Mesh(
    new THREE.ConeGeometry(headRadius, headLength, 12),
    new THREE.MeshBasicMaterial({ color }),
  );
  cone.position.copy(end).addScaledVector(direction, -headLength / 2);
  cone.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction);
  group.add(cone);
}

const AXIS_LABEL_COLORS = ["#a93232", "#2e7d32", "#1f4e8c"] as const;

/** 坐标系名称 → 规范轴记号；新增坐标系必须显式补表。 */
export function frameAxisLabels(name: string): [string, string, string?] {
  if (name.includes("左像素坐标系")) return ["u_L", "v_L"];
  if (name.includes("右像素坐标系")) return ["u_R", "v_R"];
  if (name.includes("像素坐标系")) return ["u", "v"];
  if (name.includes("图像坐标系")) return ["x", "y"];
  if (name.includes("左相机坐标系")) return ["X_cL", "Y_cL", "Z_cL"];
  if (name.includes("右相机坐标系")) return ["X_cR", "Y_cR", "Z_cR"];
  if (name.includes("相机坐标系")) return ["X_c", "Y_c", "Z_c"];
  if (name.includes("世界坐标系")) return ["X_w", "Y_w", "Z_w"];
  if (name.includes("标定板坐标系")) return ["X_b", "Y_b", "Z_b"];
  if (name.includes("平台坐标系")) return ["X_p", "Y_p", "Z_p"];
  if (name.includes("基座坐标系")) return ["X_B", "Y_B", "Z_B"];
  if (name.includes("法兰坐标系")) return ["X_F", "Y_F", "Z_F"];
  if (name.includes("校正坐标系")) return ["X_r", "Y_r", "Z_r"];
  throw new Error(`3D 坐标系缺少轴标签映射：${name}；请在 frameAxisLabels 显式补表`);
}

export function frameAxesWithLabels(name: string, size: number, labels = true): THREE.Group {
  const group = new THREE.Group();
  const axisNames = frameAxisLabels(name);
  const axisColors = [0xd9534f, 0x5cb85c, 0x5b9bd5] as const;
  const axes: [THREE.Vector3, number, string, string][] = [
    [new THREE.Vector3(1, 0, 0), axisColors[0], axisNames[0], AXIS_LABEL_COLORS[0]],
    [new THREE.Vector3(0, 1, 0), axisColors[1], axisNames[1], AXIS_LABEL_COLORS[1]],
    [new THREE.Vector3(0, 0, 1), axisColors[2], axisNames[2] ?? "", AXIS_LABEL_COLORS[2]],
  ];
  for (const [direction, color, labelName] of axes) {
    if (!labelName) continue;
    axisArrow(group, direction, size, color);
  }
  if (labels) {
    axes.forEach(([direction, _axisColor, labelName, labelColor]) => {
      if (!labelName) return;
      const sprite = screenLabel(labelName, labelColor, 0.032);
      sprite.position.copy(direction.clone().multiplyScalar(size * 1.15));
      group.add(sprite);
    });
  }
  return group;
}

/** 像素坐标系只有 u/v；u 对应图像 x 方向，v 对应图像 y 方向，没有 z。 */
export function pixelAxes(size: number, labels = false): THREE.Group {
  const group = new THREE.Group();
  const axes: [THREE.Vector3, number, string][] = [
    [new THREE.Vector3(1, 0, 0), 0xd9534f, "u"],
    [new THREE.Vector3(0, 1, 0), 0x5cb85c, "v"],
  ];
  for (const [direction, color, name] of axes) {
    axisArrow(group, direction, size, color);
  }
  if (labels) {
    axes.forEach(([direction, _color, name]) => {
      const labelColor = name === "u" ? "#a93232" : "#2e7d32";
      const label = screenLabel(name, labelColor, 0.032);
      label.position.copy(direction.clone().multiplyScalar(size * 1.15));
      group.add(label);
    });
  }
  return group;
}

/** 图像坐标系：原点在主点，x/y 轴与相机 x/y 轴平行（OpenCV 约定 y 向下）。 */
export function imageAxes(size: number, labels = false): THREE.Group {
  const group = new THREE.Group();
  const axes: [THREE.Vector3, number, string][] = [
    [new THREE.Vector3(1, 0, 0), 0xd9534f, "x"],
    [new THREE.Vector3(0, 1, 0), 0x5cb85c, "y"],
  ];
  for (const [direction, color] of axes) {
    axisArrow(group, direction, size, color);
  }
  if (labels) {
    axes.forEach(([direction, _color, name]) => {
      const labelColor = name === "x" ? "#a93232" : "#2e7d32";
      const label = screenLabel(name, labelColor, 0.032);
      label.position.copy(direction.clone().multiplyScalar(size * 1.15));
      group.add(label);
    });
  }
  return group;
}

/**
 * 弧形变换箭头：从 start 弯到 end 的细曲线箭头，用于“外参 [R|t]”这类会穿过像平面的连线。
 * 给定像平面的中心与半宽高（avoid）时，控制点沿“交点→平面中心”的反方向外推，
 * 保证曲线与 z=像平面的交点落在平面矩形之外；不传 avoid 时按固定比例外弯。
 */
export function transformArc(
  start: THREE.Vector3,
  end: THREE.Vector3,
  color: number,
  opacity = 0.9,
  avoid?: { center: THREE.Vector2; halfX: number; halfY: number; z: number },
): THREE.Group {
  const segment = end.clone().sub(start);
  const length = segment.length();
  if (length < 1e-6) return new THREE.Group();
  const mid = start.clone().add(end).multiplyScalar(0.5);
  // 二次贝塞尔控制点的 z 取中点时，曲线深度恰为线性：与像平面 z 的交点参数固定为 (f−s)/(e−s)，
  // 因此外弯量只影响交点的横向位置，不影响交点在哪里。
  const crossesPlane =
    avoid != null && (start.z - avoid.z) * (end.z - avoid.z) < 0 && Math.abs(end.z - start.z) > 1e-9;
  if (avoid && crossesPlane) {
    const fraction = (avoid.z - start.z) / (end.z - start.z);
    const crossing = start.clone().lerp(end, fraction);
    const outward = new THREE.Vector2(crossing.x - avoid.center.x, crossing.y - avoid.center.y);
    const lateral = outward.length() > 1e-6
      ? outward.clone()
      : new THREE.Vector2(-segment.y, segment.x);
    lateral.normalize();
    const reach = Math.min(
      Math.abs(lateral.x) > 1e-9 ? avoid.halfX / Math.abs(lateral.x) : Number.POSITIVE_INFINITY,
      Math.abs(lateral.y) > 1e-9 ? avoid.halfY / Math.abs(lateral.y) : Number.POSITIVE_INFINITY,
    );
    const travel = 2 * fraction * (1 - fraction);
    const need = reach - outward.length() + 18;
    const bow = Math.max(need / travel, length * 0.18);
    const control = mid.clone().add(new THREE.Vector3(lateral.x * bow, lateral.y * bow, 0));
    return buildArcGroup(start, control, end, color, opacity);
  }
  const perpendicular = new THREE.Vector3(-segment.y, segment.x, 0);
  if (perpendicular.length() < 1e-6) perpendicular.set(1, 0, 0);
  perpendicular.normalize();
  const control = mid.clone().addScaledVector(perpendicular, length * 0.45);
  return buildArcGroup(start, control, end, color, opacity);
}

function buildArcGroup(
  start: THREE.Vector3,
  control: THREE.Vector3,
  end: THREE.Vector3,
  color: number,
  opacity: number,
): THREE.Group {
  const group = new THREE.Group();
  const curve = new THREE.QuadraticBezierCurve3(start, control, end);
  const shaft = new THREE.Mesh(
    new THREE.TubeGeometry(curve, 40, 0.9, 8),
    new THREE.MeshBasicMaterial({ color, transparent: opacity < 1, opacity }),
  );
  const direction = end.clone().sub(control).normalize();
  const headHeight = 9;
  const head = new THREE.Mesh(
    new THREE.ConeGeometry(2, headHeight, 12),
    new THREE.MeshBasicMaterial({ color, transparent: opacity < 1, opacity }),
  );
  head.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction);
  head.position.copy(end).addScaledVector(direction, -headHeight * 0.45);
  group.add(shaft, head);
  return group;
}

/** 带箭头的坐标变换连线，用于“外参/内参”教学标注。 */
export function transformArrow(
  start: THREE.Vector3,
  end: THREE.Vector3,
  color: number,
  opacity = 0.9,
): THREE.Group {
  const group = new THREE.Group();
  const direction = end.clone().sub(start);
  const length = direction.length();
  if (length > 1e-6) {
    const head = Math.min(12, Math.max(4, length * 0.08));
    const shaftEnd = end.clone().addScaledVector(direction.clone().normalize(), -head);
    const shaftLength = start.distanceTo(shaftEnd);
    const radius = Math.max(1.2, Math.min(4, length * 0.006));
    const shaft = new THREE.Mesh(
      new THREE.CylinderGeometry(radius, radius, shaftLength, 10),
      new THREE.MeshBasicMaterial({ color, transparent: true, opacity }),
    );
    shaft.position.copy(start).add(shaftEnd).multiplyScalar(0.5);
    shaft.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.clone().normalize());
    group.add(shaft);
    const cone = new THREE.Mesh(
      new THREE.ConeGeometry(head * 0.55, head, 12),
      new THREE.MeshBasicMaterial({ color, transparent: true, opacity }),
    );
    cone.position.copy(end);
    cone.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.normalize());
    group.add(cone);
  }
  return group;
}

export function textSprite(text: string, color: string): CSS2DObject {
  // 普通注记统一使用浅灰；少数真值等特殊标签允许传入自己的颜色。
  const displayColor = color === "#3d4451" ? "#9aa4b5" : color;
  const outer = document.createElement("div");
  outer.dataset.labelText = text;
  outer.style.pointerEvents = "none";
  outer.style.visibility = "visible";
  const inner = document.createElement("span");
  inner.textContent = text;
  inner.style.display = "inline-block";
  inner.style.padding = "1px 5px";
  inner.style.borderRadius = "999px";
  inner.style.fontFamily = "Inter, system-ui, sans-serif";
  inner.style.fontSize = "9px";
  inner.style.fontWeight = "400";
  inner.style.lineHeight = "1.1";
  inner.style.color = displayColor;
  inner.style.opacity = "0.82";
  inner.style.textShadow = "0 0 4px rgba(224, 229, 236, 0.7)";
  inner.style.whiteSpace = "nowrap";
  inner.style.willChange = "transform";
  inner.style.transform = "translate3d(0, 0, 0)";
  outer.appendChild(inner);
  return new CSS2DObject(outer);
}

/** 屏幕空间恒定字号的标签：场景远近变化时文字大小不变。 */
export function screenLabel(text: string, color = "#3d4451", scale = 0.04): CSS2DObject {
  const label = textSprite(text, color);
  const inner = label.element.firstElementChild as HTMLElement | null;
  if (inner) inner.style.fontSize = `${Math.round(Math.max(12, Math.min(15, scale * 400)))}px`;
  return label;
}

/** 针孔相机线框（OpenCV 坐标系）：视锥四条棱 + 像平面矩形 + 光轴；f 取 fx。 */
export function makeFrustum(k: Intrinsics, width: number, height: number, far: number): THREE.Group {
  const group = new THREE.Group();
  const corners = imagePlaneCorners(k, width, height);
  const origin = new THREE.Vector3();
  const farCorners = corners.map((corner) => corner.clone().multiplyScalar(far / k.fx));
  for (let index = 0; index < 4; index += 1) {
    group.add(line([origin, farCorners[index]], PALETTE.shadow, true, 0.9));
    group.add(line([corners[index], corners[(index + 1) % 4]], PALETTE.primary));
  }
  group.add(line([origin, new THREE.Vector3(0, 0, far)], PALETTE.coral, true, 0.6));
  const frame = new THREE.Mesh(
    new THREE.SphereGeometry(k.fx * 0.006, 12, 12),
    new THREE.MeshBasicMaterial({ color: PALETTE.coral }),
  );
  group.add(frame);
  return group;
}

/** 像平面四个角点在 OpenCV 相机坐标系中的位置：像素 (0,0) 在左上。 */
export function imagePlaneCorners(k: Intrinsics, width: number, height: number): THREE.Vector3[] {
  return [
    new THREE.Vector3(-k.cx, -k.cy, k.fx),
    new THREE.Vector3(width - k.cx, -k.cy, k.fx),
    new THREE.Vector3(width - k.cx, height - k.cy, k.fx),
    new THREE.Vector3(-k.cx, height - k.cy, k.fx),
  ];
}

/** 相机本体是 3D 教学模型：等效凸透镜 + 镜头座圆柱 + 方形机身 + 前/后焦点 + 感光面 + 视锥；比例取自工业相机图纸，尺寸在显示空间归一化。 */
export function makeCameraModel(
  k: Intrinsics,
  width: number,
  height: number,
  far: number,
  sensorImageTexture?: THREE.Texture | null,
  objectDistance?: number,
  showLabels = false,
): THREE.Group {
  const group = new THREE.Group();
  group.add(makeFrustum(k, width, height, far));
  const scale = THREE.MathUtils.clamp(Math.min(width, height) * 0.06, 32, 88);
  // F = 等效像平面到光心的距离；薄透镜公式 1/f = 1/物距 + 1/像距，像距取 F。
  const imagePlaneZ = Math.max(1, far);
  const usedObjectDistance = Math.max(1, objectDistance ?? imagePlaneZ / 0.22);
  const focalLength = (imagePlaneZ * usedObjectDistance) / (usedObjectDistance + imagePlaneZ);

  // 长方体机身 + 同直径镜头座圆柱，比例取自相机图纸（机身长 42、镜头座长 12、截面 29）。
  const bodyLength = 0.875 * (imagePlaneZ + 0.16 * scale);
  const mountLength = (bodyLength * 12) / 42;
  const bodySide = (bodyLength * 29) / 42;
  const mountRadius = bodySide / 2;

  // 凸透镜等效模型：透镜中心在 O_c，扁球体表示双凸透镜；不按光学玻璃物理等比绘制。
  const lensRadius = 0.45 * bodySide;
  const lensHalfThickness = lensRadius * 0.12;
  const lens = new THREE.Mesh(
    new THREE.SphereGeometry(lensRadius, 36, 20),
    new THREE.MeshStandardMaterial({
      color: 0xbfe3ff,
      transparent: true,
      opacity: 0.30,
      roughness: 0.16,
      metalness: 0.02,
      side: THREE.DoubleSide,
    }),
  );
  lens.scale.z = lensHalfThickness / lensRadius;
  lens.position.z = 0;
  const lensRim = new THREE.Mesh(
    new THREE.TorusGeometry(lensRadius, lensRadius * 0.055, 12, 48),
    new THREE.MeshStandardMaterial({
      color: 0x9fd0ff,
      transparent: true,
      opacity: 0.68,
      roughness: 0.22,
      metalness: 0.04,
    }),
  );
  lensRim.position.z = 0;

  const bodyMaterial = new THREE.MeshStandardMaterial({
    color: 0xd3d9e2,
    transparent: true,
    opacity: 0.18,
    roughness: 0.35,
    metalness: 0.05,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  const edgeMaterial = new THREE.LineBasicMaterial({ color: 0x9fd0ff, transparent: true, opacity: 0.78 });

  // 镜头座圆柱：沿光轴 z 从 -m/2 到 +m/2，直径等于机身截面边长；边线只画两端圆口（阈值 30°）。
  const mountGeometry = new THREE.CylinderGeometry(mountRadius, mountRadius, mountLength, 48);
  mountGeometry.rotateX(Math.PI / 2);
  const mount = new THREE.Mesh(mountGeometry, bodyMaterial);
  mount.renderOrder = 4;
  const mountEdges = new THREE.LineSegments(new THREE.EdgesGeometry(mountGeometry, 30), edgeMaterial);
  mountEdges.renderOrder = 5;

  // 感光面在 z=-F，与等效像平面关于光心对称；芯片在感光面之后再留 gap。
  const sensorThickness = scale * 0.06;
  const sensorGap = scale * 0.04;
  const sensorWidth = 0.6 * bodySide;
  const sensorHeight = 0.45 * bodySide;
  const pinLength = 0.05 * bodySide;
  const pinSection = 0.02 * bodySide;
  const markerRadius = Math.max(2.2, scale * 0.045);
  const frontFocus = new THREE.Mesh(
    new THREE.SphereGeometry(markerRadius, 12, 12),
    new THREE.MeshBasicMaterial({ color: PALETTE.mint }),
  );
  frontFocus.position.z = focalLength;
  if (showLabels) {
    const frontFocusLabel = screenLabel("F（前焦点）", "#4ecdc4", 0.032);
    frontFocusLabel.position.set(0, markerRadius * 3 + 10, 0);
    frontFocus.add(frontFocusLabel);
  }
  const backFocus = new THREE.Mesh(
    new THREE.SphereGeometry(markerRadius, 12, 12),
    new THREE.MeshBasicMaterial({ color: PALETTE.coral }),
  );
  backFocus.position.z = -focalLength;
  if (showLabels) {
    const backFocusLabel = screenLabel("F′（后焦点）", "#ff6b6b", 0.032);
    backFocusLabel.position.set(0, markerRadius * 3 + 10, 0);
    backFocus.add(backFocusLabel);
  }
  // 感光面上放“倒像”：与前方等效像平面相比旋转 180°；没有真实/示例图时才退化为浅色膜。
  const invertedTexture = sensorImageTexture ? sensorImageTexture.clone() : null;
  if (invertedTexture) {
    invertedTexture.center.set(0.5, 0.5);
    invertedTexture.rotation = Math.PI;
    invertedTexture.needsUpdate = true;
  }
  const sensorGroup = new THREE.Group();
  sensorGroup.name = "sensorGroup";
  const chipGeometry = new THREE.BoxGeometry(sensorWidth, sensorHeight, sensorThickness);
  const chip = new THREE.Mesh(
    chipGeometry,
    new THREE.MeshStandardMaterial({ color: 0x243244, roughness: 0.55, metalness: 0.1 }),
  );
  const chipZ = -imagePlaneZ - sensorGap - sensorThickness / 2;
  chip.position.z = chipZ;
  chip.renderOrder = 2;
  const photosensitive = new THREE.Mesh(
    new THREE.PlaneGeometry(sensorWidth * 0.86, sensorHeight * 0.86),
    new THREE.MeshBasicMaterial({
      color: invertedTexture ? 0xffffff : PALETTE.mint,
      map: invertedTexture,
      transparent: true,
      opacity: invertedTexture ? 0.94 : 0.55,
      side: THREE.DoubleSide,
      depthWrite: false,
    }),
  );
  photosensitive.position.z = -imagePlaneZ;
  photosensitive.renderOrder = 1;

  const pinSpacing = 0.075 * bodySide;
  const pinCount = {
    top: Math.max(3, Math.floor(sensorWidth / pinSpacing)),
    right: Math.max(3, Math.floor(sensorHeight / pinSpacing)),
    bottom: Math.max(3, Math.floor(sensorWidth / pinSpacing)),
    left: Math.max(3, Math.floor(sensorHeight / pinSpacing)),
  };
  const totalPins = pinCount.top + pinCount.right + pinCount.bottom + pinCount.left;
  const pinMesh = new THREE.InstancedMesh(
    new THREE.BoxGeometry(pinLength, pinSection, pinSection),
    new THREE.MeshStandardMaterial({ color: 0xc9a227, roughness: 0.45, metalness: 0.35 }),
    totalPins,
  );
  pinMesh.name = "sensorPins";
  const pinMatrix = new THREE.Matrix4();
  const pinQuaternionX = new THREE.Quaternion();
  const pinQuaternionY = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.PI / 2);
  const pinScale = new THREE.Vector3(1, 1, 1);
  let pinIndex = 0;
  const addPin = (position: THREE.Vector3, quaternion: THREE.Quaternion): void => {
    pinMatrix.compose(position, quaternion, pinScale);
    pinMesh.setMatrixAt(pinIndex, pinMatrix);
    pinIndex += 1;
  };
  const pinOffset = pinLength / 2;
  for (let index = 0; index < pinCount.top; index += 1) {
    const ratio = (index + 1) / (pinCount.top + 1);
    addPin(
      new THREE.Vector3(-sensorWidth / 2 + sensorWidth * ratio, -sensorHeight / 2 - pinOffset, chipZ),
      pinQuaternionX,
    );
  }
  for (let index = 0; index < pinCount.bottom; index += 1) {
    const ratio = (index + 1) / (pinCount.bottom + 1);
    addPin(
      new THREE.Vector3(-sensorWidth / 2 + sensorWidth * ratio, sensorHeight / 2 + pinOffset, chipZ),
      pinQuaternionX,
    );
  }
  for (let index = 0; index < pinCount.left; index += 1) {
    const ratio = (index + 1) / (pinCount.left + 1);
    addPin(
      new THREE.Vector3(-sensorWidth / 2 - pinOffset, -sensorHeight / 2 + sensorHeight * ratio, chipZ),
      pinQuaternionY,
    );
  }
  for (let index = 0; index < pinCount.right; index += 1) {
    const ratio = (index + 1) / (pinCount.right + 1);
    addPin(
      new THREE.Vector3(sensorWidth / 2 + pinOffset, -sensorHeight / 2 + sensorHeight * ratio, chipZ),
      pinQuaternionY,
    );
  }
  pinMesh.instanceMatrix.needsUpdate = true;
  sensorGroup.add(chip, photosensitive, pinMesh);

  // 方形机身：从圆柱后端向后延伸，包住感光传感器；边线只画长方体棱线（阈值 30°）。
  const bodyZFront = -mountLength / 2;
  const bodyZBack = -(mountLength / 2 + bodyLength);
  const bodyGroup = new THREE.Group();
  bodyGroup.name = "bodyGroup";
  const bodyGeometry = new THREE.BoxGeometry(bodySide, bodySide, bodyLength);
  const body = new THREE.Mesh(bodyGeometry, bodyMaterial);
  body.position.z = (bodyZFront + bodyZBack) / 2;
  body.renderOrder = 4;
  const bodyEdges = new THREE.LineSegments(new THREE.EdgesGeometry(bodyGeometry, 30), edgeMaterial);
  bodyEdges.position.copy(body.position);
  bodyEdges.renderOrder = 5;
  bodyGroup.add(body, bodyEdges);

  const cameraModel = {
    body: { width: bodySide, height: bodySide, zFront: bodyZFront, zBack: bodyZBack },
    lens: { radius: lensRadius, halfThickness: lensHalfThickness, z: 0 },
    sensor: {
      width: sensorWidth,
      height: sensorHeight,
      z: -imagePlaneZ,
      thickness: sensorThickness,
      gap: sensorGap,
      pinLength,
    },
    imagePlaneZ,
    mount: { radius: mountRadius, zFront: mountLength / 2, zBack: -mountLength / 2 },
    focalLength,
    scale,
    pinCount,
    hasCameraBody: true,
  };
  group.userData.cameraModel = cameraModel;
  group.add(
    line([new THREE.Vector3(0, 0, bodyZBack * 1.06), new THREE.Vector3(0, 0, imagePlaneZ)], PALETTE.coral, true, 0.45),
  );
  group.add(lens, lensRim, frontFocus, backFocus, sensorGroup, mount, mountEdges, bodyGroup);
  group.userData.equivalentLens = true;
  group.userData.cameraBody = true;
  return group;
}

/** 像平面：像素 (u,v) ↔ (u−cx, v−cy, f)。贴图时图像顶部朝 −y（OpenCV）。 */
export function makeImagePlane(k: Intrinsics, width: number, height: number, texture: THREE.Texture | null, opacity = 0.7): THREE.Mesh {
  const material = new THREE.MeshBasicMaterial({
    color: texture ? 0xffffff : PALETTE.primary,
    map: texture ?? null,
    transparent: true,
    opacity: texture ? opacity : 0.12,
    side: THREE.DoubleSide,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, height), material);
  mesh.position.set(width / 2 - k.cx, height / 2 - k.cy, k.fx);
  mesh.rotation.x = Math.PI;
  return mesh;
}

export function boardTextureSizeMm(board: BoardSpec): [number, number, number, number] {
  const s = board.square_size_mm;
  if (board.kind === "charuco") return [board.cols * s, board.rows * s, s, s];
  if (board.kind === "circles") return [(board.cols + 1) * s, (board.rows + 1) * s, 0.5 * s, 0.5 * s];
  return [(board.cols + 1) * s, (board.rows + 1) * s, s, s];
}

/** 校正后的俯视贴图贴到板平面：板坐标系原点在第一个角点，贴图四周多出一格边距。 */
export function makeBoardMesh(board: BoardSpec, texture: THREE.Texture | null): THREE.Mesh {
  const [width, height, offsetX, offsetY] = boardTextureSizeMm(board);
  const material = new THREE.MeshStandardMaterial({
    map: texture ?? null,
    color: 0xffffff,
    side: THREE.DoubleSide,
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, height), material);
  mesh.position.set(width / 2 - offsetX, height / 2 - offsetY, 0);
  mesh.rotation.x = Math.PI;
  return mesh;
}

/** 没有真实照片时用的程序化棋盘格。 */
export function proceduralChecker(board: BoardSpec): THREE.CanvasTexture {
  const [widthMm, heightMm, offsetX, offsetY] = boardTextureSizeMm(board);
  const s = board.square_size_mm;
  const px = 8;
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(widthMm * px);
  canvas.height = Math.round(heightMm * px);
  const context = canvas.getContext("2d")!;
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  if (board.kind === "circles") {
    context.fillStyle = "#111111";
    for (let row = 0; row < board.rows; row += 1) {
      for (let col = 0; col < board.cols; col += 1) {
        const shift = board.kind === "circles" && row % 2 === 1 && (board as BoardSpec & { asymmetric?: boolean }).asymmetric ? 0.5 * s : 0;
        context.beginPath();
        context.arc((offsetX + (col + 0.0) * s + shift) * px, (offsetY + row * s) * px, s * px * 0.28, 0, Math.PI * 2);
        context.fill();
      }
    }
  } else {
    context.fillStyle = "#111111";
    const squaresX = board.kind === "charuco" ? board.cols : board.cols + 1;
    const squaresY = board.kind === "charuco" ? board.rows : board.rows + 1;
    const origin = board.kind === "charuco" ? 0 : offsetX - s;
    for (let row = 0; row < squaresY; row += 1) {
      for (let col = 0; col < squaresX; col += 1) {
        if ((row + col) % 2 !== 0) continue;
        context.fillRect((origin + col * s) * px, (origin + row * s) * px, s * px, s * px);
      }
    }
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/**
 * 演示模式图像面：按 K、畸变、板位姿把标定板渲染成一张“成像照片”。
 * canvas 尺寸等于 frame_size，底色浅灰；方格细分成 4×4 小四边形逐个投影填充，
 * 近似畸变下的弯曲边界；圆点板把圆心加一圈圆周点投影后连成多边形填充。
 */
export function demoImageCanvas(
  k: Intrinsics,
  distortion: number[],
  pose: Pose,
  board: BoardSpec,
  width: number,
  height: number,
  asymmetric = false,
): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d")!;
  context.fillStyle = "#d9dde3"; // 底色浅灰
  context.fillRect(0, 0, width, height);
  // 纹理坐标 t（mm）→ 板面坐标：纹理原点相对板坐标原点偏移 (offsetX, offsetY)。
  const [widthMm, heightMm, offsetX, offsetY] = boardTextureSizeMm(board);
  const s = board.square_size_mm;
  const project = (tx: number, ty: number): [number, number] =>
    projectPoint(k, distortion, pose, [tx - offsetX, ty - offsetY, 0]);
  const fillQuad = (corners: [number, number][], color: string): void => {
    context.beginPath();
    context.moveTo(corners[0][0], corners[0][1]);
    for (let index = 1; index < 4; index += 1) context.lineTo(corners[index][0], corners[index][1]);
    context.closePath();
    context.fillStyle = color;
    context.fill();
  };
  // 每个方格细分成 4×4 小四边形，分别投影后填充。
  const fillCell = (tx: number, ty: number, color: string): void => {
    const step = s / 4;
    for (let i = 0; i < 4; i += 1) {
      for (let j = 0; j < 4; j += 1) {
        const x0 = tx + i * step;
        const y0 = ty + j * step;
        fillQuad(
          [project(x0, y0), project(x0 + step, y0), project(x0 + step, y0 + step), project(x0, y0 + step)],
          color,
        );
      }
    }
  };
  if (board.kind === "circles") {
    for (let row = 0; row < board.rows + 1; row += 1) {
      for (let col = 0; col < board.cols + 1; col += 1) {
        fillCell(col * s, row * s, "#ffffff");
      }
    }
    for (let row = 0; row < board.rows; row += 1) {
      const shift = asymmetric && row % 2 === 1 ? 0.5 * s : 0;
      for (let col = 0; col < board.cols; col += 1) {
        const cx = offsetX + col * s + shift;
        const cy = offsetY + row * s;
        const radius = 0.28 * s;
        context.beginPath();
        const center = project(cx, cy);
        context.moveTo(center[0], center[1]);
        for (let i = 0; i <= 16; i += 1) {
          const angle = (i / 16) * Math.PI * 2;
          const point = project(cx + radius * Math.cos(angle), cy + radius * Math.sin(angle));
          context.lineTo(point[0], point[1]);
        }
        context.closePath();
        context.fillStyle = "#111111";
        context.fill();
      }
    }
    return canvas;
  }
  // 棋盘格 / ChArUco：方格黑白交替填充（ChArUco 不画 ArUco 编码，仅示意）。
  const cellsX = board.kind === "charuco" ? board.cols : board.cols + 1;
  const cellsY = board.kind === "charuco" ? board.rows : board.rows + 1;
  for (let row = 0; row < cellsY; row += 1) {
    for (let col = 0; col < cellsX; col += 1) {
      fillCell(col * s, row * s, (row + col) % 2 === 0 ? "#111111" : "#ffffff");
    }
  }
  return canvas;
}

export interface OpticalAxis {
  origin: THREE.Vector3;
  direction: THREE.Vector3;
}

export interface CameraModelInfo {
  body: { width: number; height: number; zFront: number; zBack: number };
  lens: { radius: number; halfThickness: number; z: number };
  sensor: { width: number; height: number; z: number; thickness: number; gap: number; pinLength: number };
  imagePlaneZ: number;
  mount: { radius: number; zFront: number; zBack: number };
  focalLength: number;
  scale: number;
  pinCount: { top: number; right: number; bottom: number; left: number };
  hasCameraBody: boolean;
}

function setCameraView(
  camera: THREE.PerspectiveCamera,
  controls: OrbitControls,
  points: THREE.Vector3[],
  direction: THREE.Vector3,
): void {
  const box = new THREE.Box3();
  for (const point of points) box.expandByPoint(point);
  if (box.isEmpty()) return;
  const center = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3()).length();
  const distance = (size * 0.9) / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  const normalizedDirection = direction.clone().normalize();
  camera.position.copy(center.clone().addScaledVector(normalizedDirection, distance * 0.62));
  camera.near = Math.max(1, distance / 100);
  camera.far = distance * 20;
  controls.target.copy(center);
  // 先用公开 API 关闭阻尼并 update 一次，冲掉拖动残余；再放置新视角并 update，避免旧惯性覆盖拟合结果。
  const previousDamping = controls.enableDamping;
  controls.enableDamping = false;
  controls.update();
  camera.position.copy(center.clone().addScaledVector(normalizedDirection, distance * 0.62));
  controls.target.copy(center);
  controls.update();
  controls.enableDamping = previousDamping;
  camera.updateProjectionMatrix();
}

export type ViewPreset = "fit" | "side" | "three-quarter" | "top" | "behind";

export function fitCamera(camera: THREE.PerspectiveCamera, controls: OrbitControls, points: THREE.Vector3[]): void {
  setCameraView(camera, controls, points, new THREE.Vector3(-1.15, 0.68, 0.82));
}

/**
 * 视角预设：
 * - side/top/three-quarter 是相对世界系的观察方向；
 * - behind 是沿给定相机光轴的负方向后退，观察者始终位于相机背面。
 */
export function applyViewPreset(
  camera: THREE.PerspectiveCamera,
  controls: OrbitControls,
  points: THREE.Vector3[],
  preset: Exclude<ViewPreset, "fit">,
  opticalAxis?: OpticalAxis,
): void {
  const worldDirections: Partial<Record<Exclude<ViewPreset, "fit">, THREE.Vector3>> = {
    side: new THREE.Vector3(-1, 0, 0),
    "three-quarter": new THREE.Vector3(-1.15, 0.68, 0.82),
    top: new THREE.Vector3(0, 1, 0.001),
  };
  const direction =
    preset === "behind"
      ? (opticalAxis?.direction ?? new THREE.Vector3(0, 0, 1)).clone().multiplyScalar(-1)
      : (worldDirections[preset] as THREE.Vector3).clone();
  setCameraView(camera, controls, points, direction);
}

export function disposeObject(root: THREE.Object3D): void {
  root.traverse((object) => {
    if (object instanceof CSS2DObject) object.element.remove();
    const mesh = object as THREE.Mesh;
    if (mesh.geometry) mesh.geometry.dispose();
    const material = (mesh as THREE.Mesh).material as THREE.Material | THREE.Material[] | undefined;
    if (Array.isArray(material)) material.forEach((item) => item.dispose());
    else if (material) {
      const map = (material as THREE.MeshBasicMaterial).map;
      if (map) map.dispose();
      material.dispose();
    }
  });
}
