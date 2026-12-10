<script setup lang="ts">
import { computed, ref, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Box,
  ChatDotRound,
  Collection,
  DataAnalysis,
  Document,
  Fold,
  Grid,
  List,
  MagicStick,
  Monitor,
  Operation,
  Setting,
  Sunny,
  SwitchButton,
  Tickets,
  TrendCharts,
  User,
  Van,
} from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const collapsed = ref(false)

type NavItem = {
  path: string
  label: string
  icon: Component
  section: string
  adminOnly?: boolean
  roles?: string[]
}

// 业务智能体的运行接口只开放给 admin/operator/qc，
// 菜单跟着后端权限走，避免 data_steward 点进去每个按钮都 403
const AGENT_ROLES = ['admin', 'operator', 'qc']

const baseNavItems: NavItem[] = [
  { path: '/dashboard', label: '工作台', icon: Grid, section: '采收放行' },
  { path: '/lots', label: '采收批次', icon: Box, section: '采收放行' },
  { path: '/harvest-window', label: '采收预测', icon: Sunny, section: '采收放行' },
  { path: '/medication', label: '用药记录', icon: Collection, section: '采收放行' },
  { path: '/test-reports', label: '检测报告', icon: DataAnalysis, section: '采收放行' },
  { path: '/base-management', label: '基地与地块', icon: Grid, section: '基础资料' },
  { path: '/registrations', label: '农药登记证', icon: Document, section: '基础资料' },
  { path: '/corrective-tasks', label: '问题处置', icon: List, section: '质量记录' },
  { path: '/quality-records', label: '检测与合格证', icon: DataAnalysis, section: '质量记录' },
  { path: '/shipments', label: '出库去向', icon: Van, section: '质量记录' },
  { path: '/governance', label: '预警与周报', icon: TrendCharts, section: '质量记录' },
  { path: '/audit', label: '审计日志', icon: TrendCharts, section: '质量记录', adminOnly: true },
  { path: '/knowledge/documents', label: '制度文档', icon: Document, section: '质量知识' },
  { path: '/chat', label: '智能问答', icon: ChatDotRound, section: '质量知识' },
  { path: '/knowledge/evaluations', label: '问答评估', icon: DataAnalysis, section: '质量知识' },
  { path: '/agents/business', label: '业务智能体', icon: MagicStick, section: '智能体', roles: AGENT_ROLES },
  { path: '/agents/runs', label: '运行记录', icon: List, section: '智能体', roles: AGENT_ROLES },
  { path: '/agents/platform', label: '智能体平台', icon: Operation, section: '智能体', adminOnly: true },
  { path: '/users', label: '用户管理', icon: User, section: '系统管理', adminOnly: true },
  { path: '/system/logs', label: '系统日志', icon: Monitor, section: '系统管理', adminOnly: true },
  { path: '/system/operations', label: '行为日志', icon: Tickets, section: '系统管理', adminOnly: true },
]

const navItems = computed(() =>
  baseNavItems.filter((item) => {
    if (item.adminOnly && auth.user?.role !== 'admin') return false
    if (item.roles && !item.roles.includes(auth.user?.role || '')) return false
    return true
  }),
)

const navSections = computed(() => {
  const sections = new Map<string, typeof baseNavItems>()
  navItems.value.forEach((item) => {
    sections.set(item.section, [...(sections.get(item.section) || []), item])
  })
  return [...sections.entries()]
})

const sectionIcons: Record<string, Component> = {
  采收放行: Box,
  基础资料: Grid,
  质量记录: DataAnalysis,
  质量知识: Document,
  智能体: MagicStick,
  系统管理: Setting,
}

const activeMenu = computed(() => {
  if (route.path.startsWith('/lots/')) return '/lots'
  return route.path
})

function sectionIcon(section: string) {
  return sectionIcons[section] || Grid
}

function onSelect(path: string) {
  void router.push(path)
}

async function logout() {
  await auth.logout()
  router.replace('/login')
}
</script>

