<script setup lang="ts">
withDefaults(defineProps<{ size?: number }>(), { size: 39 })
</script>

<template>
  <svg aria-hidden="true" :width="size" :height="size" viewBox="0 0 44 44">
    <path fill="#068676" d="M2 17Q25 15 24 41Q1 42 2 17" />
    <path fill="#23b48d" d="M42 11Q19 11 20 41Q44 39 42 11" />
    <path fill="#ffd05a" d="M15 2Q28 1 23 16Q9 16 15 2" />
    <path
      v-if="size >= 36"
      d="m11 26 11 11 10-14"
      fill="none"
      stroke="white"
      stroke-width="3"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
  </svg>
</template>
