import { getAccessToken } from '@/services/access-token'

class WebSocketService {
  constructor() {
    this.ws = null
    this.reconnectAttempts = 0
    this.maxReconnectAttempts = 5
    this.reconnectDelay = 3000
    this.reconnectTimer = null
    this.listeners = new Map()
    this.authenticated = false
  }

  connect(url = '/api/ws/events') {
    const token = getAccessToken()
    if (!token) return
    if (this.ws?.readyState === WebSocket.OPEN || this.ws?.readyState === WebSocket.CONNECTING) return

    clearTimeout(this.reconnectTimer)
    const endpoint = new URL(url, window.location.href)
    if (endpoint.origin !== window.location.origin) return
    if (endpoint.protocol === 'https:') endpoint.protocol = 'wss:'
    if (endpoint.protocol === 'http:') endpoint.protocol = 'ws:'
    const socket = new WebSocket(endpoint.href)
    this.ws = socket

    socket.onopen = () => {
      if (this.ws !== socket) return
      socket.send(JSON.stringify({ type: 'authenticate', token }))
    }

    socket.onmessage = (event) => {
      if (this.ws !== socket) return
      try {
        const data = JSON.parse(event.data)
        if (data.type === 'authenticated') {
          this.authenticated = true
          this.reconnectAttempts = 0
          this.emit('connected')
        } else if (this.authenticated) {
          this.emit(data.type, data.payload)
        }
      } catch (e) {
        console.error('WebSocket message parse error:', e)
      }
    }

    socket.onclose = (event) => {
      if (this.ws !== socket) return
      this.authenticated = false
      this.emit('disconnected')
      if (event.code === 1008) {
        this.emit('access-denied')
      } else {
        this.attemptReconnect(url)
      }
    }

    this.ws.onerror = (error) => {
      console.error('WebSocket error:', error)
      this.emit('error', error)
    }
  }

  attemptReconnect(url) {
    if (this.reconnectAttempts < this.maxReconnectAttempts) {
      this.reconnectAttempts++
      console.log(`Reconnecting... (${this.reconnectAttempts}/${this.maxReconnectAttempts})`)
      this.reconnectTimer = setTimeout(() => this.connect(url), this.reconnectDelay)
    }
  }

  disconnect() {
    clearTimeout(this.reconnectTimer)
    this.authenticated = false
    this.reconnectAttempts = 0
    if (this.ws) {
      this.ws.onclose = null
      this.ws.close()
      this.ws = null
    }
  }

  send(type, payload = {}) {
    if (this.connected) {
      this.ws.send(JSON.stringify({ type, payload }))
    }
  }

  on(event, callback) {
    if (!this.listeners.has(event)) this.listeners.set(event, new Set())
    this.listeners.get(event).add(callback)
  }

  off(event, callback) {
    if (this.listeners.has(event)) this.listeners.get(event).delete(callback)
  }

  emit(event, data) {
    if (this.listeners.has(event)) {
      this.listeners.get(event).forEach(callback => callback(data))
    }
  }

  get connected() {
    return this.authenticated && this.ws?.readyState === WebSocket.OPEN
  }
}

export const wsService = new WebSocketService()
export default wsService
