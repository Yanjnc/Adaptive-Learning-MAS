<script setup lang="ts">
withDefaults(defineProps<{ size?: number }>(), { size: 59 })
</script>

<template>
  <svg aria-hidden="true" :width="size" :height="size" viewBox="0 0 70 70">
    <circle cx="35" cy="37" r="32" fill="#c8ebde" />
    <path fill="#009980" d="M35 27Q13 22 16 4Q36 5 35 27" />
    <path fill="#5db74b" d="M35 26Q34 2 58 2Q59 23 35 26" />
    <path
      d="M35 30V19L47 11M35 24 25 13"
      fill="none"
      stroke="#057959"
      stroke-width="3"
      stroke-linecap="round"
    />
    <rect x="4" y="34" width="62" height="17" rx="8" fill="#ffab47" />
    <rect
      x="9"
      y="21"
      width="52"
      height="41"
      rx="19"
      fill="#fff"
      stroke="#0a8b79"
      stroke-width="2"
    />
    <rect x="15" y="28" width="40" height="27" rx="13" fill="#164b50" />
    <path stroke="white" stroke-width="4" stroke-linecap="round" d="M26 37v4m18-4v4" />
    <path
      d="M31 46q4 5 8 0"
      stroke="#9bf7d0"
      fill="none"
      stroke-width="2.4"
      stroke-linecap="round"
    />
  </svg>
</template>
