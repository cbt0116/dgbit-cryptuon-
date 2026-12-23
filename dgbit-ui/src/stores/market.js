import { defineStore } from 'pinia'
import { ref } from 'vue'
import { marketApi } from '../services/api.js'

export const useMarketStore = defineStore('market', () => {
  const symbols = ref([])
  const marketPrices = ref({})
  const marketPricesLoading = ref(false)
  const selectedSymbol = ref('BTCUSDT')
  const klines = ref([])
  const loading = ref(false)
  const error = ref(null)
  const klineLoading = ref(false)
  const klineError = ref(null)
  let latestKlineRequest = 0

  async function fetchSymbols() {
    try {
      const response = await marketApi.getSymbols()
      symbols.value = response.data
    } catch (e) {
      error.value = e.message
    }
  }

  async function fetchMarketPrices() {
    if (marketPricesLoading.value) return
    marketPricesLoading.value = true
    const pairs = ['BTCUSDT', 'ETHUSDT']
    const responses = await Promise.allSettled(
      pairs.map(symbol => marketApi.getKlines(symbol, '1h', 1))
    )
    marketPrices.value = Object.fromEntries(pairs.map((symbol, index) => {
      const reply = responses[index]
      const data = reply.status === 'fulfilled' ? reply.value.data : null
      const candle = data?.success ? data.data?.records?.[0] : null
      return [symbol, Number.isFinite(candle?.close) ? candle : null]
    }))
    marketPricesLoading.value = false
  }

  async function fetchKlines(symbol, interval = '1h', limit = 100) {
    const request = ++latestKlineRequest
    klineLoading.value = true
    klineError.value = null
    klines.value = []
    try {
      const { data: response } = await marketApi.getKlines(symbol, interval, limit)
      if (request !== latestKlineRequest) return
      if (!response.success) {
        throw new Error(response.error || 'Unable to load candles')
      }
      klines.value = [...response.data.records].sort(
        (first, second) => Date.parse(first.timestamp) - Date.parse(second.timestamp)
      )
    } catch (e) {
      if (request === latestKlineRequest) {
        klineError.value = e.message
      }
    } finally {
      if (request === latestKlineRequest) {
        klineLoading.value = false
      }
    }
  }

  function setSelectedSymbol(symbol) {
    selectedSymbol.value = symbol
  }

  return {
    symbols, marketPrices, marketPricesLoading, selectedSymbol, klines, loading, error,
    klineLoading, klineError,
    fetchSymbols, fetchMarketPrices, fetchKlines, setSelectedSymbol
  }
})
