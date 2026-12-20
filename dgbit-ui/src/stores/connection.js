import { defineStore } from 'pinia'
import { ref } from 'vue'
import wsService from '@/services/websocket'

export const useConnectionStore = defineStore('connection', () => {
  const connected = ref(false)
  const lastHeartbeat = ref(null)

  function onConnected() {
    connected.value = true
    lastHeartbeat.value = new Date()
  }

  function onDisconnected() {
    connected.value = false
  }

  function connect() {
    wsService.on('connected', onConnected)
    wsService.on('disconnected', onDisconnected)
    wsService.connect()
  }

  function disconnect() {
    wsService.off('connected', onConnected)
    wsService.off('disconnected', onDisconnected)
    wsService.disconnect()
    connected.value = false
  }

  return { connected, lastHeartbeat, connect, disconnect }
})
