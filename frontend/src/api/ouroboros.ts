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

export interface PortfolioLabResponse {
  has_data: boolean
  has_pnl: boolean
  has_skip: boolean
  source: string
  log_dir: string
  skip_log_path: string
  pnl_log_path: string
  tearsheet: QuantTearsheetResult | null
  portfolio_opt: PortfolioOptimizeResult | null
  skip_report: SkipReportResult | null
}

export async function fetchPortfolioLab(params: {
  max_total_lots?: number
  max_lots_per_strategy?: number
  initial_capital_rs?: number
  trading_date?: string
} = {}): Promise<PortfolioLabResponse> {
  const qs = new URLSearchParams()
  if (params.max_total_lots != null) qs.set('max_total_lots', String(params.max_total_lots))
  if (params.max_lots_per_strategy != null) qs.set('max_lots_per_strategy', String(params.max_lots_per_strategy))
  if (params.initial_capital_rs != null) qs.set('initial_capital_rs', String(params.initial_capital_rs))
  if (params.trading_date) qs.set('trading_date', params.trading_date)
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  const res = await webClient.get<{ status: string; data: PortfolioLabResponse }>(
    `/api/ouroboros/quant/portfolio-lab${suffix}`,
  )
  return res.data.data
}

export interface CopyTradingStatus {
  algomirror: { url: string; reachable: boolean; http_status?: number; error?: string }
  broadcaster: { ready: boolean; default_dry_run: boolean; idempotency_intents_count: number; module: string }
  safety_note: string
}

export async function fetchCopyTradingStatus(): Promise<CopyTradingStatus> {
  const res = await webClient.get<{ status: string; data: CopyTradingStatus }>(
    '/api/ouroboros/copy-trading/status',
  )
  return res.data.data
}

export interface BacktestMetrics {
  days: number
  total_return_rs: number
  cagr_pct: number
  sharpe: number
  sortino: number
  calmar: number
  omega_ratio: number
  profit_factor: number
  win_rate_pct: number
  payoff_ratio: number
  expectancy_rs: number
  max_drawdown_rs: number
  max_drawdown_pct: number
  longest_dd_days: number
  ulcer_index: number
  tail_ratio: number
  var_95_rs: number
  cvar_95_rs: number
  worst_day_rs: number
}

export interface BacktestExperiment {
  strategy_id: string
  title: string
  created_at: string
  date_range: string
  initial_capital_rs: number
  total_trades: number
  num_tests: number
  charges_rs: number
  skip_pnl_saved_rs: number | null
  score: number
  verdict: 'PROMOTE' | 'REVIEW' | 'REJECT'
  score_breakdown: Record<string, number>
  gates: Record<string, boolean | null>
  full: BacktestMetrics
  is: BacktestMetrics
  oos: BacktestMetrics
  dsr_sharpe: number
  oos_retention_ratio: number
  mc_dd_p95_pct: number
  yearly_pnl_rs: Record<string, number>
  equity_curve: { date: string; equity: number }[]
  params: Record<string, unknown>
  notes: string
}

export interface BacktestsResponse {
  lab_dir: string
  experiments_file: string
  count: number
  experiments: BacktestExperiment[]
}

export async function fetchBacktests(): Promise<BacktestsResponse> {
  const res = await webClient.get<{ status: string; data: BacktestsResponse }>('/api/ouroboros/backtests')
  return res.data.data
}

export interface MarketMoodComponent {
  key: string
  label: string
  description: string
  weight_pct: number
  score: number | null
  zone: string | null
  raw_value: number | null
  raw_unit: string
}

export interface MarketMoodZoneHorizon {
  avg_return_pct: number | null
  win_rate_pct: number | null
  n: number
}

export interface MarketMoodZoneReturn {
  zone: string
  range: string
  color: string
  days: number
  pct_of_time: number
  horizons: Record<'1M' | '3M' | '6M' | '12M', MarketMoodZoneHorizon>
}

export interface MarketMoodHistoryPoint {
  date: string
  mmi: number | null
  nifty: number | null
  vix: number | null
  zone: string | null
}

export interface MarketMoodResponse {
  has_data: boolean
  source: string
  lake_root?: string
  cache_path?: string
  generated_at?: string
  message?: string
  date_range?: { start: string; end: string; sessions: number }
  current?: {
    date: string
    score: number | null
    zone: string | null
    nifty_close: number | null
    vix_close: number | null
    change_1d: number | null
    change_1w: number | null
    change_1m: number | null
  }
  components: MarketMoodComponent[]
  zone_returns: MarketMoodZoneReturn[]
  history: MarketMoodHistoryPoint[]
}

export async function fetchMarketMood(lookbackDays = 756, refresh = false): Promise<MarketMoodResponse> {
  const q = new URLSearchParams({
    lookback_days: String(lookbackDays),
    refresh: refresh ? '1' : '0',
  })
  const res = await webClient.get<{ status: string; data: MarketMoodResponse }>(
    `/api/ouroboros/market-mood?${q.toString()}`,
  )
  return res.data.data
}
