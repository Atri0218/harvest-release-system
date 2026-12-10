<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh } from '@element-plus/icons-vue'
import { registrationApi, userApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import type { Site, UserRecord } from '@/types'
import { formatDate } from '@/utils/format'

const loading = ref(false)
const saving = ref(false)
const users = ref<UserRecord[]>([])
const sites = ref<Site[]>([])
const dialogVisible = ref(false)
const editing = ref<UserRecord | null>(null)
const form = reactive({
  username: '',
  display_name: '',
  password: '',
  role: 'operator',
  base_id: null as number | null,
  status: 1,
})

async function load() {
  loading.value = true
  try {
    const [userResult, siteResult] = await Promise.all([userApi.list(), registrationApi.sites()])
    users.value = userResult.data
    sites.value = siteResult.data
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editing.value = null
  Object.assign(form, {
    username: '',
    display_name: '',
    password: '',
    role: 'operator',
    base_id: sites.value[0]?.id || null,
    status: 1,
  })
  dialogVisible.value = true
}

function openEdit(row: UserRecord) {
  editing.value = row
  Object.assign(form, {
    username: row.username,
    display_name: row.display_name,
    password: '',
    role: row.role,
    base_id: row.base_id,
    status: row.status,
  })
  dialogVisible.value = true
}

async function submit() {
  if (!form.username || !form.display_name || (!editing.value && !form.password)) {
    ElMessage.warning('请填写用户名、姓名和初始密码')
    return
  }
  saving.value = true
  try {
    if (editing.value) {
      const payload: Record<string, unknown> = {
        display_name: form.display_name,
        role: form.role,
        base_id: form.role === 'admin' ? null : form.base_id,
        status: form.status,
      }
      if (form.password) payload.password = form.password
      await userApi.update(editing.value.id, payload)
    } else {
      await userApi.create({
        ...form,
        base_id: form.role === 'admin' ? null : form.base_id,
      })
    }
    ElMessage.success(editing.value ? '用户信息已更新' : '用户已创建')
    dialogVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function disable(row: UserRecord) {
  await ElMessageBox.confirm(`确认停用用户“${row.display_name}”？`, '停用用户', {
    type: 'warning',
    confirmButtonText: '停用',
    cancelButtonText: '取消',
  })
  await userApi.disable(row.id)
  ElMessage.success('用户已停用')
  await load()
}

const roleLabels: Record<string, string> = {
  admin: '系统管理员',
  qc: '质量放行',
  operator: '生产统计员',
  data_steward: '数据与检测',
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="ACCESS CONTROL"
      title="用户管理"
      description="管理员维护角色与基地范围，后端对每次请求重新校验权限。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      <el-button type="primary" :icon="Plus" @click="openCreate">新增用户</el-button>
    </PageHeader>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">系统用户</h2>
          <p class="surface-subtitle">共 {{ users.length }} 个账号</p>
        </div>
      </div>
      <el-table v-loading="loading" :data="users" size="large">
        <el-table-column label="用户" min-width="210">
          <template #default="{ row }">
            <div class="user-cell">
              <span>{{ row.display_name.slice(0, 1) }}</span>
              <div><b>{{ row.display_name }}</b><small>{{ row.username }}</small></div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="角色" width="135">
          <template #default="{ row }">{{ roleLabels[row.role] || row.role }}</template>
        </el-table-column>
        <el-table-column label="基地范围" width="160">
          <template #default="{ row }">{{ row.base_name || '全局' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <StatusBadge :status="row.status ? 'completed' : 'cancelled'" :label="row.status ? '正常' : '已停用'" />
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="150">
          <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="130">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="row.status" link type="danger" @click="disable(row)">停用</el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-dialog v-model="dialogVisible" :title="editing ? '编辑用户' : '新增用户'" width="560px">
      <el-form label-position="top">
        <div class="form-grid">
          <el-form-item label="用户名" required>
            <el-input v-model="form.username" :disabled="Boolean(editing)" />
          </el-form-item>
          <el-form-item label="姓名" required><el-input v-model="form.display_name" /></el-form-item>
          <el-form-item :label="editing ? '新密码（留空不修改）' : '初始密码'">
            <el-input v-model="form.password" type="password" show-password />
          </el-form-item>
          <el-form-item label="角色">
            <el-select v-model="form.role" style="width: 100%">
              <el-option v-for="(label, value) in roleLabels" :key="value" :value="value" :label="label" />
            </el-select>
          </el-form-item>
          <el-form-item v-if="form.role !== 'admin'" label="基地范围">
            <el-select v-model="form.base_id" style="width: 100%">
              <el-option v-for="site in sites" :key="site.id" :value="site.id" :label="site.base_name" />
            </el-select>
          </el-form-item>
          <el-form-item label="账号状态">
            <el-switch v-model="form.status" :active-value="1" :inactive-value="0" active-text="启用" inactive-text="停用" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">保存用户</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.user-cell {
  display: flex;
  align-items: center;
  gap: 9px;
}

.user-cell > span {
  display: grid;
  width: 31px;
  height: 31px;
  place-items: center;
  border-radius: 50%;
  color: #fff;
  background: var(--brand-deep);
  font-size: 10px;
  font-weight: 700;
}

.user-cell div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.user-cell b {
  color: #33473b;
  font-size: 12px;
}

.user-cell small {
  color: #8c9791;
  font-size: 9px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 14px;
}

@media (max-width: 760px) {
  .form-grid {
    grid-template-columns: 1fr;
  }
}
</style>
