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
    loading.value = true
    try {
      const response = await marketApi.getKlines(symbol, interval, limit)
      klines.value = response.data
    } catch (e) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  function setSelectedSymbol(symbol) {
    selectedSymbol.value = symbol
  }

  return {
    symbols, marketPrices, marketPricesLoading, selectedSymbol, klines, loading, error,
    fetchSymbols, fetchMarketPrices, fetchKlines, setSelectedSymbol
  }
})
