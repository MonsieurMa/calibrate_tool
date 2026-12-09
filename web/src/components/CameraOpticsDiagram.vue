<template>
  <figure class="optics" data-testid="camera-optics-diagram" aria-label="张氏标定针孔成像与焦平面示意图">
    <svg viewBox="0 0 1200 680" role="presentation">
      <defs>
        <marker id="optics-dim" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 Z" class="marker-dim" />
        </marker>
        <marker id="optics-camera" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 Z" class="marker-camera" />
        </marker>
        <marker id="optics-image" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 Z" class="marker-image" />
        </marker>
        <marker id="optics-pixel" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 Z" class="marker-pixel" />
        </marker>
        <marker id="optics-offset" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto">
          <path d="M0,0 L9,4.5 L0,9 Z" class="marker-offset" />
        </marker>
        <pattern id="optics-pixel-grid" width="20" height="20" patternUnits="userSpaceOnUse">
          <path d="M20 0 L0 0 0 20" fill="none" class="pixel-grid" />
        </pattern>
      </defs>

      <!-- 主视图：光轴、透镜、焦点、等效像平面、实体传感器 -->
      <g class="optics-main">
        <line x1="30" y1="360" x2="780" y2="360" class="optical-axis" marker-end="url(#optics-dim)" />
        <text x="690" y="342" class="label-muted">光轴 Z_c（点划线）</text>
        <text x="700" y="392" class="label-muted">→ 景物</text>

        <path d="M430 220 C 398 270, 398 450, 430 500 C 462 450, 462 270, 430 220 Z" class="lens" />
        <line x1="430" y1="220" x2="430" y2="500" class="lens-axis" />

        <polygon points="570,230 655,265 655,505 570,470" class="image-plane" />
        <text x="614" y="346" class="plane-watermark">等效</text>
        <text x="614" y="368" class="plane-watermark">虚拟</text>
        <text x="480" y="176" class="label-image">等效像平面（虚拟投影面，z = f）</text>
        <text x="480" y="196" class="label-muted">非实体玻璃 / 滤光片；物理清晰像面在镜后 v 处</text>

        <circle cx="590" cy="360" r="5" class="focus-front" />
        <line x1="580" y1="360" x2="600" y2="360" class="origin-cross" />
        <line x1="590" y1="350" x2="590" y2="370" class="origin-cross" />
        <text x="480" y="338" class="label-image">F（前焦点）</text>
        <text x="460" y="382" class="label-image">O（主点，图像坐标系原点）</text>
        <text x="460" y="404" class="label-muted">F 与 O 重合：光轴 ∩ 像平面</text>

        <circle cx="280" cy="360" r="5" class="focus-back" />
        <text x="250" y="394" class="label-muted">F′（后焦点）</text>

        <!-- 实体感光传感器：感光面朝镜头（右），引脚朝背面（左） -->
        <rect x="70" y="250" width="40" height="220" rx="4" class="sensor-body" />
        <rect x="106" y="250" width="6" height="220" class="sensor-face" />
        <rect x="62" y="270" width="8" height="16" class="sensor-pin" />
        <rect x="62" y="300" width="8" height="16" class="sensor-pin" />
        <rect x="62" y="330" width="8" height="16" class="sensor-pin" />
        <rect x="62" y="360" width="8" height="16" class="sensor-pin" />
        <rect x="62" y="390" width="8" height="16" class="sensor-pin" />
        <rect x="62" y="420" width="8" height="16" class="sensor-pin" />
        <text x="20" y="536" class="label-muted">工业相机感光传感器 = 物理清晰像面（镜后 v 处）</text>
        <text x="20" y="556" class="label-muted">实体感光面位于镜后，所成像是倒像，读出时翻转后与图像坐标系一致</text>

        <!-- 焦距 f：前（光心 → 等效像平面） -->
        <line x1="430" y1="300" x2="590" y2="300" class="dimension" marker-start="url(#optics-dim)" marker-end="url(#optics-dim)" />
        <text x="505" y="286" class="label-dim">焦距 f</text>
        <!-- 焦距 f：后（光心 → 后焦点） -->
        <line x1="280" y1="420" x2="430" y2="420" class="dimension" marker-start="url(#optics-dim)" marker-end="url(#optics-dim)" />
        <text x="355" y="440" class="label-dim">焦距 f</text>
        <!-- 像距 v：光心/像方主平面 → 实体感光面；薄透镜近似 H′ ≈ O_c -->
        <line x1="112" y1="470" x2="430" y2="470" class="dimension" marker-start="url(#optics-dim)" marker-end="url(#optics-dim)" />
        <text x="270" y="490" class="label-dim">像距 v（v &gt; f）</text>
        <text x="235" y="512" class="label-muted">v 量自光心 O_c / 像方主平面 H′ → 感光面；薄透镜近似 H′ ≈ O_c</text>

        <!-- 相机坐标系：Z_c 向景物，Y_c 向下，X_c 垂直纸面向外 -->
        <line x1="430" y1="360" x2="540" y2="360" class="axis-camera" marker-end="url(#optics-camera)" />
        <text x="546" y="354" class="label-camera">Z_c</text>
        <line x1="430" y1="360" x2="430" y2="470" class="axis-camera" marker-end="url(#optics-camera)" />
        <text x="440" y="464" class="label-camera">Y_c</text>
        <line x1="430" y1="360" x2="370" y2="310" class="axis-camera" marker-end="url(#optics-camera)" />
        <text x="270" y="294" class="label-camera">X_c（⊙ 向外）</text>
        <circle cx="430" cy="360" r="3.5" class="origin" />
        <text x="336" y="342" class="label-camera">光心 O_c</text>
        <text x="440" y="524" class="label-muted">H′：像方主平面（薄透镜近似与 O_c 重合）</text>
        <text x="108" y="214" class="label-camera">相机坐标系（右手系）</text>
        <text x="108" y="234" class="label-muted">X_c × Y_c = Z_c</text>
        <text x="108" y="252" class="label-muted">X_c、Y_c ⊥ Z_c，平行于等效像平面</text>
      </g>

      <!-- 像平面正面细节 -->
      <g class="optics-inset">
        <line x1="590" y1="300" x2="850" y2="180" class="leader-image" />
        <text x="660" y="240" class="label-image">像平面正面细节</text>

        <text x="1010" y="92" class="inset-title">有效成像区（正面视图）</text>
        <rect x="860" y="110" width="260" height="220" class="image-area" />
        <rect x="860" y="110" width="260" height="220" fill="url(#optics-pixel-grid)" class="pixel-grid-fill" />

        <!-- 像素坐标系：原点在有效成像区左上角 -->
        <rect x="856" y="106" width="8" height="8" class="origin-pixel" />
        <text x="842" y="98" class="label-pixel">O_uv（像素坐标系原点）</text>
        <line x1="860" y1="110" x2="1000" y2="110" class="axis-pixel" marker-end="url(#optics-pixel)" />
        <line x1="860" y1="110" x2="860" y2="250" class="axis-pixel" marker-end="url(#optics-pixel)" />
        <text x="1006" y="104" class="label-pixel">u</text>
        <text x="844" y="266" class="label-pixel">v</text>
        <text x="872" y="300" class="label-pixel">像素坐标系</text>

        <!-- 图像坐标系：原点在主点 O -->
        <circle cx="1020" cy="240" r="5" class="origin-image" />
        <line x1="1012" y1="240" x2="1028" y2="240" class="origin-cross" />
        <line x1="1020" y1="232" x2="1020" y2="248" class="origin-cross" />
        <line x1="1020" y1="240" x2="1110" y2="240" class="axis-image" marker-end="url(#optics-image)" />
        <line x1="1020" y1="240" x2="1020" y2="310" class="axis-image" marker-end="url(#optics-image)" />
        <text x="1116" y="234" class="label-image">x</text>
        <text x="1026" y="326" class="label-image">y</text>
        <text x="1060" y="326" class="label-image">图像坐标系</text>
        <text x="1044" y="266" class="label-image">O（主点）</text>

        <!-- 图像中心 C 与主点偏移 -->
        <circle cx="990" cy="220" r="7" class="image-center" />
        <text x="880" y="198" class="label-image">图像中心 C（有效成像区几何中心）</text>
        <line x1="990" y1="220" x2="1020" y2="240" class="offset-arrow" marker-end="url(#optics-offset)" />
        <text x="1000" y="176" class="label-offset">主点偏移（示意，非等比）</text>

        <text x="860" y="360" class="label-muted">C = 有效成像区几何中心</text>
        <text x="860" y="380" class="label-muted">C 像素坐标 ((W−1)/2, (H−1)/2)</text>
        <text x="860" y="400" class="label-muted">O 像素坐标 (u₀, v₀)</text>
        <text x="860" y="420" class="label-muted">O_uv 在有效成像区左上角，不在封装角上</text>
        <text x="860" y="440" class="label-muted">C、O_uv 相对有效成像区定义，不相对器件封装</text>
        <text x="860" y="460" class="label-muted">正面视图：x ∥ X_c，y ∥ Y_c；侧视图：X_c ⊙ 向外</text>
      </g>

      <!-- 图例 -->
      <g class="optics-legend">
        <line x1="70" y1="584" x2="110" y2="584" class="legend-camera" />
        <text x="120" y="589" class="label-muted">相机坐标系 O_c：X_c / Y_c / Z_c（右手系）</text>
        <line x1="440" y1="584" x2="480" y2="584" class="legend-image" />
        <text x="490" y="589" class="label-muted">图像坐标系 O-xy：x / y（原点=主点）</text>
        <line x1="790" y1="584" x2="830" y2="584" class="legend-pixel" />
        <text x="840" y="589" class="label-muted">像素坐标系 O-uv：u / v（原点=左上）</text>
        <line x1="70" y1="620" x2="110" y2="620" class="legend-offset" />
        <text x="120" y="625" class="label-muted">主点偏移 C → O（示意，非等比）</text>
        <text x="440" y="625" class="label-muted">所有长度为示意，非等比；实体传感器仅作器件示意，不承担坐标系定义</text>
        <text x="120" y="652" class="label-muted">等效像平面是虚拟 / 归一化投影抽象；物理清晰像面位于镜后 v 处。</text>
      </g>
    </svg>
  </figure>
