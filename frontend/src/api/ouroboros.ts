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

export interface QuantTearsheetResult {
  metrics: Record<string, number | null>
  charts: {
    equity_curve: { date: string; equity: number; pnl: number }[]
    drawdown_curve: { date: string; dd_rs: number; dd_pct: number }[]
    rolling_sharpe_20d: { date: string; sharpe: number }[]
    monthly_heatmap: Record<string, Record<string, number>>
  }
}

export interface PortfolioOptimizeResult {
  multipliers: Record<string, number>
  expected_daily_pnl_rs: number
  portfolio_daily_vol_rs: number
  portfolio_sharpe: number
  correlation: {
    strategies: string[]
    matrix: Record<string, Record<string, number>>
    high_overlap_pairs: { a: string; b: string; corr: number }[]
  }
}

export interface SkipReportResult {
  taken_trades: number
  skipped_trades: number
  orders_saved: number
  charges_saved_rs: number
  taken_net_pnl_rs: number
  non_skip_pnl_rs: number
  skip_pnl_saved_rs: number
  by_reason: Record<string, { skipped: number; orders_saved: number; pnl_saved_rs: number; charges_saved_rs: number }>
}

export async function runQuantTearsheet(payload: {
  daily_pnls: Record<string, number> | number[]
  initial_capital_rs?: number
}): Promise<QuantTearsheetResult> {
  const res = await webClient.post<{ status: string; data: QuantTearsheetResult }>(
    '/api/ouroboros/quant/tearsheet',
    payload,
  )
  return res.data.data
}

export async function runPortfolioOptimize(payload: {
  daily_pnl_by_strategy: Record<string, Record<string, number> | number[]>
  max_total_lots?: number
  max_lots_per_strategy?: number
  min_lots_per_strategy?: number
  target_daily_vol_rs?: number
}): Promise<PortfolioOptimizeResult> {
  const res = await webClient.post<{ status: string; data: PortfolioOptimizeResult }>(
    '/api/ouroboros/quant/portfolio-optimize',
    payload,
  )
  return res.data.data
}

export async function runSkipReport(payload: {
  taken?: Record<string, unknown>[]
  skipped?: Record<string, unknown>[]
  trading_date?: string
}): Promise<SkipReportResult> {
  const res = await webClient.post<{ status: string; data: SkipReportResult }>(
    '/api/ouroboros/quant/skip-report',
    payload,
  )
  return res.data.data
}

export async function fetchLiveQuantSummary(): Promise<{
  has_live_data: boolean
  ops_dir: string
  tearsheet: QuantTearsheetResult | null
  portfolio_opt: PortfolioOptimizeResult | null
  skip_stats: SkipReportResult | null
}> {
  const res = await webClient.get<{
    status: string
    data: {
      has_live_data: boolean
      ops_dir: string
      tearsheet: QuantTearsheetResult | null
      portfolio_opt: PortfolioOptimizeResult | null
      skip_stats: SkipReportResult | null
    }
  }>('/api/ouroboros/quant/live-summary')
  return res.data.data
}
