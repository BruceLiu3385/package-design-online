<script setup>
defineProps({user:Object})
</script>
<template><a v-if="user?.role==='admin'" class="packaging-image-entry admin-entry" href="/admin/" target="_blank" rel="noopener"><span>使用者与历史管理</span>↗</a></template>