<template>
  <div class="app-layout" :class="{ 'is-collapsed': collapsed }">
    <aside class="sidebar">
      <router-link class="brand" to="/dashboard">
        <span class="brand__mark">
          <Collection />
        </span>
        <span v-if="!collapsed" class="brand__copy">
          <b>基地采收放行系统</b>
          <small>质量安全管理</small>
        </span>
      </router-link>

      <nav class="nav">
        <el-scrollbar>
          <el-menu
            class="module-menu"
            :default-active="activeMenu"
            :collapse="collapsed"
            :collapse-transition="false"
            unique-opened
            @select="onSelect"
          >
            <el-sub-menu
              v-for="[section, items] in navSections"
              :key="section"
              :index="section"
            >
              <template #title>
                <el-icon><component :is="sectionIcon(section)" /></el-icon>
                <span>{{ section }}</span>
              </template>
              <el-menu-item v-for="item in items" :key="item.path" :index="item.path">
                <el-icon><component :is="item.icon" /></el-icon>
                <span>{{ item.label }}</span>
              </el-menu-item>
            </el-sub-menu>
          </el-menu>
        </el-scrollbar>
      </nav>

      <div class="sidebar__bottom">
        <router-link
          v-if="!collapsed && auth.user?.role === 'admin'"
          class="system-note"
          to="/agents/platform"
        >
          <span class="system-note__icon"><Setting /></span>
          <span>
            <b>系统配置</b>
            <small>模型与运行边界</small>
          </span>
        </router-link>
        <button class="collapse-button" type="button" @click="collapsed = !collapsed">
          <Fold />
          <span v-if="!collapsed">收起导航</span>
        </button>
      </div>
    </aside>

    <section class="workspace">
      <header class="topbar">
        <div class="topbar__context">
          <span>{{ route.meta.section }}</span>
          <i>/</i>
          <b>{{ route.meta.title }}</b>
        </div>
        <div class="topbar__right">
          <router-link to="/dashboard" class="status-pill">
            <i />
            系统运行中
          </router-link>
          <el-dropdown trigger="click">
            <button class="user-chip" type="button">
              <span class="user-chip__avatar">{{ auth.user?.display_name?.slice(0, 1) || '管' }}</span>
              <span class="user-chip__copy">
                <b>{{ auth.user?.display_name || auth.user?.username }}</b>
                <small>{{ auth.roleLabel }}</small>
              </span>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item disabled>
                  <User style="width: 14px; margin-right: 7px" />
                  {{ auth.user?.username }}
                </el-dropdown-item>
                <el-dropdown-item divided @click="logout">
                  <SwitchButton style="width: 14px; margin-right: 7px" />
                  退出登录
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main class="main-content">
        <router-view v-slot="{ Component }">
          <transition name="page" mode="out-in">
            <component :is="Component" />
          </transition>
        </router-view>
      </main>
    </section>
  </div>
</template>

<style scoped>
.app-layout {
  display: grid;
  min-height: 100vh;
  grid-template-columns: 238px minmax(0, 1fr);
  background: var(--canvas);
  transition: grid-template-columns 0.2s ease;
}

.app-layout.is-collapsed {
  grid-template-columns: 76px minmax(0, 1fr);
}

.sidebar {
  position: sticky;
  top: 0;
  z-index: 10;
  display: flex;
  height: 100vh;
  flex-direction: column;
  padding: 20px 14px 14px;
  overflow: hidden;
  border-right: 1px solid var(--line);
  background: rgba(252, 253, 252, 0.96);
}

.brand {
  display: flex;
  min-height: 52px;
  align-items: center;
  gap: 11px;
  padding: 4px 8px 18px;
}

.brand__mark {
  display: grid;
  width: 36px;
  height: 36px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 11px;
  color: #fff;
  background: var(--brand-deep);
}

.brand__mark :deep(svg) {
  width: 19px;
}

.brand__copy {
  display: flex;
  min-width: 0;
  flex-direction: column;
}

.brand__copy b {
  color: #18352a;
  font-size: 17px;
  letter-spacing: 0.02em;
}

.brand__copy small {
  margin-top: 2px;
  color: #8a958f;
  font-size: 10px;
  letter-spacing: 0.08em;
}

.nav {
  min-height: 0;
  flex: 1;
  overflow: hidden;
}

.nav :deep(.el-scrollbar) {
  height: 100%;
}

.module-menu {
  --el-menu-bg-color: transparent;
  --el-menu-hover-bg-color: #f1f5f2;
  --el-menu-text-color: #56645d;
  --el-menu-active-color: var(--brand);
  border-right: 0;
  background: transparent;
}

.module-menu:not(.el-menu--collapse) {
  width: 100%;
}

.module-menu :deep(.el-sub-menu__title) {
  height: 38px;
  margin: 3px 0;
  padding: 0 12px !important;
  border-radius: 9px;
  color: #8a958f;
  font-size: 10px;
  font-weight: 750;
  letter-spacing: 0.08em;
}

.module-menu :deep(.el-sub-menu__title:hover) {
  color: var(--brand-deep);
  background: #f4f7f5;
}

.module-menu :deep(.el-sub-menu .el-menu-item) {
  height: 40px;
  margin: 3px 0;
  padding-left: 38px !important;
  border-radius: 9px;
  color: #56645d;
  font-size: 13px;
  font-weight: 580;
}

.module-menu :deep(.el-menu-item:hover) {
  color: var(--brand-deep);
  background: #f1f5f2;
}

.module-menu :deep(.el-menu-item.is-active) {
  color: var(--brand);
  background: var(--brand-soft);
  font-weight: 680;
}

