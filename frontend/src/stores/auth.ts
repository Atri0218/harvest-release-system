import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { authApi } from '@/api'
import type { User } from '@/types'

const storedUser = localStorage.getItem('harvest_user')

export const useAuthStore = defineStore('auth', () => {
  const token = ref(localStorage.getItem('harvest_token') || '')
  const user = ref<User | null>(storedUser ? JSON.parse(storedUser) : null)
  const isAuthenticated = computed(() => Boolean(token.value))
  const roleLabel = computed(() => {
    const labels: Record<string, string> = {
      admin: '系统管理员',
      qc: '质量放行',
      operator: '生产统计员',
      data_steward: '数据与检测',
    }
    return user.value ? labels[user.value.role] || user.value.role : ''
  })

  async function login(username: string, password: string) {
    const { data } = await authApi.login({ username, password })
    token.value = data.access_token
    user.value = data.user
    localStorage.setItem('harvest_token', data.access_token)
    localStorage.setItem('harvest_user', JSON.stringify(data.user))
  }

  async function refreshMe() {
    const { data } = await authApi.me()
    user.value = data
    localStorage.setItem('harvest_user', JSON.stringify(data))
  }

  async function logout() {
    try {
      // 服务端只留痕（JWT 无状态），失败也要继续清理本地状态
      await authApi.logout()
    } catch {
      // 令牌已过期时 401 属正常，忽略
    }
    token.value = ''
    user.value = null
    localStorage.removeItem('harvest_token')
    localStorage.removeItem('harvest_user')
  }

  return { token, user, isAuthenticated, roleLabel, login, refreshMe, logout }
})
