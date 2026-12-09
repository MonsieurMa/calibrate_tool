<script setup lang="ts">
import { computed, defineAsyncComponent, type Component } from "vue";

const props = defineProps<{ module: string }>();

const panels: Record<string, Component> = {
  mono: defineAsyncComponent(() => import("./mono/MonoPanel.vue")),
  nine_point: defineAsyncComponent(() => import("./nine_point/NinePointPanel.vue")),
  stereo: defineAsyncComponent(() => import("./stereo/StereoPanel.vue")),
  hand_eye: defineAsyncComponent(() => import("./hand_eye/HandEyePanel.vue")),
};

const panel = computed(() => panels[props.module] ?? null);
</script>

<template>
  <component :is="panel" v-if="panel" :key="module" />
  <p v-else>未知模块：{{ module }}</p>
</template>

