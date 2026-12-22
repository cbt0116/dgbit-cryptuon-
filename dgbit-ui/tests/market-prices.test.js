import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createPinia } from 'pinia'
import { marketApi } from '../src/services/api.js'
import { useMarketStore } from '../src/stores/market.js'

const candle = { timestamp: '2026-12-22T15:00:00Z', close: 101.25 }

test('loads one hourly candle per dashboard pair without sharing Trading state', async t => {
  const fetchCandle = t.mock.method(marketApi, 'getKlines', async symbol => ({
    data: {
      success: true,
      data: { records: [{ ...candle, close: symbol === 'BTCUSDT' ? candle.close : 50 }] }
    }
  }))
  const market = useMarketStore(createPinia())
  market.klines = [candle]
  const requested = market.fetchMarketPrices()
  assert.equal(market.marketPricesLoading, true)
  await requested

  assert.deepEqual(fetchCandle.mock.calls.map(call => call.arguments), [
    ['BTCUSDT', '1h', 1],
    ['ETHUSDT', '1h', 1]
  ])
  assert.deepEqual(market.marketPrices, { BTCUSDT: candle, ETHUSDT: { ...candle, close: 50 } })
  assert.deepEqual(market.klines, [candle])
  assert.equal(market.marketPricesLoading, false)
})

test('preserves a valid price when the other pair fails', async t => {
  t.mock.method(marketApi, 'getKlines', async symbol => {
    if (symbol === 'ETHUSDT') throw new Error('Request failed')
    return { data: { success: true, data: { records: [candle] } } }
  })
  const market = useMarketStore(createPinia())
  await market.fetchMarketPrices()
  assert.deepEqual(market.marketPrices, { BTCUSDT: candle, ETHUSDT: null })
  assert.equal(market.marketPricesLoading, false)
})

test('treats empty candles and service errors as unavailable prices', async t => {
  t.mock.method(marketApi, 'getKlines', async symbol => ({
    data: symbol === 'BTCUSDT'
      ? { success: true, data: { records: [] } }
      : { success: false, error: 'Data service unavailable' }
  }))
  const market = useMarketStore(createPinia())
  await market.fetchMarketPrices()
  assert.deepEqual(market.marketPrices, { BTCUSDT: null, ETHUSDT: null })
})
