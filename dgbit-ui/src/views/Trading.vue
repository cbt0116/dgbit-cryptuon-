<template>
  <div class="p-6">
    <div class="flex justify-between items-center mb-6">
      <div>
        <h1 class="text-2xl font-bold">Charts & Trading</h1>
        <p class="text-gray-400">Historical candles and order entry</p>
      </div>
      <div class="flex gap-2">
        <select v-model="selectedSymbol" class="input" aria-label="Trading symbol">
          <option v-for="sym in popularSymbols" :key="sym" :value="sym">{{ sym }}</option>
        </select>
        <select v-model="interval" class="input" aria-label="Candle interval">
          <option value="1m">1m</option>
          <option value="5m">5m</option>
          <option value="15m">15m</option>
          <option value="1h">1h</option>
          <option value="4h">4h</option>
          <option value="1d">1d</option>
        </select>
      </div>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-4 gap-6">
      <div class="lg:col-span-3 card">
        <div class="card-header flex justify-between items-center">
          <span>{{ selectedSymbol }} close (USDT)</span>
          <span v-if="currentPrice !== null" class="text-2xl font-bold text-dgbit-400">${{ formatNumber(currentPrice) }}</span>
        </div>
        <div class="relative h-96 rounded-lg bg-gray-900 p-4">
          <div v-if="marketStore.klineLoading" class="grid h-full place-items-center text-gray-400" role="status">
            Loading candles…
          </div>
          <div v-else-if="marketStore.klineError" class="grid h-full place-items-center text-red-400" role="alert">
            Could not load candles. {{ marketStore.klineError }}
          </div>
          <div v-else-if="!marketStore.klines.length" class="grid h-full place-items-center text-gray-400" role="status">
            No candles available for {{ selectedSymbol }} at {{ interval }}.
          </div>
          <Line
            v-else
            :data="chartData"
            :options="chartOptions"
            :aria-label="`${selectedSymbol} ${interval} close-price chart in USDT, times in UTC`"
          />
        </div>
      </div>

      <div class="card">
        <div class="card-header">Place Order</div>
        <div class="flex gap-2 mb-4">
          <button class="flex-1 py-2 rounded-lg font-medium" :class="orderForm.side === 'buy' ? 'bg-green-600 text-white' : 'bg-gray-700'" @click="orderForm.side = 'buy'">Buy</button>
          <button class="flex-1 py-2 rounded-lg font-medium" :class="orderForm.side === 'sell' ? 'bg-red-600 text-white' : 'bg-gray-700'" @click="orderForm.side = 'sell'">Sell</button>
        </div>
        <div class="flex gap-2 mb-4">
          <button v-for="type in ['market', 'limit', 'stop']" :key="type" class="flex-1 py-1.5 text-sm rounded-lg capitalize" :class="orderForm.type === type ? 'bg-dgbit-600 text-white' : 'bg-gray-700'" @click="orderForm.type = type">{{ type }}</button>
        </div>
        <div class="mb-4">
          <label class="text-sm text-gray-400">Price (USDT)</label>
          <input v-model.number="orderForm.price" type="number" step="0.01" class="input w-full mt-1" :disabled="orderForm.type === 'market'" />
        </div>
        <div class="mb-4">
          <label class="text-sm text-gray-400">Quantity</label>
          <input v-model.number="orderForm.quantity" type="number" step="0.001" class="input w-full mt-1" />
        </div>
        <div class="mb-4 p-3 bg-gray-700/50 rounded-lg">
          <div class="text-sm text-gray-400">Total</div>
          <div class="text-lg font-bold">${{ formatNumber(orderTotal) }}</div>
        </div>
        <button class="w-full py-3 rounded-lg font-bold" :class="orderForm.side === 'buy' ? 'bg-green-600 hover:bg-green-700' : 'bg-red-600 hover:bg-red-700'" @click="submitOrder" :disabled="loading">
          {{ loading ? 'Processing...' : (orderForm.side.toUpperCase() + ' ' + selectedSymbol) }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { Chart, CategoryScale, LinearScale, LineElement, PointElement, Tooltip } from 'chart.js'
import { Line } from 'vue-chartjs'
import { useMarketStore } from '@/stores/market'
import { useTradingStore } from '@/stores/trading'

const marketStore = useMarketStore()
const tradingStore = useTradingStore()
const selectedSymbol = ref('BTCUSDT')
const interval = ref('1h')
const currentPrice = computed(() => marketStore.klines.at(-1)?.close ?? null)
const loading = ref(false)
const popularSymbols = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'XRPUSDT', 'ADAUSDT', 'DOGEUSDT']

Chart.register(CategoryScale, LinearScale, LineElement, PointElement, Tooltip)

const candleTime = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
  timeZone: 'UTC'
})
const chartData = computed(() => ({
  labels: marketStore.klines.map(candle => candleTime.format(new Date(candle.timestamp))),
  datasets: [{
    label: 'Close (USDT)',
    data: marketStore.klines.map(candle => candle.close),
    borderColor: '#38bdf8',
    backgroundColor: '#38bdf8',
    pointRadius: marketStore.klines.length === 1 ? 3 : 0
  }]
}))
const chartOptions = {
  maintainAspectRatio: false,
  animation: false,
  interaction: { mode: 'index', intersect: false },
  scales: {
    x: {
      title: { display: true, text: 'Candle open (UTC)', color: '#9ca3af' },
      ticks: { color: '#9ca3af', maxTicksLimit: 6 },
      grid: { display: false }
    },
    y: {
      ticks: { color: '#9ca3af' },
      grid: { color: '#374151' }
    }
  }
}

const orderForm = ref({ side: 'buy', type: 'market', price: 0, quantity: 0.001, exchange: 'bybit' })
const orderTotal = computed(() => (orderForm.value.type === 'market' ? currentPrice.value : orderForm.value.price) * orderForm.value.quantity)

function formatNumber(num, d=2) {
  if (!num) return '0.00'
  return new Intl.NumberFormat('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }).format(num)
}

async function submitOrder() {
  loading.value = true
  try {
    await tradingStore.createOrder({ symbol: selectedSymbol.value, ...orderForm.value })
    orderForm.value.quantity = 0.001
  } finally { loading.value = false }
}

watch([selectedSymbol, interval], ([symbol, timeframe]) => {
  marketStore.fetchKlines(symbol, timeframe)
}, { immediate: true })
</script>
