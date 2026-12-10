import http from './http'
import type { Page } from '@/types'

export interface AgentTool {
  name: string
  title: string
  kind: string
  required: string[]
}

export interface AgentSkill {
  key: string
  title: string
  desc: string
  knowledge: string
  tools: AgentTool[]
}

export interface AgentDef {
  key: string
  name: string
  architecture: string
  architecture_note: string
  summary: string
  capabilities: string[]
  examples: string[]
  tools: AgentTool[]
  skills?: AgentSkill[]
}

export interface AgentStep {
  step_no: number
  agent_name: string
  decision: string | null
  tool_name: string | null
  arguments: Record<string, unknown>
  status: string
  result_summary: string | null
  error_code: string | null
  latency_ms: number | null
  evidence_refs: string[]
}

export interface PendingAction {
  token: string
  run_id: number | null
  tool_name: string
  action_type: string
  target_type: string
  target_id: string
  preview: Record<string, unknown>
  status: string
  created_at: string
  expires_at: string | null
}

export interface AgentRunResult {
  id: number
  task: string
  agent_type: string
  status: string
  finish_reason: string
  answer: string
  steps_count: number
  trace_url: string | null
  total_tokens: number
  steps: AgentStep[]
  pending_actions?: PendingAction[]
  report_file?: string | null
  download_path?: string | null
  verdict?: string | null
  skill?: string | null
  skill_title?: string | null
  reason?: string | null
  started_at?: string | null
}

export interface PlatformHealth {
  mcp: { ok: boolean; tools: string[]; error: string | null }
  dify: { ok: boolean }
  langsmith: { ok: boolean }
  limits: { max_tool_calls: number; tool_timeout_seconds: number }
}

export const agentPlatformApi = {
  catalog: () => http.get<AgentDef[]>('/agent-platform/catalog'),
  health: () => http.get<PlatformHealth>('/agent-platform/health'),
  run: (agentKey: string, task: string) =>
    http.post<AgentRunResult>(
      '/agent-platform/run',
      { agent_key: agentKey, task },
      { timeout: 300000 },
    ),
  runs: (params: { page: number; page_size: number; agent_key?: string }) =>
    http.get<Page<AgentRunResult>>('/agent-platform/runs', { params }),
  runDetail: (id: number) => http.get<AgentRunResult>(`/agent-platform/runs/${id}`),
  pending: (status = 'pending') =>
    http.get<PendingAction[]>('/agent-platform/pending', { params: { status } }),
  confirm: (token: string) => http.post<{ message: string; status: string }>(`/agent-platform/pending/${token}/confirm`),
  undo: (token: string) => http.post<{ message: string; status: string }>(`/agent-platform/pending/${token}/undo`),
  download: (filename: string) =>
    http.get<Blob>(`/agent-platform/downloads/${filename}`, { responseType: 'blob' }),
}
