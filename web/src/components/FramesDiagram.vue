<script setup lang="ts">
import { computed } from "vue";

export type FrameVariant = "chain4" | "nine" | "stereo" | "hand_eye";

const props = defineProps<{ variant: FrameVariant }>();

const viewBox = computed(() => {
  if (props.variant === "nine") return "0 0 760 292";
  if (props.variant === "stereo" || props.variant === "hand_eye") return "0 0 760 336";
  return "0 0 760 260";
});
</script>

<template>
  <figure class="frames" data-testid="frames-diagram" aria-label="标定坐标系示意图">
    <svg :viewBox="viewBox" role="presentation">
      <defs>
        <marker id="frames-arrow" markerWidth="7" markerHeight="7" refX="7" refY="3.5" orient="auto">
          <path d="M0,0 L7,3.5 L0,7 Z" class="marker-main" />
        </marker>
        <marker id="frames-axis-x" markerWidth="6" markerHeight="6" refX="6" refY="3" orient="auto">
          <path d="M0,0 L6,3 L0,6 Z" class="marker-x" />
        </marker>
        <marker id="frames-axis-y" markerWidth="6" markerHeight="6" refX="6" refY="3" orient="auto">
          <path d="M0,0 L6,3 L0,6 Z" class="marker-y" />
        </marker>
        <marker id="frames-axis-z" markerWidth="6" markerHeight="6" refX="6" refY="3" orient="auto">
          <path d="M0,0 L6,3 L0,6 Z" class="marker-z" />
        </marker>
      </defs>

      <g v-if="variant === 'chain4'">
        <text class="chain-title" x="24" y="32">四级坐标链：世界 / 标定板 O_w/O_b → 相机 O_c → 图像 O-xy → 像素 O-uv</text>
        <rect class="node" x="18" y="76" width="156" height="118" rx="18" />
        <g transform="translate(52 118)">
          <line class="axis-x" x1="0" y1="0" x2="42" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="34" marker-end="url(#frames-axis-y)" />
          <line class="axis-z" x1="0" y1="0" x2="-24" y2="-20" marker-end="url(#frames-axis-z)" />
        </g>
        <text class="node-title" x="94" y="100">世界 / 标定板坐标系</text>
        <text class="node-text" x="94" y="176">O_w / O_b · mm</text>

        <line class="flow" x1="178" y1="136" x2="216" y2="136" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="197" y="121">外参</text>
        <text class="edge-sub" x="197" y="156">[R|t]</text>

        <rect class="node" x="220" y="76" width="156" height="118" rx="18" />
        <g transform="translate(256 122)">
          <line class="axis-x" x1="0" y1="0" x2="40" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="32" marker-end="url(#frames-axis-y)" />
          <line class="axis-z" x1="0" y1="0" x2="-24" y2="-20" marker-end="url(#frames-axis-z)" />
        </g>
        <text class="node-title" x="298" y="100">相机坐标系</text>
        <text class="node-text" x="298" y="176">O_c · P_c · mm</text>

        <line class="flow" x1="380" y1="136" x2="418" y2="136" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="399" y="121">内参</text>
        <text class="edge-sub" x="399" y="156">K</text>

        <rect class="node" x="422" y="76" width="150" height="118" rx="18" />
        <g transform="translate(460 118)">
          <line class="axis-x" x1="0" y1="0" x2="42" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="30" marker-end="url(#frames-axis-y)" />
        </g>
        <circle class="dot" cx="484" cy="148" r="4" />
        <text class="dot-label" x="492" y="152">主点 (cx, cy)</text>
        <text class="node-title" x="497" y="100">图像坐标系</text>
        <text class="node-text" x="497" y="176">O-xy · 主点 · mm</text>

        <line class="flow" x1="576" y1="136" x2="614" y2="136" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="595" y="121">像素化</text>
        <text class="edge-sub" x="595" y="156">u, v</text>

        <rect class="node" x="618" y="76" width="122" height="118" rx="18" />
        <g transform="translate(652 118)">
          <line class="axis-u" x1="0" y1="0" x2="40" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-v" x1="0" y1="0" x2="0" y2="30" marker-end="url(#frames-axis-y)" />
        </g>
        <text class="node-title" x="679" y="100">像素坐标系</text>
        <text class="node-text" x="679" y="176">O-uv · (u,v) · px</text>
        <text class="footer" x="380" y="232">外参 [R|t]：P_c = R P_w + t；内参 K：P_c → (x, y) → (u, v)；相机 Z 轴穿过主点 (cx, cy)，不是像素原点 (0,0)。</text>
      </g>

      <g v-else-if="variant === 'nine'">
        <text class="chain-title" x="24" y="32">平面单应：像素坐标系 → 平台坐标系</text>
        <rect class="node" x="24" y="64" width="248" height="184" rx="18" />
        <g transform="translate(66 112)">
          <line class="axis-u" x1="0" y1="0" x2="68" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-v" x1="0" y1="0" x2="0" y2="56" marker-end="url(#frames-axis-y)" />
          <text class="axis-label" x="76" y="4">u</text>
          <text class="axis-label" x="-12" y="64">v</text>
        </g>
        <text class="node-title" x="148" y="88">像素坐标系</text>
        <template v-for="row in 3" :key="`pixel-${row}`">
          <circle v-for="col in 3" :key="`pixel-${row}-${col}`" class="dot" :cx="84 + (col - 1) * 46" :cy="128 + (row - 1) * 38" r="4" />
        </template>
        <text class="node-text" x="148" y="230">图像点自动识别 · px</text>

        <line class="flow" x1="282" y1="137" x2="454" y2="137" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="368" y="117">单应 H</text>
        <text class="edge-sub" x="368" y="162">s·(X,Y,1)ᵀ = H·(u,v,1)ᵀ</text>

        <rect class="node" x="462" y="64" width="274" height="184" rx="18" />
        <g transform="translate(510 112)">
          <line class="axis-x" x1="0" y1="0" x2="76" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="60" marker-end="url(#frames-axis-y)" />
          <text class="axis-label" x="84" y="4">X</text>
          <text class="axis-label" x="-12" y="68">Y</text>
        </g>
        <text class="node-title" x="599" y="88">平台坐标系</text>
        <template v-for="row in 3" :key="`stage-${row}`">
          <template v-for="col in 3" :key="`stage-${row}-${col}`">
            <circle class="dot" :cx="548 + (row - 1) * 44" :cy="124 + (col - 1) * 30" r="4" />
          </template>
        </template>
        <text class="node-text" x="599" y="230">机械示教 / 量具 · mm</text>
        <text class="footer" x="380" y="272">H 是 3×3 平面映射，不经过相机坐标系；若畸变明显，先用 K、d 去畸变，再套用同一 H。</text>
      </g>

      <g v-else-if="variant === 'stereo'">
        <text class="chain-title" x="24" y="32">双目坐标链：左相机 → 右相机 → 校正坐标系</text>
        <rect class="node" x="24" y="64" width="216" height="146" rx="18" />
        <g transform="translate(80 122)">
          <line class="axis-x" x1="0" y1="0" x2="54" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="44" marker-end="url(#frames-axis-y)" />
          <line class="axis-z" x1="0" y1="0" x2="-28" y2="-24" marker-end="url(#frames-axis-z)" />
        </g>
        <circle class="optic" cx="80" cy="122" r="9" />
        <text class="node-title" x="132" y="88">左相机</text>
        <text class="node-text" x="132" y="196">参考系 / P_L</text>

        <line class="flow baseline" x1="144" y1="122" x2="466" y2="122" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="305" y="102">基线 b / T</text>
        <text class="edge-sub" x="305" y="145">R · T：左 → 右</text>

        <rect class="node" x="474" y="64" width="216" height="146" rx="18" />
        <g transform="translate(530 122)">
          <line class="axis-x" x1="0" y1="0" x2="54" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="44" marker-end="url(#frames-axis-y)" />
          <line class="axis-z" x1="0" y1="0" x2="-28" y2="-24" marker-end="url(#frames-axis-z)" />
        </g>
        <circle class="optic" cx="530" cy="122" r="9" />
        <text class="node-title" x="582" y="88">右相机</text>
        <text class="node-text" x="582" y="196">目标系 / P_R = R·P_L + T</text>

        <path class="flow curve" d="M132 214 C280 254 440 254 588 214" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="360" y="280">校正：R1 / R2 / P1 / P2 → 行对齐</text>
        <text class="footer" x="380" y="308">校正后两幅图像的极线在同一行，视差 d 与基线 b 共同给出深度 Z = fx·b / d。</text>
      </g>

      <g v-else>
        <text class="chain-title" x="24" y="32">手眼闭环：基座 → 法兰 → 相机 → 标定板</text>
        <rect class="node" x="22" y="76" width="154" height="108" rx="18" />
        <g transform="translate(58 116)">
          <line class="axis-x" x1="0" y1="0" x2="40" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="32" marker-end="url(#frames-axis-y)" />
          <line class="axis-z" x1="0" y1="0" x2="-22" y2="-18" marker-end="url(#frames-axis-z)" />
        </g>
        <text class="node-title" x="99" y="100">基座 B</text>
        <text class="node-text" x="99" y="170">机器人基准</text>

        <line class="flow" x1="180" y1="130" x2="222" y2="130" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="201" y="113">法兰位姿</text>
        <text class="edge-sub" x="201" y="151">F</text>

        <rect class="node" x="226" y="76" width="154" height="108" rx="18" />
        <g transform="translate(262 116)">
          <line class="axis-x" x1="0" y1="0" x2="38" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="30" marker-end="url(#frames-axis-y)" />
        </g>
        <text class="node-title" x="303" y="100">法兰 F</text>
        <text class="node-text" x="303" y="170">G_flange_to_base</text>

        <line class="flow" x1="384" y1="130" x2="426" y2="130" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="405" y="113">手眼 X</text>
        <text class="edge-sub" x="405" y="151">眼在手</text>

        <rect class="node" x="430" y="76" width="154" height="108" rx="18" />
        <g transform="translate(466 116)">
          <line class="axis-x" x1="0" y1="0" x2="38" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="30" marker-end="url(#frames-axis-y)" />
          <line class="axis-z" x1="0" y1="0" x2="-22" y2="-18" marker-end="url(#frames-axis-z)" />
        </g>
        <text class="node-title" x="507" y="100">相机 C</text>
        <text class="node-text" x="507" y="170">C_b = F · X</text>

        <line class="flow" x1="588" y1="130" x2="630" y2="130" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="609" y="113">PnP</text>
        <text class="edge-sub" x="609" y="151">C_i</text>

        <rect class="node" x="634" y="76" width="102" height="108" rx="18" />
        <g transform="translate(666 116)">
          <line class="axis-x" x1="0" y1="0" x2="30" y2="0" marker-end="url(#frames-axis-x)" />
          <line class="axis-y" x1="0" y1="0" x2="0" y2="28" marker-end="url(#frames-axis-y)" />
        </g>
        <text class="node-title" x="685" y="100">标定板 O</text>
        <text class="node-text" x="685" y="170">z = 0</text>

        <path class="flow curve" d="M685 192 C520 238 230 238 99 192" marker-end="url(#frames-arrow)" />
        <text class="edge-label" x="392" y="276">眼在外：X 本身是相机 → 基座；标定板随法兰固定偏移 M 运动</text>
        <text class="footer" x="380" y="306">多次运动使 A·X = X·B 成立；X 是把视觉位姿接入机器人坐标系的固定变换。</text>
      </g>
    </svg>
  </figure>
</template>

<style scoped>
.frames {
  margin: 0;
  padding: 12px;
  border-radius: 8px;
  box-shadow: var(--shadow-inset);
  overflow-x: auto;
}

svg {
  display: block;
  min-width: 620px;
  width: 100%;
  height: auto;
}

.node {
  fill: var(--color-base);
  filter: drop-shadow(4px 4px 8px rgb(184 188 194 / 78%)) drop-shadow(-4px -4px 8px rgb(255 255 255 / 92%));
}

.chain-title,
.node-title,
.edge-label {
  fill: var(--color-text);
  font-size: 14px;
  font-weight: 600;
  text-anchor: middle;
}

.chain-title {
  text-anchor: start;
}

.node-text,
.edge-sub,
.footer {
  fill: var(--color-text-muted);
  font-size: 12px;
  text-anchor: middle;
}

.footer {
  font-size: 13px;
}

.flow {
  stroke: var(--color-blurple);
  stroke-width: 2.5;
  fill: none;
}

.baseline {
  stroke-width: 4;
}

.curve {
  stroke-dasharray: 8 6;
}

.axis-x,
.axis-u {
  stroke: var(--color-coral);
  stroke-width: 2.5;
}

.axis-y,
.axis-v {
  stroke: var(--color-mint);
  stroke-width: 2.5;
}

.axis-z {
  stroke: var(--color-blurple);
  stroke-width: 2.5;
}

.axis-label {
  fill: var(--color-text);
  font-size: 12px;
  font-weight: 600;
}

.dot {
  fill: var(--color-blurple);
  opacity: 0.76;
}

.dot-label {
  fill: var(--color-text-muted);
  font-size: 11px;
  text-anchor: start;
}

.optic {
  fill: var(--color-base);
  stroke: var(--color-blurple);
  stroke-width: 2.5;
}

.marker-main {
  fill: var(--color-blurple);
}

.marker-x {
  fill: var(--color-coral);
}

.marker-y {
  fill: var(--color-mint);
}

.marker-z {
  fill: var(--color-blurple);
}
</style>