.module-menu :deep(.el-menu-item .el-icon),
.module-menu :deep(.el-sub-menu__title .el-icon) {
  width: 17px;
  height: 17px;
}

.module-menu.el-menu--collapse :deep(.el-sub-menu__title),
.module-menu.el-menu--collapse :deep(.el-menu-item) {
  justify-content: center;
  padding: 0 !important;
}

.module-menu.el-menu--collapse :deep(.el-sub-menu__icon-arrow) {
  display: none;
}

.nav__section {
  margin-bottom: 15px;
}

.nav__label {
  padding: 8px 12px 5px;
  color: #9aa39e;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.1em;
}

.nav__item {
  display: flex;
  height: 42px;
  align-items: center;
  gap: 11px;
  margin: 3px 0;
  padding: 0 12px;
  border-radius: 10px;
  color: #56645d;
  font-size: 13px;
  font-weight: 580;
  transition:
    color 0.16s ease,
    background 0.16s ease;
}

.nav__item:hover {
  color: var(--brand-deep);
  background: #f1f5f2;
}

.nav__item.is-active {
  color: var(--brand);
  background: var(--brand-soft);
  font-weight: 680;
}

.nav__item :deep(svg) {
  width: 17px;
  height: 17px;
  flex: 0 0 auto;
}

.is-collapsed .nav__item {
  justify-content: center;
  padding: 0;
}

.sidebar__bottom {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 10px;
  border-top: 1px solid var(--line);
}

.system-note {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px;
  border-radius: 11px;
  background: #f7f9f7;
}

.system-note__icon {
  display: grid;
  width: 30px;
  height: 30px;
  place-items: center;
  border-radius: 8px;
  color: var(--brand);
  background: #e9f1ed;
}

.system-note__icon :deep(svg) {
  width: 15px;
}

.system-note span:last-child {
  display: flex;
  flex-direction: column;
}

.system-note b {
  color: #34443c;
  font-size: 12px;
}

.system-note small {
  color: #8a958f;
  font-size: 10px;
}

.collapse-button {
  display: flex;
  height: 36px;
  align-items: center;
  gap: 10px;
  padding: 0 12px;
  border: 0;
  border-radius: 9px;
  color: #87918b;
  background: transparent;
  cursor: pointer;
}

.collapse-button:hover {
  color: var(--ink);
  background: #f3f6f4;
}

.collapse-button :deep(svg) {
  width: 16px;
}

.workspace {
  min-width: 0;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 8;
  display: flex;
  height: 68px;
  align-items: center;
  justify-content: space-between;
  padding: 0 28px;
  border-bottom: 1px solid rgba(226, 233, 228, 0.9);
  background: rgba(244, 246, 243, 0.88);
  backdrop-filter: blur(14px);
}

.topbar__context {
  display: flex;
  align-items: center;
  gap: 9px;
  color: #8a958f;
  font-size: 12px;
}

.topbar__context i {
  color: #b8c0bb;
  font-style: normal;
}

.topbar__context b {
  color: #4f5d55;
  font-weight: 650;
}

.topbar__right {
  display: flex;
  align-items: center;
  gap: 18px;
}

.status-pill {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 10px;
  color: #4e755f;
  font-size: 11px;
  font-weight: 650;
}

.status-pill i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #55a06f;
  box-shadow: 0 0 0 4px #e8f4ec;
}

.user-chip {
  display: flex;
  align-items: center;
  gap: 9px;
  border: 0;
  background: transparent;
  cursor: pointer;
}

.user-chip__avatar {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border-radius: 50%;
  color: #fff;
  background: var(--brand-deep);
  font-size: 13px;
  font-weight: 700;
}

.user-chip__copy {
  display: flex;
  align-items: flex-start;
  flex-direction: column;
}

.user-chip__copy b {
  color: #34443c;
  font-size: 12px;
}

.user-chip__copy small {
  color: #929b96;
  font-size: 10px;
}

.main-content {
  width: min(1320px, 100%);
  margin: 0 auto;
  padding: 30px 32px 44px;
}

@media (max-width: 1060px) {
  .app-layout,
  .app-layout.is-collapsed {
    grid-template-columns: 76px minmax(0, 1fr);
  }

  .brand__copy,
  .nav__label,
  .nav__item span,
  .system-note,
  .collapse-button span {
    display: none;
  }

  .nav__item,
  .collapse-button {
    justify-content: center;
    padding: 0;
  }
}

@media (max-width: 720px) {
  .app-layout,
  .app-layout.is-collapsed {
    grid-template-columns: 62px minmax(0, 1fr);
  }

  .sidebar {
    padding-inline: 8px;
  }

  .topbar {
    height: 60px;
    padding: 0 16px;
  }

  .topbar__context,
  .status-pill,
  .user-chip__copy {
    display: none;
  }

  .main-content {
    padding: 22px 16px 34px;
  }
}
</style>
