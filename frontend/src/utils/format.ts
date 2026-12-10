import dayjs from 'dayjs'
import utc from 'dayjs/plugin/utc'

dayjs.extend(utc)

export function formatDate(value?: string | null, withTime = false): string {
  if (!value) return '—'
  const parsed = /(?:Z|[+-]\d{2}:?\d{2})$/.test(value) ? dayjs(value) : dayjs.utc(value).local()
  return parsed.format(withTime ? 'YYYY-MM-DD HH:mm' : 'YYYY-MM-DD')
}

export function formatDuration(milliseconds?: number | null): string {
  if (milliseconds == null) return '—'
  if (milliseconds < 1000) return `${milliseconds} ms`
  return `${(milliseconds / 1000).toFixed(1)} 秒`
}

export function formatFileSize(value?: number | null): string {
  if (value == null) return '—'
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / 1024 / 1024).toFixed(1)} MB`
}
