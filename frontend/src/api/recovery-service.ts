/**
 * 工序恢复凭据 API：修复实施中断重开后的影像收件、复核与续验。
 * 所有写操作返回统一 ActionResult，业务失败（ok=false）由调用方展示消息。
 */
import { request } from './client'

export interface BackCandidate {
  receipt_no: string
  source: string
  batch: string
  image_ref: string
  captured_at: string
  received_at: string | null
  delivery_state: string
  review_state: string
  eligible: boolean
  effective: boolean
  adopted: boolean
}

export interface RecoverySnapshot {
  entry_id: number
  opened: boolean
  process_status: string
  关联方案: string
  操作步骤: string
  application_no: string
  opened_at: string
  front: {
    image_ref: string
    captured_at: string
    batch: string
    received_at: string
    adopted: boolean
    measurement: { measured_by: string; readings: string } | null
    measurement_receipt_no: string | null
    measurement_signed_at: string | null
  } | null
  back_candidates: BackCandidate[]
  adopted_back_receipt_no: string | null
  completion: {
    receipt_no: string
    application_no: string
    registered_at: string
    evidence: Record<string, unknown>
  } | null
  completed: boolean
  events: { seq: number; at: string; action: string; detail: string }[]
  message?: string
}

export interface RecoveryResult {
  ok: boolean
  message: string
  entry: RecoverySnapshot | null
}

async function post(path: string, body: Record<string, unknown> = {}): Promise<RecoveryResult> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return (await response.json()) as RecoveryResult
}

export async function listRecoveries(): Promise<RecoverySnapshot[]> {
  const response = await request('/api/restore/recoveries')
  if (!response.ok) throw new Error('工序恢复凭据读取失败')
  const data = (await response.json()) as { items: RecoverySnapshot[] }
  return data.items
}

export async function getRecovery(entryId: number): Promise<RecoverySnapshot> {
  const response = await request(`/api/restore/recoveries/${entryId}`)
  if (!response.ok) throw new Error('工序恢复凭据读取失败')
  return (await response.json()) as RecoverySnapshot
}

export function openRecovery(
  entryId: number,
  payload: { front_image: string; captured_at: string; batch?: string; operator?: string },
): Promise<RecoveryResult> {
  return post(`/api/restore/recoveries/${entryId}/open`, payload)
}

export function signFrontMeasurement(
  entryId: number,
  payload: { measured_by: string; readings: string },
): Promise<RecoveryResult> {
  return post(`/api/restore/recoveries/${entryId}/front-measurement`, payload)
}

export function intakeBack(
  entryId: number,
  payload: {
    source: string
    image_ref: string
    captured_at: string
    batch?: string
    delivery_state?: string
  },
): Promise<RecoveryResult> {
  return post(`/api/restore/recoveries/${entryId}/back-intake`, payload)
}

export function retryBack(entryId: number, receiptNo: string): Promise<RecoveryResult> {
  return post(`/api/restore/recoveries/${entryId}/back-retry`, { receipt_no: receiptNo })
}

export function reviewBack(
  entryId: number,
  receiptNo: string,
  eligible: boolean,
): Promise<RecoveryResult> {
  return post(`/api/restore/recoveries/${entryId}/back-review`, {
    receipt_no: receiptNo,
    eligible,
  })
}

export function continueAcceptance(entryId: number): Promise<RecoveryResult> {
  return post(`/api/restore/recoveries/${entryId}/continue-acceptance`)
}