</template>

<style scoped>
.optics {
  margin: 12px 0 0;
  padding: 12px;
  border-radius: 8px;
  box-shadow: var(--shadow-inset);
  overflow-x: auto;
}

svg {
  display: block;
  min-width: 980px;
  width: 100%;
  height: auto;
}

.optical-axis {
  stroke: #7b8794;
  stroke-width: 2;
  stroke-dasharray: 14 5 2 5;
}

.lens {
  fill: rgb(109 93 252 / 12%);
  stroke: #6d5dfc;
  stroke-width: 2.5;
}

.lens-axis {
  stroke: #6d5dfc;
  stroke-width: 1;
  stroke-dasharray: 3 4;
  opacity: 0.55;
}

.image-plane {
  fill: rgb(78 205 196 / 8%);
  stroke: #2e9e6b;
  stroke-width: 2;
  stroke-dasharray: 10 6;
}

.plane-watermark {
  fill: #217a52;
  font-size: 15px;
  font-weight: 600;
  opacity: 0.36;
  text-anchor: middle;
}

.focus-front {
  fill: #2e9e6b;
  stroke: #ffffff;
  stroke-width: 1.5;
}

.focus-back {
  fill: #7b8794;
  stroke: #ffffff;
  stroke-width: 1.5;
}

.dimension {
  stroke: #7b8794;
  stroke-width: 1.5;
}

