import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  AllocationInfo,
  EligibilityInfo,
  EntryRow,
  OverviewResult,
  PageResult,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  values: Record<string, string> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, values }),
  })
  return await response.json()
}

/** 本罐交给调配的累计上限、已领用量与余量。 */
export async function loadAllocation(id: number): Promise<AllocationInfo> {
  const response = await request(`/api/concentrate/${id}/allocation`)
  if (!response.ok) throw new Error('可调配重量读取失败')
  return await response.json()
}

/** 配方此刻的真实领用资格，只查不扣。 */
export async function loadEligibility(id: number): Promise<EligibilityInfo> {
  const response = await request(`/api/blending_honey/${id}/eligibility`)
  if (!response.ok) throw new Error('领用资格读取失败')
  return await response.json()
}

/** 配方已扣量、待领量回查。 */
export async function loadFormula(id: number): Promise<Record<string, unknown>> {
  const response = await request(`/api/blending_honey/${id}/formula`)
  if (!response.ok) throw new Error('配方领用数据读取失败')
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
