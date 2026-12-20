<script setup>
defineProps({ name: String, size: { type: Number, default: 18 } })
const paths = {
  methods: 'M14 4 20 10M4 20l5-1L22 6l-4-4L5 15zM13 21h8',
  reviews: 'M5 3h14a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H9l-6 4V5a2 2 0 0 1 2-2ZM7 8h10M7 13h6',
  filter: 'M3 6h5m4 0h9M3 18h11m4 0h3M3 12h12m4 0h2M8 4h4v4H8zM15 10h4v4h-4zM14 16h4v4h-4z',
  check: 'm4 12 5 5L20 6',
  home: 'M3 10 12 3l9 7v10a1 1 0 0 1-1 1h-5v-8H9v8H4a1 1 0 0 1-1-1z',
  book: 'M12 6Q8 3 2 5v15q6-2 10 1 4-3 10-1V5q-6-2-10 1v15',
  trophy: 'M6 3h12v5c0 5-3 8-6 8s-6-3-6-8zM6 5H2v2q0 5 5 5m11-7h4v2q0 5-5 5m-5 4v5m-5 0h10',
  shield: 'M12 2 3.5 5.5v6q0 6.5 8.5 10.5 8.5-4 8.5-10.5v-6zM8.5 12l2.3 2.4 4.8-5',
  lock: 'M6 10h12q2 0 2 2v7q0 2-2 2H6q-2 0-2-2v-7q0-2 2-2zM7 10V7a5 5 0 0 1 10 0v3m-5 5v2',
  search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0zM16 16l5 5',
  moon: 'M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M4 20l1.5-1.5m13-13L20 4',
  right: 'm9 6 6 6-6 6',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  tag: 'M3 3h9l9 9-9 9-9-9zM9 8a1 1 0 1 1-2 0 1 1 0 1 1 2 0',
  close: 'M6 6l12 12M6 18 18 6',
  file: 'M5 2h9l5 5v15H5zM14 2v6h5M9 12h6m-6 4h6',
  download: 'M12 3v12m-5-5 5 5 5-5M3 16v5h18v-5',
  code: 'm7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16'
}
</script>
<template>
  <svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor"
       stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="paths[name]" />
  </svg>
</template>
