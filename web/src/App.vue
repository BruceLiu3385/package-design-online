<script setup>
import StudioApp from './StudioApp.vue'
import ImageStudio from './ImageStudio.vue'
import AdminStudio from './AdminStudio.vue'
const imagePage=/^\/images\/?$/.test(window.location.pathname)
const adminPage=/^\/admin\/?$/.test(window.location.pathname)
</script>
<template><AdminStudio v-if="adminPage"/><ImageStudio v-else-if="imagePage"/><StudioApp v-else/></template>
