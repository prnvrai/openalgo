import { webClient } from './client'

export interface OuroborosOverview {
  lake: { path: string; exists: boolean; parquet_files: Record<string, number> }
  tracka: {
    path: string
    parquet_files: number
    manifest: { exists: boolean; total: number; ok: number; no_data: number; errors: number }
  }
  mcx: {
    path: string
    parquet_files: number
    manifest: { exists: boolean; total: number; ok: number; no_data: number; errors: number }
    verified: boolean
  }
  bse_bhavcopy: { exists: boolean; total: number; ok: number; no_data: number; errors: number }
}

export interface IndexSheetRow {
  date: string
  open: number
  high: number
  low: number
  close: number
  roc_20: number | null
  hv_20: number | null
  hv_250: number | null
  hv_ratio: number | null
  range_20_pos: number | null
  regime: string
}

export interface WorkbenchResult {
  symbol?: string
  verdict: 'PASS' | 'STAND_ASIDE'
  reasons?: string[]
  reason?: string
  n: number
  horizon_days?: number
  mean_return_pct?: number
  win_rate_pct?: number
  t_stat?: number
  p_value?: number
  sample_gate?: boolean
  validation_gate?: boolean
  loyo_gate?: boolean
  positive_years?: string
}

export interface OptionsCoverageItem {
  dataset: string
  exchange: string
  underlying: string
  files: number
  sample_file: string
}

export async function fetchOverview(): Promise<OuroborosOverview> {
  const res = await webClient.get<{ status: string; data: OuroborosOverview }>('/api/ouroboros/overview')
  return res.data.data
}

export async function fetchIndexSheet(symbol: string, limit = 60): Promise<{ symbol: string; rows: IndexSheetRow[]; total_days: number }> {
  const res = await webClient.get<{ status: string; data: { symbol: string; rows: IndexSheetRow[]; total_days: number } }>(
    `/api/ouroboros/index-sheet?symbol=${encodeURIComponent(symbol)}&limit=${limit}`,
  )
  return res.data.data
}

export async function runWorkbenchEvaluate(payload: {
  symbol: string
  hv_ratio_max: number
  roc_min: number
  horizon_days: number
  num_tests: number
}): Promise<WorkbenchResult> {
  const res = await webClient.post<{ status: string; data: WorkbenchResult }>(
    '/api/ouroboros/workbench/evaluate',
    payload,
  )
  return res.data.data
}

export async function fetchOptionsCoverage(): Promise<{ datasets: OptionsCoverageItem[] }> {
  const res = await webClient.get<{ status: string; data: { datasets: OptionsCoverageItem[] } }>(
    '/api/ouroboros/options-lab/coverage',
  )
  return res.data.data
}

export async function queryOptionsBars(payload: {
  dataset: string
  exchange: string
  underlying: string
  limit?: number
}): Promise<{ file?: string; rows: Record<string, unknown>[]; error?: string }> {
  const res = await webClient.post<{ status: string; data: { file?: string; rows: Record<string, unknown>[]; error?: string } }>(
    '/api/ouroboros/options-lab/query',
    payload,
  )
  return res.data.data
}
