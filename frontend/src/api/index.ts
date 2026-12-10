import axios from 'axios'
import http from './http'
import type {
  AgentConfig,
  AgentRun,
  AlertRecord,
  AuditLogRecord,
  AskResponse,
  CertificateRecord,
  ChatMessage,
  Conversation,
  CertificateLedger,
  CorrectiveTaskRecord,
  CropCycle,
  CropVarietyProfile,
  DashboardSummary,
  EvalCase,
  EvalRun,
  HarvestLot,
  HarvestWindow,
  KnowledgeChunk,
  KnowledgeDocument,
  KnowledgeStats,
  LotWorkbench,
  LogFileInfo,
  LogTailResponse,
  LoginResponse,
  ModelService,
  OperationLogRecord,
  OperationLogStats,
  Page,
  PendingShipment,
  PublicCertificate,
  PesticideRegistration,
  Plot,
  ResidueTestRecord,
  ResidueTestReport,
  ResidueTestReportRecord,
  SearchResponse,
  ShipmentRecord,
  ShipmentStats,
  Site,
  SprayEvent,
  User,
  UserRecord,
  WeeklyReport,
} from '@/types'

export const authApi = {
  login: (payload: { username: string; password: string }) =>
    http.post<LoginResponse>('/auth/login', payload),
  logout: () => http.post<{ ok: boolean }>('/auth/logout'),
  me: () => http.get<User>('/auth/me'),
}

export const dashboardApi = {
  summary: () => http.get<DashboardSummary>('/dashboard/summary'),
  health: () => http.get('/health', { baseURL: '' }),
}