.marker-dim {
  fill: #7b8794;
}

.sensor-body {
  fill: #dfe4ea;
  stroke: #9aa4b5;
  stroke-width: 1.5;
}

.sensor-face {
  fill: #2e9e6b;
  opacity: 0.85;
}

.sensor-pin {
  fill: #c9a227;
  stroke: #8a6d12;
  stroke-width: 0.5;
}

.axis-camera {
  stroke: #3b82f6;
  stroke-width: 3;
}

.axis-image {
  stroke: #2e9e6b;
  stroke-width: 3;
}

.axis-pixel {
  stroke: #8e7cf7;
  stroke-width: 2.5;
}

.offset-arrow {
  stroke: #ff5722;
  stroke-width: 3.5;
}

.marker-camera {
  fill: #3b82f6;
}

.marker-image {
  fill: #2e9e6b;
}

.marker-pixel {
  fill: #8e7cf7;
}

.marker-offset {
  fill: #ff5722;
}

.origin {
  fill: #3b82f6;
}

.origin-cross {
  stroke: #ffffff;
  stroke-width: 1.5;
}

.origin-image {
  fill: #2e9e6b;
  stroke: #ffffff;
  stroke-width: 1.5;
}

.image-center {
  fill: #ffffff;
  stroke: #2e9e6b;
  stroke-width: 2.5;
}

.origin-pixel {
  fill: #ffffff;
  stroke: #8e7cf7;
  stroke-width: 2.5;
}

.image-area {
  fill: #ffffff;
  stroke: #2e9e6b;
  stroke-width: 2.5;
}

.pixel-grid-fill {
  opacity: 0.55;
}

.pixel-grid {
  stroke: #d6dae2;
  stroke-width: 1;
}

.leader-image {
  stroke: #2e9e6b;
  stroke-width: 1.5;
  stroke-dasharray: 6 5;
  opacity: 0.7;
}

.legend-camera {
  stroke: #3b82f6;
  stroke-width: 3;
}

.legend-image {
  stroke: #2e9e6b;
  stroke-width: 3;
}

.legend-pixel {
  stroke: #8e7cf7;
  stroke-width: 3;
}

.legend-offset {
  stroke: #ff5722;
  stroke-width: 3.5;
}

.label-camera,
.label-image,
.label-pixel,
.label-offset,
.label-dim,
.inset-title {
  font-size: 13px;
  font-weight: 600;
}

.label-camera {
  fill: #1d4ed8;
}

.label-image {
  fill: #217a52;
}

.label-pixel {
  fill: #6f5bd6;
}

.label-offset {
  fill: #d84315;
}

.label-dim {
  fill: #5f6b7a;
}

.label-muted {
  fill: #6b7280;
  font-size: 12px;
}

.inset-title {
  fill: #3d4451;
}
</style>
