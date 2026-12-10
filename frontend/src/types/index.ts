export interface User {
  id: number
  username: string
  display_name: string
  role: string
  base_id: number | null
  status: number
}

export interface UserRecord extends User {
  created_at: string
  base_name: string | null
}

export interface Site {
  id: number
  base_code: string
  base_name: string
  status: number
  address: string | null
  contact_name: string | null
  contact_phone: string | null
  credit_code: string | null
}

export interface LoginResponse {
  access_token: string
  token_type: string
  expires_in: number
  user: User
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface HarvestLot {
  id: number
  lot_no: string
  crop_cycle_id: number
  planned_harvest_date: string
  actual_harvest_date: string | null
  quantity: string | null
  quantity_unit: string
  status: string
  latest_check_run_id: number | null
  release_by: string | null
  released_at: string | null
  created_by: string | null
  created_at: string
  updated_at: string
  crop_name: string | null
  plot_code: string | null
  plot_name: string | null
  base_name: string | null
  latest_check: CheckRun | null
}

export interface LotCycleContext {
  id: number
  plot_id: number
  crop_code: string
  crop_name: string
  crop_category: string | null
  variety: string | null
  season: string
  plant_date: string | null
  planned_harvest_date: string | null
  plot_code: string | null
  plot_name: string | null
  base_code: string | null
  base_name: string | null
}

export interface LotResidueTest {
  id: number
  lot_id: number
  report_id: number | null
  tested_at: string | null
  item: string
  result: string | null
  limit_value: string | null
  detection_limit: string | null
  unit: string | null
  passed: boolean
  below_detection: boolean
  method: string | null
  source: string | null
  report_no: string | null
  created_at: string
}

export interface ResidueTestReport {
  id: number
  lot_id: number
  report_no: string
  lab_name: string | null
  sample_no: string
  sampled_at: string | null
  sampled_by: string | null
  sample_location: string | null
  sampling_method: string | null
  received_at: string | null
  reported_at: string | null
  source_type: 'lab' | 'rapid'
  attachment_name: string | null
  attachment_download_path: string | null
  remarks: string | null
  status: 'pending_review' | 'approved' | 'rejected'
  submitted_by: string | null
  submitted_at: string
  reviewed_by: string | null
  reviewed_at: string | null
  review_note: string | null
  created_at: string
  items: LotResidueTest[]
}

export interface ResidueTestReportRecord extends ResidueTestReport {
  lot_no: string
  crop_name: string | null
  plot_code: string | null
  base_name: string | null
}

export interface LotCorrectiveTask {
  id: number
  lot_id: number
  check_run_id: number
  issue_code: string
  disposition_type: string
  description: string
  assignee_id: number | null
  assignee_name: string | null
  assignee_role: string | null
  due_date: string | null
  status: string
  handling_result: string | null
  submitted_by: string | null
  submitted_at: string | null
  reviewed_by: string | null
  reviewed_at: string | null
  review_note: string | null
  evidence_json: Record<string, unknown>
  closed_by: string | null
  closed_at: string | null
  created_at: string
}

export interface CertificateSnapshot {
  issuer_org?: string | null
  issuer_code?: string | null
  origin_place?: string | null
  base_code?: string | null
  contact_name?: string | null
  contact_phone?: string | null
  product_name?: string | null
  variety?: string | null
  crop_category?: string | null
  plot_code?: string | null
  plot_name?: string | null
  quantity?: string | null
  quantity_unit?: string | null
  harvest_date?: string | null
  test_summary?: {
    count?: number
    passed?: boolean
    items?: string[]
    report_nos?: string[]
    latest_tested_at?: string | null
  }
  declaration?: string | null
  rule_version?: string | null
  check_run_id?: number | null
  released_at?: string | null
  legacy?: boolean
  backfilled?: boolean
}

export interface LotCertificate {
  id: number
  cert_no: string
  lot_id: number
  status: string
  check_result: Record<string, unknown>
  snapshot_json?: CertificateSnapshot
  verify_code?: string | null
  issuer: string | null
  issued_at: string | null
  created_at: string
}

export interface LotStatusLog {
  id: number
  from_status: string | null
  to_status: string
  reason: string | null
  operator: string | null
  created_at: string
}

export interface LotWorkbenchSummary {
  spray_count: number
  test_count: number
  failed_test_count: number
  test_report_count: number
  pending_test_report_count: number
  approved_test_report_count: number
  open_task_count: number
  certificate_no: string | null
  latest_check_status: string | null
  next_action: string
  certificate_quantity: string | null
  shipped_quantity: string
  remaining_quantity: string | null
  shipment_count: number
  consignee_count: number
}

export interface LotWorkbench {
  lot: HarvestLot
  cycle: LotCycleContext
  sprays: SprayEvent[]
  registrations: PesticideRegistration[]
  tests: LotResidueTest[]
  test_reports: ResidueTestReport[]
  corrective_tasks: LotCorrectiveTask[]
  check_history: CheckRun[]
  certificates: LotCertificate[]
  status_logs: LotStatusLog[]
  summary: LotWorkbenchSummary
}

export interface CropCycle {
  id: number
  plot_id: number
  variety_profile_id: number | null
  crop_code: string
  crop_name: string
  crop_variety?: string | null
  variety: string | null
  season: string
  plant_date: string | null
  planned_harvest_date: string | null
  plot_code?: string
  plot_name?: string
  base_name?: string
}

export interface CropVarietyProfile {
  id: number
  crop_code: string
  crop_name: string
  variety: string
  cultivation_type: 'greenhouse' | 'open_field' | 'both'
  maturity_basis: 'sowing' | 'transplant'
  maturity_days_min: number
  maturity_days_max: number
  harvest_type: 'single' | 'continuous'
  season: string
  region: string
  source_doc: string
  source_page: string | null
  source_version: string
  status: number
  notes: string | null
  created_at: string
  updated_at: string
}

export interface Plot {
  id: number
  base_id: number
  plot_code: string
  name: string
  area_mu: string | null
  status: number
}

export interface CheckRun {
  id: number
  lot_id: number
  input_hash: string
  gate_status: string
  issues_json: Array<{
    code: string
    severity: string
    message: string
    evidence: Record<string, unknown>
  }>
  evidence_json: Record<string, unknown>
  engine_version: string
  rule_version: string
  created_at: string
}

export interface SprayItem {
  id: number
  reg_no_confirmed: string | null
  reg_snapshot_id: number | null
  dose: string | null
  dose_unit: string | null
  status: string
}

export interface SprayEvent {
  id: number
  crop_cycle_id: number
  spray_date: string | null
  raw_text: string
  operator: string | null
  status: string
  created_at: string
  items: SprayItem[]
}

export interface PesticideRegistration {
  id: number
  registration_no: string
  pesticide_name: string
  label_version: string
  effective_from: string
  effective_to: string | null
  revoked_at: string | null
  approved_crops: string[]
  phi_days_by_crop: Record<string, number>
  max_times_per_season: number | null
  max_dose_per_mu: string | null
  dose_unit: string | null
  clause_text: string | null
  source: string | null
  created_at: string
}

export interface KnowledgeDocument {
  id: number
  title: string
  filename: string
  file_ext: string
  status: string
  visibility: string
  base_id: number | null
  current_version_id: number | null
  created_by: string
  failed_reason: string | null
  created_at: string
  updated_at: string
  chunk_count: number
  char_count: number
  version_no: number | null
  embedding_model: string | null
  source_path: string | null
}

export interface KnowledgeStats {
  document_total: number
  ready_count: number
  processing_count: number
  failed_count: number
  chunk_total: number
  char_total: number
  vector_total: number
  embedding_model: string
  chat_model: string
  embedding_status: string
  embedding_ready: boolean
}

export interface KnowledgeChunk {
  id: string
  document_id: number
  version_id: number
  chunk_no: number
  page_no: number | null
  section: string | null
  char_start: number
  char_end: number
  content: string
  is_current: number
}

export interface Citation {
  citation_id: string
  chunk_id: string
  document_id: number
  document_title: string
  version_id: number
  chunk_no: number
  page_no: number | null
  section: string | null
  score: number
  content: string
}

export interface RetrievedChunk {
  chunk_id: string
  document_id: number
  document_title: string
  version_id: number
  chunk_no: number
  page_no: number | null
  section: string | null
  score: number
  content: string
}

export interface SearchResponse {
  items: RetrievedChunk[]
  query: string
  top_k: number
}

export interface AskResponse {
  answer: string
  citations: Citation[]
  finish_reason: string
  model: string | null
  latency_ms: number | null
}

export interface Conversation {
  id: number
  title: string
  created_at: string
  updated_at: string
}

export interface ChatMessage {
  id: number
  conversation_id: number
  role: 'user' | 'assistant'
  content: string
  citations_json: Citation[]
  created_at: string
}

export interface EvalCase {
  id: number
  name: string
  question: string
  retrieval_type: string
  min_chunks: number
  min_documents: number
  reference_answer: string | null
  expected_files: string[]
  forbidden_phrases: string[]
  enabled: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface EvalResult {
  id: number
  run_id: number
  case_id: number
  question: string
  retrieved_json: Citation[]
  answer: string | null
  citations_json: Citation[]
  checks_json: Array<{ code: string; label: string; passed: boolean }>
  passed: number
  error_code: string | null
  latency_ms: number | null
  manual_judgement: string
  manual_note: string | null
  created_at: string
}

export interface EvalRun {
  id: number
  name: string
  status: string
  model: string | null
  total_count: number
  passed_count: number
  error_count: number
  avg_latency_ms: number | null
  config_snapshot: Record<string, unknown>
  started_at: string
  ended_at: string | null
  created_by: string
  results: EvalResult[]
}

export interface ModelService {
  id: number
  provider: string
  display_name: string
  model_name: string
  base_url: string
  api_key_env: string
  is_default: number
  enabled: number
  key_configured: boolean
}

export interface AgentConfig {
  id: number
  agent_key: string
  name: string
  system_prompt: string
  model_service_id: number | null
  temperature: number
  retrieval_enabled: number
  max_steps: number
  timeout_seconds: number
  enabled_tools: string[]
  enabled: number
  is_default: number
  updated_at: string
}

export interface AgentStep {
  id: number
  step_no: number
  agent_name: string
  decision: string | null
  tool_name: string | null
  arguments_json: Record<string, unknown>
  status: string
  result_summary: string | null
  evidence_refs_json: string[]
  error_code: string | null
  latency_ms: number | null
  created_at: string
}

export interface AgentRun {
  id: number
  user_id: number
  task: string
  status: string
  finish_reason: string | null
  answer: string | null
  evidence_refs: string[]
  steps_count: number
  trace_id: string | null
  total_tokens: number
  started_at: string
  ended_at: string | null
  steps: AgentStep[]
}

export interface DashboardSummary {
  lots_total: number
  pending_release: number
  blocked_runs: number
  documents_total: number
  documents_ready: number
  chunks_total: number
  agent_runs_total: number
  recent_lots: HarvestLot[]
  recent_documents: Array<Record<string, string | number>>
}

export interface CorrectiveTaskRecord {
  id: number
  lot_id: number
  lot_no: string
  crop_name: string | null
  check_run_id: number
  issue_code: string
  disposition_type: string
  description: string
  assignee_id: number | null
  assignee_name: string | null
  assignee_role: string | null
  due_date: string | null
  status: string
  handling_result: string | null
  submitted_by: string | null
  submitted_at: string | null
  reviewed_by: string | null
  reviewed_at: string | null
  review_note: string | null
  overdue: boolean
  closed_by: string | null
  closed_at: string | null
  created_at: string
}

export interface ResidueTestRecord {
  id: number
  lot_id: number
  lot_no: string
  crop_name: string | null
  tested_at: string | null
  item: string
  result: string | null
  limit_value: string | null
  unit: string | null
  passed: boolean
  source: string | null
  report_no: string | null
  created_at: string
}

export interface CertificateRecord {
  id: number
  cert_no: string
  lot_id: number
  lot_no: string
  crop_name: string | null
  status: string
  check_result: Record<string, unknown>
  verify_code?: string | null
  quantity?: string | null
  quantity_unit?: string | null
  shipped_quantity?: string | null
  remaining_quantity?: string | null
  issuer: string | null
  issued_at: string | null
  created_at: string
}

export interface AuditLogRecord {
  id: number
  username: string | null
  action: string
  entity_type: string
  entity_id: string | null
  detail_json: Record<string, unknown> | null
  trace_id: string | null
  created_at: string
}

export interface AlertRecord {
  id: number
  base_id: number | null
  alert_type: string
  severity: string
  title: string
  message: string
  entity_type: string
  entity_id: string
  status: string
  resolved_by: string | null
  resolved_at: string | null
  created_at: string
}

export interface WeeklyReport {
  period_start: string
  period_end: string
  lots_created: number
  lots_released: number
  blocked_checks: number
  tests_total: number
  tests_failed: number
  certificates_issued: number
  open_tasks: number
  overdue_tasks: number
  ready_documents: number
  open_alerts: number
  completion_rate: number
}

export interface LogFileInfo {
  key: string
  name: string
  exists: boolean
  size: number
  updated_at: string | null
}

export interface LogTailResponse {
  file: string
  lines: string[]
  matched: number
  truncated: boolean
  files: LogFileInfo[]
}

export interface OperationLogRecord {
  id: number
  request_id: string | null
  user_id: number | null
  username: string | null
  role: string | null
  action: string
  method: string
  path: string
  query: string | null
  status_code: number
  result: string
  duration_ms: number
  client_ip: string | null
  user_agent: string | null
  entity_type: string | null
  entity_id: string | null
  detail_json: Record<string, unknown>
  created_at: string
}

export interface OperationLogStats {
  days: { day: string; total: number; failed: number }[]
  top_actions: { action: string; total: number }[]
  top_slow: { action: string; path: string; total: number; avg_ms: number }[]
  top_users: { username: string; total: number }[]
  total: number
  failed: number
  avg_ms: number
}

export interface PublicCertificate {
  cert_no: string
  status: string
  available: boolean
  lot_status: string | null
  notice: string | null
  issuer_org: string | null
  origin_place: string | null
  contact_name: string | null
  contact_phone: string | null
  product_name: string | null
  variety: string | null
  quantity: string | null
  quantity_unit: string | null
  harvest_date: string | null
  tested: boolean
  test_passed: boolean
  test_items: string[]
  test_count: number
  declaration: string | null
  issued_at: string | null
  issuer: string | null
  verify_code: string
}

// 出库去向：证 → 货 → 收货方，构成可追溯闭环
export interface ShipmentRecord {
  id: number
  shipment_no: string
  certificate_id: number
  cert_no: string | null
  lot_id: number
  lot_no: string | null
  crop_name: string | null
  base_name: string | null
  shipped_at: string
  quantity: string
  quantity_unit: string
  consignee_name: string
  consignee_type: string
  consignee_contact: string | null
  consignee_phone: string | null
  destination: string | null
  transport_no: string | null
  status: string
  voided_reason: string | null
  voided_by: string | null
  voided_at: string | null
  operator: string | null
  remark: string | null
  created_at: string
  updated_at: string
}

export interface PendingShipment {
  certificate_id: number
  cert_no: string
  verify_code: string | null
  lot_id: number
  lot_no: string
  crop_name: string | null
  plot_code: string | null
  base_name: string | null
  issued_at: string | null
  quantity: string | null
  quantity_unit: string
  shipped_quantity: string
  remaining_quantity: string | null
  shipment_count: number
  lot_status: string
}

export interface CertificateLedger {
  certificate_id: number
  cert_no: string
  verify_code: string | null
  status: string
  issuer: string | null
  issued_at: string | null
  lot_id: number
  lot_no: string
  crop_name: string | null
  base_name: string | null
  quantity: string | null
  quantity_unit: string
  shipped_quantity: string
  remaining_quantity: string | null
  shipment_count: number
  consignee_summary: Array<{ consignee_name: string; quantity: string }>
  shipments: ShipmentRecord[]
}

export interface ShipmentStats {
  today_count: number
  today_quantity: string
  pending_certificates: number
  total_shipped: string
  consignee_types: Array<{ consignee_type: string; quantity: string }>
}

// 排产清单：哪块地今天能采、哪块还要等
export interface HarvestWindowItem {
  cycle_id: number
  base_id: number
  base_name: string | null
  plot_id: number
  plot_code: string
  plot_name: string
  crop_code: string
  crop_name: string
  variety: string | null
  season: string
  variety_profile_id: number | null
  plant_date: string | null
  planned_harvest_date: string | null
  maturity_days_min: number | null
  maturity_days_max: number | null
  maturity_basis: string | null
  harvest_type: string | null
  maturity_source: string | null
  maturity_start_date: string | null
  maturity_end_date: string | null
  latest_spray_date: string | null
  phi_days: number | null
  phi_clear_date: string | null
  earliest_harvest_date: string | null
  remaining_days: number | null
  status: string
  status_text: string
  blocking_item: string | null
  unconfirmed_items: number
  missing_phi_items: number
  prediction_basis: string | null
  active_lot_id: number | null
  active_lot_no: string | null
  note: string
}

export interface HarvestWindow {
  generated_at: string
  horizon_days: number
  items: HarvestWindowItem[]
  summary: { ready: number; waiting: number; conflict: number; unknown: number }
}