export const lotApi = {
  list: (params?: Record<string, unknown>) =>
    http.get<Page<HarvestLot>>('/lots', { params }),
  create: (payload: { lot_no: string; crop_cycle_id: number; planned_harvest_date: string }) =>
    http.post<HarvestLot>('/lots', payload),
  createFromForecast: (payload: Record<string, unknown>) =>
    http.post<{
      summary: string
      data: { lot_id: number; lot_no: string; status: string }
    }>('/lots/from-forecast', payload),
  workbench: (id: number) => http.get<LotWorkbench>(`/lots/${id}/workbench`),
  update: (id: number, payload: Record<string, unknown>) =>
    http.patch<HarvestLot>(`/lots/${id}`, payload),
  remove: (id: number) => http.delete(`/lots/${id}`),
  check: (id: number) => http.post(`/lots/${id}/checks`),
  decide: (id: number, payload: Record<string, unknown>) =>
    http.post<HarvestLot>(`/lots/${id}/decisions`, payload),
  tests: (id: number) => http.get(`/lots/${id}/tests`),
  addTest: (id: number, payload: Record<string, unknown>) =>
    http.post(`/lots/${id}/tests`, payload),
  testReports: (id: number) => http.get<ResidueTestReport[]>(`/lots/${id}/test-reports`),
  createTestReport: (id: number, form: FormData) =>
    http.post<ResidueTestReport>(`/lots/${id}/test-reports`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  reviewTestReport: (
    lotId: number,
    reportId: number,
    payload: { decision: 'approve' | 'reject'; note?: string },
  ) =>
    http.post<ResidueTestReport>(
      `/lots/${lotId}/test-reports/${reportId}/review`,
      payload,
    ),
  downloadTestReport: (lotId: number, reportId: number) =>
    http.get<Blob>(`/lots/${lotId}/test-reports/${reportId}/attachment`, {
      responseType: 'blob',
    }),
  startTask: (lotId: number, taskId: number, payload: Record<string, unknown> = {}) =>
    http.post(`/lots/${lotId}/corrective-tasks/${taskId}/start`, payload),
  submitTask: (lotId: number, taskId: number, payload: Record<string, unknown>) =>
    http.post(`/lots/${lotId}/corrective-tasks/${taskId}/submit`, payload),
  reviewTask: (lotId: number, taskId: number, payload: Record<string, unknown>) =>
    http.post(`/lots/${lotId}/corrective-tasks/${taskId}/review`, payload),
  closeTask: (lotId: number, taskId: number, payload: Record<string, unknown>) =>
    http.post(`/lots/${lotId}/corrective-tasks/${taskId}/review`, {
      decision: 'approve',
      note: payload.note,
    }),
  evaluateCertificate: (id: number) =>
    http.post<{ eligible: boolean; reasons: string[] }>(`/lots/${id}/certificate/evaluate`),
  issueCertificate: (id: number) => http.post(`/lots/${id}/certificate/issue`),
  cycles: () => http.get<CropCycle[]>('/master-data/cycles'),
  varietyProfiles: (params?: Record<string, unknown>) =>
    http.get<CropVarietyProfile[]>('/master-data/variety-profiles', { params }),
  harvestWindow: (params?: Record<string, unknown>) =>
    http.get<HarvestWindow>('/lots/harvest-window', { params }),
}

export const shipmentApi = {
  list: (params?: Record<string, unknown>) =>
    http.get<Page<ShipmentRecord>>('/shipments', { params }),
  stats: () => http.get<ShipmentStats>('/shipments/stats'),
  pending: (params?: Record<string, unknown>) =>
    http.get<PendingShipment[]>('/shipments/pending', { params }),
  ledger: (certificateId: number) =>
    http.get<CertificateLedger>(`/shipments/certificates/${certificateId}/ledger`),
  create: (payload: Record<string, unknown>) => http.post<ShipmentRecord>('/shipments', payload),
  void: (id: number, payload: { reason: string }) =>
    http.post<ShipmentRecord>(`/shipments/${id}/void`, payload),
}

export const knowledgeApi = {
  list: (params?: Record<string, unknown>) =>
    http.get<Page<KnowledgeDocument>>('/knowledge/documents', { params }),
  stats: () => http.get<KnowledgeStats>('/knowledge/stats'),
  upload: (form: FormData) =>
    http.post<KnowledgeDocument>('/knowledge/documents', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  replace: (id: number, form: FormData) =>
    http.put<KnowledgeDocument>(`/knowledge/documents/${id}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  reindex: (id: number) =>
    http.post<KnowledgeDocument>(`/knowledge/documents/${id}/reindex`),
  chunks: (id: number) =>
    http.get<KnowledgeChunk[]>(`/knowledge/documents/${id}/chunks`),
  remove: (id: number) => http.delete(`/knowledge/documents/${id}`),
  search: (payload: { query: string; top_k: number; mode: 'vector' | 'bm25' | 'hybrid' }) =>
    http.post<SearchResponse>('/knowledge/search', payload),
  ask: (payload: { question: string; top_k?: number }) =>
    http.post<AskResponse>('/knowledge/ask', payload),
}

export const chatApi = {
  conversations: () => http.get<Conversation[]>('/chat/conversations'),
  createConversation: () => http.post<Conversation>('/chat/conversations'),
  conversation: (id: number) =>
    http.get<Conversation & { messages: ChatMessage[] }>(`/chat/conversations/${id}`),
  removeConversation: (id: number) => http.delete(`/chat/conversations/${id}`),
  send: (payload: { content: string; conversation_id?: number | null }) =>
    http.post<{ conversation: Conversation; message: ChatMessage }>('/chat/messages', payload),
}

export const evaluationApi = {
  cases: (params?: Record<string, unknown>) =>
    http.get<Page<EvalCase>>('/evaluations/cases', { params }),
  createCase: (payload: Partial<EvalCase>) =>
    http.post<EvalCase>('/evaluations/cases', payload),
  updateCase: (id: number, payload: Partial<EvalCase>) =>
    http.put<EvalCase>(`/evaluations/cases/${id}`, payload),
  removeCase: (id: number) => http.delete(`/evaluations/cases/${id}`),
  importDefaults: () => http.post('/evaluations/cases/import-defaults'),
  run: (payload: { name?: string; case_ids: number[] }) =>
    http.post<EvalRun>('/evaluations/runs', payload),
  runs: (params?: Record<string, unknown>) =>
    http.get<Page<EvalRun>>('/evaluations/runs', { params }),
  runDetail: (id: number) => http.get<EvalRun>(`/evaluations/runs/${id}`),
  review: (id: number, payload: { judgement: string; note?: string }) =>
    http.patch(`/evaluations/results/${id}/review`, payload),
}

export const agentApi = {
  models: () => http.get<ModelService[]>('/model-services'),
  createModel: (payload: Record<string, unknown>) =>
    http.post<ModelService>('/model-services', payload),
  updateModel: (id: number, payload: Record<string, unknown>) =>
    http.put<ModelService>(`/model-services/${id}`, payload),
  disableModel: (id: number) => http.delete(`/model-services/${id}`),
  testModel: (id: number) =>
    http.post(`/model-services/${id}/test`, { prompt: '请只回复：连接正常' }),
  config: () => http.get<AgentConfig>('/agent-config'),
  saveConfig: (payload: Record<string, unknown>) =>
    http.put<AgentConfig>('/agent-config', payload),
  agentConfigs: () => http.get<AgentConfig[]>('/agent-configurations'),
  saveAgentConfig: (agentKey: string, payload: Record<string, unknown>) =>
    http.put<AgentConfig>(`/agent-configurations/${agentKey}`, payload),
  run: (task: string) => http.post<AgentRun>('/assistant/runs', { task }),
  runs: (params?: Record<string, unknown>) =>
    http.get<Page<AgentRun>>('/assistant/runs', { params }),
  runDetail: (id: number) => http.get<AgentRun>(`/assistant/runs/${id}`),
}

export const operationApi = {
  correctiveTasks: (params?: Record<string, unknown>) =>
    http.get<Page<CorrectiveTaskRecord>>('/operations/corrective-tasks', { params }),
  tests: (params?: Record<string, unknown>) =>
    http.get<Page<ResidueTestRecord>>('/operations/tests', { params }),
  testReports: (params?: Record<string, unknown>) =>
    http.get<Page<ResidueTestReportRecord>>('/operations/test-reports', { params }),
  certificates: (params?: Record<string, unknown>) =>
    http.get<Page<CertificateRecord>>('/operations/certificates', { params }),
  auditLogs: (params?: Record<string, unknown>) =>
    http.get<Page<AuditLogRecord>>('/operations/audit-logs', { params }),
  alerts: (params?: Record<string, unknown>) =>
    http.get<Page<AlertRecord>>('/operations/alerts', { params }),
  resolveAlert: (id: number) =>
    http.post<AlertRecord>(`/operations/alerts/${id}/resolve`),
  weeklyReport: (params?: Record<string, unknown>) =>
    http.get<WeeklyReport>('/operations/weekly-report', { params }),
  exportCsv: (kind: string) =>
    http.get<Blob>(`/operations/exports/${kind}`, { responseType: 'blob' }),
  closeTask: (lotId: number, taskId: number, payload: Record<string, unknown>) =>
    http.post(`/lots/${lotId}/corrective-tasks/${taskId}/review`, {
      decision: 'approve',
      note: payload.note,
    }),
}

export const sprayApi = {
  list: (params?: Record<string, unknown>) =>
    http.get<SprayEvent[]>('/sprays', { params }),
  create: (payload: Record<string, unknown>) => http.post<SprayEvent>('/sprays', payload),
  update: (id: number, payload: Record<string, unknown>) =>
    http.patch<SprayEvent>(`/sprays/${id}`, payload),
  remove: (id: number) => http.delete(`/sprays/${id}`),
}

export const registrationApi = {
  list: () => http.get<PesticideRegistration[]>('/master-data/registrations'),
  create: (payload: Record<string, unknown>) =>
    http.post<PesticideRegistration>('/master-data/registrations', payload),
  update: (id: number, payload: Record<string, unknown>) =>
    http.put<PesticideRegistration>(`/master-data/registrations/${id}`, payload),
  revoke: (id: number, payload: Record<string, unknown>) =>
    http.post<PesticideRegistration>(`/master-data/registrations/${id}/revoke`, payload),
  cycles: () => http.get<CropCycle[]>('/master-data/cycles'),
  sites: () => http.get<Site[]>('/master-data/sites'),
  plots: () => http.get<Plot[]>('/master-data/plots'),
  createSite: (payload: Record<string, unknown>) => http.post<Site>('/master-data/sites', payload),
  updateSite: (id: number, payload: Record<string, unknown>) =>
    http.patch<Site>(`/master-data/sites/${id}`, payload),
  disableSite: (id: number) => http.delete(`/master-data/sites/${id}`),
  createPlot: (payload: Record<string, unknown>) =>
    http.post<Plot>('/master-data/plots', payload),
  updatePlot: (id: number, payload: Record<string, unknown>) =>
    http.patch<Plot>(`/master-data/plots/${id}`, payload),
  disablePlot: (id: number) => http.delete(`/master-data/plots/${id}`),
  createCycle: (payload: Record<string, unknown>) =>
    http.post<CropCycle>('/master-data/cycles', payload),
  updateCycle: (id: number, payload: Record<string, unknown>) =>
    http.patch<CropCycle>(`/master-data/cycles/${id}`, payload),
  createVarietyProfile: (payload: Record<string, unknown>) =>
    http.post<CropVarietyProfile>('/master-data/variety-profiles', payload),
  updateVarietyProfile: (id: number, payload: Record<string, unknown>) =>
    http.put<CropVarietyProfile>(`/master-data/variety-profiles/${id}`, payload),
  disableVarietyProfile: (id: number) =>
    http.delete(`/master-data/variety-profiles/${id}`),
  deleteCycle: (id: number) => http.delete(`/master-data/cycles/${id}`),
}

export const userApi = {
  list: () => http.get<UserRecord[]>('/users'),
  create: (payload: Record<string, unknown>) => http.post<UserRecord>('/users', payload),
  update: (id: number, payload: Record<string, unknown>) =>
    http.patch<UserRecord>(`/users/${id}`, payload),
  disable: (id: number) => http.delete(`/users/${id}`),
}

export const systemApi = {
  logFiles: () => http.get<{ files: LogFileInfo[]; log_dir: string }>('/system/logs'),
  tailLog: (params: { file: string; lines?: number; keyword?: string }) =>
    http.get<LogTailResponse>('/system/logs/tail', { params }),
  operationLogs: (params?: Record<string, unknown>) =>
    http.get<Page<OperationLogRecord>>('/system/operation-logs', { params }),
  operationStats: (params?: Record<string, unknown>) =>
    http.get<OperationLogStats>('/system/operation-logs/stats', { params }),
  exportOperationLogs: (params?: Record<string, unknown>) =>
    http.get<Blob>('/system/operation-logs/export', { params, responseType: 'blob' }),
}

export const publicApi = {
  verifyCertificate: (code: string) =>
    axios.get<PublicCertificate>(
      `${import.meta.env.VITE_API_BASE_URL || '/api/v1'}/public/certificates/${code}`,
    ),
}
