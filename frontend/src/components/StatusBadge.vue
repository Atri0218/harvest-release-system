<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ status: string; label?: string }>()

const labels: Record<string, string> = {
  planned: '草稿',
  pending_release: '待放行',
  released: '已放行',
  harvested: '已采收',
  closed: '已归档',
  suspended: '已暂停',
  cancelled: '已取消',
  allowed: '允许放行',
  needs_review: '需要复核',
  blocked: '已阻断',
  undecidable: '证据不足',
  uploaded: '已上传',
  processing: '处理中',
  ready: '可用于问答',
  failed: '处理失败',
  deleted: '已删除',
  completed: '已完成',
  running: '运行中',
  pending: '待评价',
  approved: '人工认可',
  needs_improvement: '需改进',
  ok: '成功',
  error: '异常',
  denied: '已拒绝',
  timeout: '已超时',
  waiting: '待间隔期',
  conflict: '计划冲突',
  shipped: '已出库',
  voided: '已作废',
  open: '待处理',
  in_progress: '处理中',
  submitted: '待复核',
}

const kind = computed(() => {
  if (
    ['released', 'allowed', 'ready', 'completed', 'approved', 'ok', 'shipped'].includes(props.status)
  ) {
    return 'success'
  }
  if (
    [
      'blocked',
      'failed',
      'cancelled',
      'suspended',
      'error',
      'denied',
      'timeout',
      'conflict',
      'voided',
    ].includes(props.status)
  ) {
    return 'danger'
  }
  if (
    ['pending_release', 'needs_review', 'undecidable', 'processing', 'running', 'waiting', 'in_progress', 'submitted'].includes(
      props.status,
    )
  ) {
    return 'warning'
  }
  return 'neutral'
})
</script>

<template>
  <span class="status-badge" :class="`status-badge--${kind}`">
    <i />
    {{ label || labels[status] || status }}
  </span>
</template>

<style scoped>
.status-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 24px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 650;
  white-space: nowrap;
}

.status-badge i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}

.status-badge--success {
  color: #27705a;
  background: #eaf5ef;
}

.status-badge--danger {
  color: #a44845;
  background: #fbeceb;
}

.status-badge--warning {
  color: #9a692b;
  background: #fbf2e5;
}

.status-badge--neutral {
  color: #65716a;
  background: #eff2f0;
}
</style>
