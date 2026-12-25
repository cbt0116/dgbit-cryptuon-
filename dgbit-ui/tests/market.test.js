import assert from 'node:assert/strict'
import { test } from 'node:test'
import { setImmediate } from 'node:timers/promises'
import { createPinia } from 'pinia'
import api from '../src/services/api.js'
import { useMarketStore } from '../src/stores/market.js'

const firstCandle = { timestamp: '2026-12-21T00:00:00Z', close: 100 }
const lastCandle = { timestamp: '2026-12-21T01:00:00Z', close: 105 }

function mockRequests(t) {
  const requests = []
  const previous = api.defaults.adapter
  t.after(() => { api.defaults.adapter = previous })
  api.defaults.adapter = config => new Promise(resolve => {
    requests.push({ params: config.params, reply: data => resolve({ data }) })
  })
  return requests
}

test('loads the candle response in chronological order', async t => {
  const requests = mockRequests(t)
  const market = useMarketStore(createPinia())
  const fetch = market.fetchKlines('BTCUSDT', '1h')

  assert.equal(market.klineLoading, true)
  await setImmediate()
  assert.deepEqual(requests[0].params, { symbol: 'BTCUSDT', interval: '1h', limit: 100 })
  requests[0].reply({ success: true, data: { records: [lastCandle, firstCandle] } })
  await fetch

  assert.deepEqual(market.klines, [firstCandle, lastCandle])
  assert.equal(market.klineLoading, false)
  assert.equal(market.klineError, null)
})

test('keeps the newest selection when an earlier request finishes later', async t => {
  const requests = mockRequests(t)
  const market = useMarketStore(createPinia())
  const older = market.fetchKlines('BTCUSDT', '1h')
  const newer = market.fetchKlines('ETHUSDT', '1d')

  await setImmediate()
  requests[1].reply({ success: true, data: { records: [lastCandle] } })
  await newer
  requests[0].reply({ success: true, data: { records: [firstCandle] } })
  await older

  assert.deepEqual(market.klines, [lastCandle])
  assert.equal(market.klineLoading, false)
})

test('distinguishes a service failure from a successful empty result', async t => {
  const requests = mockRequests(t)
  const market = useMarketStore(createPinia())
  const failed = market.fetchKlines('BTCUSDT')
  await setImmediate()
  requests[0].reply({ success: false, error: 'Data service unavailable' })
  await failed
  assert.equal(market.klineError, 'Data service unavailable')

  const empty = market.fetchKlines('BTCUSDT')
  assert.equal(market.klineError, null)
  await setImmediate()
  requests[1].reply({ success: true, data: { records: [] } })
  await empty

  assert.deepEqual(market.klines, [])
  assert.equal(market.klineError, null)
  assert.equal(market.klineLoading, false)
})
