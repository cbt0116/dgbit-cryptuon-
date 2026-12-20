import { defineStore } from 'pinia'
import { ref } from 'vue'
import { strategyApi } from '@/services/api'

export const useStrategyStore = defineStore('strategies', () => {
  const strategies = ref([])
  const activeStrategy = ref(null)
  const backtestResults = ref(null)
  const loading = ref(false)
  const error = ref(null)

  async function fetchStrategies() {
    loading.value = true
    try {
      const response = await strategyApi.listStrategies()
      strategies.value = response.data.strategies
    } catch (e) {
      error.value = e.message
    } finally {
      loading.value = false
    }
  }

  async function runBacktest(config) {
    loading.value = true
    try {
      const { data: { job_id } } = await strategyApi.runBacktest(config)
      const { data: job } = await strategyApi.getBacktestResults(job_id)
      backtestResults.value = job
      return job
    } catch (e) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  return { strategies, activeStrategy, backtestResults, loading, error, fetchStrategies, runBacktest }
})
