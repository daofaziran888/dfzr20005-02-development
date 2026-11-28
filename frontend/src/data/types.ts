/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
  /** 登记时单独填写的字段，缺省沿用 fields。 */
  createFields?: string[]
  /** 登记时可以不填的字段。 */
  optionalFields?: string[]
  /** 动作需要随请求提交的字段，填了才会弹出办理框。 */
  actionFields?: Record<string, string[]>
  /** 这些动作仅作展示，不在通用表格里直接执行。 */
  hiddenActions?: string[]
}

export type AllocationInfo = {
  ok: boolean
  message: string
  entry_id: number
  "可调配上限_kg": number | null
  "已领用_kg": number
  "可调配余量_kg": number
  "领用凭据": { "重量_kg": number; "可调配上限_kg": number; 说明?: string }[]
  "皮重凭据": string | null
  "量差": string | null
  "适用量差": string | null
  "量差处理": string | null
  "可调配重量": string | null
  "已领用重量": string | null
  "补核新增可领空间_kg"?: number | null
}

export type EligibilityInfo = {
  ok: boolean
  message: string
  entry_id?: number
  "配方员"?: string | null
  "申请领料量_kg"?: number | null
  "已扣量_kg"?: number | null
  "待领量_kg"?: number | null
  "可调配上限_kg"?: number | null
  "可调配余量_kg"?: number | null
  "缺口_kg"?: number | null
  "登记时可调配上限_kg"?: number | null
  "登记时余量_kg"?: number | null
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
