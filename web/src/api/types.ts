export interface User {
  id: string;
  nickname: string;
  created_at: string;
}

export interface SessionInfo {
  id: string;
  user_id?: string;
  title: string;
  created_at: string;
  updated_at: string;
  is_sample: boolean;
}

export interface DeviceRef {
  kind: "opencv" | "genicam" | "simulator";
  index: number;
  backend: string;
  label: string;
}

export interface CameraStatus {
  leased_by: string | null;
  leased_by_ip: string | null;
  device: DeviceRef | null;
}

export interface Overlay {
  ok: boolean;
  message: string;
  points: [number, number][];
  ids: number[];
  sharpness?: number;
  area_ratio?: number;
  spread?: number;
  accepted?: boolean;
  rejection_reason?: string | null;
}

export interface PreviewHeader {
  seq: number;
  w: number;
  h: number;
  scale: number;
  overlay: Overlay;
}

export interface BoardConfig {
  kind: "chessboard" | "circles" | "charuco";
  rows: number;
  cols: number;
  square_size_mm: number;
  marker_size_mm: number;
  dictionary: string;
  asymmetric: boolean;
  charuco_min_markers: number;
  charuco_min_corners: number;
  charuco_min_marker_id: number;
  charuco_origin_black: boolean;
  circle_black: boolean;
}

export interface IntrinsicsSource {
  kind: "none" | "result" | "manual";
  result_id: string | null;
  text: string;
}

export interface SampleRecord {
  id: string;
  path: string;
  name: string;
  created_at: string;
  source: string;
  ok: boolean | null;
  point_count: number | null;
  frame_size: [number, number] | null;
  message: string | null;
  reprojection_error_px: number | null;
  accepted?: boolean;
  rejection_reason?: string | null;
  sharpness?: number;
  area_ratio?: number;
  spread?: number;
}

export interface ResultSummary {
  rms: number;
  calibration_type: string;
  distortion_model?: string;
  hand_eye_type?: string;
  method?: string;
  undistorted?: boolean;
  sample_count?: number;
  pair_count?: number;
  intrinsics_mode?: string;
}

export interface ResultMeta {
  id: string;
  module: string;
  kind: string;
  title: string;
  created_at: string;
  summary: ResultSummary;
}

export interface ResultValueEntry {
  key: string;
  kind: "scalar" | "vector" | "matrix" | "json";
  text: string;
}

export interface JobSnapshot {
  id: string;
  kind: string;
  status: "queued" | "running" | "done" | "failed";
  progress: number;
  message: string;
  result: ResultMeta | null;
  error: string | null;
  created_at: string;
}

export interface Matrix {
  name: string;
  rows: number;
  cols: number;
  values: number[][];
  note: string;
}

export interface ProcessStep {
  id: string;
  title: string;
  formula: string;
  text: string;
  matrices: Matrix[];
  values: Record<string, unknown>;
}

export interface Process {
  module: string;
  title: string;
  steps: ProcessStep[];
}

export interface DirectoryEntry {
  name: string;
  path: string;
  is_dir: boolean;
  is_image: boolean;
}
