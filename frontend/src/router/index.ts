import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      component: () => import('@/views/auth/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/verify/:code',
      component: () => import('@/views/public/CertificateVerifyView.vue'),
      meta: { public: true, title: '合格证查询' },
    },
    {
      path: '/',
      component: () => import('@/layouts/MainLayout.vue'),
      redirect: '/dashboard',
      children: [
        {
          path: 'dashboard',
          component: () => import('@/views/dashboard/DashboardView.vue'),
          meta: { title: '工作台', section: '首页' },
        },
        {
          path: 'lots',
          component: () => import('@/views/lots/HarvestLotsView.vue'),
          meta: { title: '采收批次', section: '采收放行' },
        },
        {
          path: 'lots/:id',
          component: () => import('@/views/lots/BatchDetailView.vue'),
          meta: { title: '批次全流程', section: '采收放行' },
        },
        {
          path: 'lots/:id/certificate',
          component: () => import('@/views/lots/CertificatePrintView.vue'),
          meta: { title: '合格证', section: '采收放行' },
        },
        {
          path: 'harvest-window',
          component: () => import('@/views/lots/HarvestWindowView.vue'),
          meta: { title: '采收预测', section: '采收放行' },
        },
        {
          path: 'medication',
          component: () => import('@/views/business/MedicationView.vue'),
          meta: { title: '用药记录', section: '采收放行' },
        },
        {
          path: 'test-reports',
          component: () => import('@/views/business/TestReportsView.vue'),
          meta: { title: '检测报告', section: '采收放行' },
        },
        {
          path: 'base-management',
          component: () => import('@/views/business/BaseManagementView.vue'),
          meta: { title: '基地与地块', section: '基础资料' },
        },
        {
          path: 'registrations',
          component: () => import('@/views/business/RegistrationsView.vue'),
          meta: { title: '农药登记证', section: '基础资料' },
        },
        {
          path: 'corrective-tasks',
          component: () => import('@/views/quality/CorrectiveTasksView.vue'),
          meta: { title: '问题处置', section: '质量记录' },
        },
        {
          path: 'quality-records',
          component: () => import('@/views/quality/QualityRecordsView.vue'),
          meta: { title: '检测与合格证', section: '质量记录' },
        },
        {
          path: 'shipments',
          component: () => import('@/views/shipments/ShipmentLedgerView.vue'),
          meta: { title: '出库去向', section: '质量记录' },
        },
        {
          path: 'audit',
          component: () => import('@/views/quality/AuditLogView.vue'),
          meta: { title: '审计日志', section: '质量记录', admin: true },
        },
        {
          path: 'governance',
          component: () => import('@/views/quality/GovernanceView.vue'),
          meta: { title: '预警与周报', section: '质量记录' },
        },
        {
          path: 'knowledge/documents',
          component: () => import('@/views/knowledge/DocumentListView.vue'),
          meta: { title: '制度文档', section: '质量知识' },
        },
        {
          path: 'knowledge/evaluations',
          component: () => import('@/views/knowledge/EvaluationView.vue'),
          meta: { title: '问答评估', section: '质量知识' },
        },
        {
          path: 'chat',
          component: () => import('@/views/knowledge/KnowledgeAskView.vue'),
          meta: { title: '智能问答', section: '质量知识' },
        },
        {
          path: 'agents/business',
          component: () => import('@/views/agent/BusinessAgentsView.vue'),
          meta: {
            title: '业务智能体',
            section: '智能体',
            roles: ['admin', 'operator', 'qc'],
          },
        },
        {
          path: 'agents/platform',
          component: () => import('@/views/agent/AgentPlatformView.vue'),
          meta: { title: '智能体平台', section: '智能体', admin: true },
        },
        {
          path: 'agents/models',
          redirect: { path: '/agents/platform', query: { tab: 'models' } },
        },
        {
          path: 'agents/orchestration',
          redirect: { path: '/agents/platform', query: { tab: 'orchestration' } },
        },
        {
          path: 'agents/runs',
          component: () => import('@/views/agent/AgentRunsView.vue'),
          meta: {
            title: '运行记录',
            section: '智能体',
            roles: ['admin', 'operator', 'qc'],
          },
        },
        {
          path: 'users',
          component: () => import('@/views/system/UsersView.vue'),
          meta: { title: '用户管理', section: '系统管理', admin: true },
        },
        {
          path: 'system/logs',
          component: () => import('@/views/system/SystemLogView.vue'),
          meta: { title: '系统日志', section: '系统管理', admin: true },
        },
        {
          path: 'system/operations',
          component: () => import('@/views/system/OperationLogView.vue'),
          meta: { title: '行为日志', section: '系统管理', admin: true },
        },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
  ],
})

router.beforeEach((to) => {
  const token = localStorage.getItem('harvest_token')
  if (!to.meta.public && !token) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.path === '/login' && token) {
    return '/dashboard'
  }
  const rawUser = localStorage.getItem('harvest_user')
  const user = rawUser ? JSON.parse(rawUser) : null
  if (to.meta.admin && user?.role !== 'admin') {
    return '/dashboard'
  }
  const roles = to.meta.roles as string[] | undefined
  if (roles && !roles.includes(user?.role || '')) {
    return '/dashboard'
  }
})

export default router
