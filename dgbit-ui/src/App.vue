<template>
  <div class="min-h-screen flex">
    <!-- Sidebar -->
    <aside class="w-64 bg-gray-800 border-r border-gray-700 flex flex-col">
      <!-- Logo -->
      <div class="p-4 border-b border-gray-700">
        <h1 class="text-xl font-bold text-dgbit-400">DGBIT</h1>
        <p class="text-xs text-gray-400">Trading Platform</p>
      </div>

      <!-- Navigation -->
      <nav class="flex-1 p-4 space-y-1">
        <router-link
          v-for="item in navItems"
          :key="item.path"
          :to="item.path"
          class="nav-link"
          :class="{ 'nav-link-active': $route.path === item.path }"
        >
          <component :is="item.icon" class="w-5 h-5 mr-3" />
          {{ item.name }}
        </router-link>
      </nav>

      <!-- Service Status -->
      <div class="p-4 border-t border-gray-700">
        <div class="text-xs text-gray-400 mb-2">Service Status</div>
        <div class="flex items-center gap-2">
          <span
            class="w-2 h-2 rounded-full"
            :class="connectionStore.connected ? 'bg-green-400' : 'bg-red-400'"
          ></span>
          <span class="text-sm">{{ connectionStore.connected ? 'Connected' : 'Disconnected' }}</span>
        </div>
        <form class="mt-3 space-y-2" @submit.prevent="connectWithToken">
          <label for="api-token" class="block text-xs text-gray-400">API access token</label>
          <input
            id="api-token"
            v-model="token"
            type="password"
            autocomplete="off"
            class="w-full rounded border border-gray-600 bg-gray-900 px-2 py-1 text-sm"
            required
          />
          <button type="submit" class="rounded bg-dgbit-600 px-2 py-1 text-sm">Connect</button>
          <button
            v-if="hasToken"
            type="button"
            class="ml-2 px-2 py-1 text-sm text-gray-300"
            @click="clearToken"
          >Clear token</button>
          <p v-if="connectionStore.accessDenied" role="alert" class="text-xs text-red-400">
            Access denied. Check the API token.
          </p>
        </form>
      </div>
    </aside>

    <!-- Main Content -->
    <main class="flex-1 overflow-auto">
      <router-view />
    </main>
  </div>
</template>

<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import {
  ChartBarIcon,
  CurrencyDollarIcon,
  SignalIcon,
  CpuChipIcon,
  HomeIcon,
} from '@heroicons/vue/24/outline'
import { useConnectionStore } from '@/stores/connection'

const connectionStore = useConnectionStore()
const token = ref('')
const hasToken = ref(false)

function connectWithToken() {
  const value = token.value.trim()
  token.value = ''
  if (!value) return
  hasToken.value = true
  connectionStore.updateAccess(value)
}

function clearToken() {
  token.value = ''
  hasToken.value = false
  connectionStore.updateAccess('')
}

const navItems = [
  { name: 'Dashboard', path: '/', icon: HomeIcon },
  { name: 'Charts & Trading', path: '/trading', icon: ChartBarIcon },
  { name: 'Portfolio', path: '/portfolio', icon: CurrencyDollarIcon },
  { name: 'Strategies', path: '/strategies', icon: SignalIcon },
  { name: 'System', path: '/system', icon: CpuChipIcon },
]

onMounted(() => {
  connectionStore.connect()
})

onUnmounted(() => {
  connectionStore.disconnect()
})
</script>

<style scoped>
@reference "./assets/main.css";

.nav-link {
  @apply flex items-center px-4 py-3 text-gray-300 hover:bg-gray-700 rounded-lg transition-colors duration-200;
}

.nav-link-active {
  @apply bg-dgbit-600/20 text-dgbit-400 border-l-2 border-dgbit-400;
}
</style>
