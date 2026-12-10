export interface QualityTerm {
  label: string
  hint: string
}

export const ISSUE_LABELS: Record<string, QualityTerm> = {
  PHI_NOT_SATISFIED: {
    label: '未满安全间隔期',
    hint: '距离最后一次施药还没到该作物的安全间隔期，现在采就带残留风险',
  },
  PHI_MISSING: {
    label: '缺该作物间隔期',
    hint: '登记证上没有登记这种作物的安全间隔期天数，无法计算可采日',
  },
  REGISTRATION_UNCONFIRMED: {
    label: '登记证未确认',
    hint: '施药明细里的登记证号还没人工确认，或对不上当日有效的版本',
  },
  REGISTRATION_NOT_EFFECTIVE: {
    label: '登记证当日无效',
    hint: '施药那天这张登记证还没生效、已过期或已撤销',
  },
  CROP_NOT_APPROVED: {
    label: '超登记作物范围',
    hint: '这张登记证没有登记用于该作物，属于超范围用药',
  },
  DOSE_MISSING: {
    label: '缺用药剂量',
    hint: '施药明细没有填剂量，无法判断是否超量',
  },
  DOSE_EXCEEDED: {
    label: '超剂量用药',
    hint: '实际用量超过登记证标签上的每亩最大用量',
  },
  TIMES_EXCEEDED: {
    label: '超使用次数',
    hint: '一季内同一登记证的使用次数超过标签上限',
  },
  RESIDUE_TEST_MISSING: {
    label: '缺残留检测',
    hint: '该批次还没有合格的农药残留检测记录',
  },
  RESIDUE_REPORT_PENDING_REVIEW: {
    label: '检测报告待复核',
    hint: '检测报告已经提交，等待 QC 核对样品、项目和原始附件',
  },
  RESIDUE_TEST_FAILED: {
    label: '残留检测不合格',
    hint: '抽检结果超过限量值，整批需要复检或处置',
  },
  RESIDUE_EXCEEDED: {
    label: '残留超标',
    hint: '抽检值超过限量值，整批需要复检或处置',
  },
  SPRAY_DATE_MISSING: {
    label: '缺施药日期',
    hint: '施药记录没有日期，无法推算安全间隔期',
  },
  CHECK_STALE: {
    label: '证据已变更',
    hint: '核查之后用药或检测证据被改过，原结论失效需重新核查',
  },
}

export const DISPOSITIONS: Record<string, QualityTerm> = {
  delay: {
    label: '延期采收',
    hint: '把采收日推到最早可采日之后，等安全间隔期满足再采',
  },
  add_test: {
    label: '补做检测',
    hint: '批次缺残留检测报告，安排抽样送检后才能放行',
  },
  retest: {
    label: '复检',
    hint: '已有不合格或接近限值的结果，重新抽样再测一次',
  },
  retest_or_dispose: {
    label: '复检或处置',
    hint: '残留超标，复检仍不通过则转销毁或改作非食用用途',
  },
  hold: {
    label: '扣留',
    hint: '整批扣留，未解除前不得出库销售',
  },
  supplement_evidence: {
    label: '补充用药证据',
    hint: '施药日期或明细不全，补齐原始记录后可重新核查',
  },
  supplement_certificate: {
    label: '补充登记证依据',
    hint: '登记证缺该作物的登记或间隔期条款，需补正标签资料',
  },
  stop_or_recheck_label: {
    label: '停用或复核标签',
    hint: '登记证未核准该作物，换成合规药剂或核对标签后重录',
  },
  hard_block_review: {
    label: '阻断待复核',
    hint: '超剂量或超次数，默认拦截，人工确认后才可能放行',
  },
  manual_review: {
    label: '人工判定',
    hint: '规则没有覆盖的情况，由质量负责人判断如何处理',
  },
}

export function issueLabel(code?: string | null): string {
  if (!code) return '—'
  return ISSUE_LABELS[code]?.label || code
}

export function issueHint(code?: string | null): string {
  if (!code) return ''
  return ISSUE_LABELS[code]?.hint || '系统未收录该问题的说明'
}

export function dispositionLabel(code?: string | null): string {
  if (!code) return '—'
  return DISPOSITIONS[code]?.label || code
}

export function dispositionHint(code?: string | null): string {
  if (!code) return ''
  return DISPOSITIONS[code]?.hint || '系统未收录该处置方式的说明'
}
