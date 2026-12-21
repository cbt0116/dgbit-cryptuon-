import { defineStore } from 'pinia'
import { ref } from 'vue'
import { setAccessToken } from '@/services/access-token'
import wsService from '@/services/websocket'

export const useConnectionStore = defineStore('connection', () => {
  const connected = ref(false)
  const lastHeartbeat = ref(null)
  const accessDenied = ref(false)

  function onConnected() {
    connected.value = true
    accessDenied.value = false
    lastHeartbeat.value = new Date()
  }

  function onDisconnected() {
    connected.value = false
  }

  function onAccessDenied() {
    accessDenied.value = true
  }

  function updateAccess(token) {
    wsService.disconnect()
    connected.value = false
    accessDenied.value = false
    setAccessToken(token)
    wsService.connect()
  }

  function connect() {
    wsService.on('connected', onConnected)
    wsService.on('disconnected', onDisconnected)
    wsService.on('access-denied', onAccessDenied)
    wsService.connect()
  }

  function disconnect() {
    wsService.off('connected', onConnected)
    wsService.off('disconnected', onDisconnected)
    wsService.off('access-denied', onAccessDenied)
    wsService.disconnect()
    connected.value = false
  }

  return { connected, lastHeartbeat, accessDenied, connect, disconnect, updateAccess }
})
