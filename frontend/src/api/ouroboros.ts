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

export interface DmaBreadthPoint {
  date: string
  stocks_tracked: number
  pct_above_20dma: number | null
  pct_above_50dma: number | null
  pct_above_100dma: number | null
  pct_above_200dma: number | null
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
  dma_breadth?: {
    has_data: boolean
    current: DmaBreadthPoint | null
    history: DmaBreadthPoint[]
  }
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

export interface GexStrikeRow {
  strike: number
  ce_close: number
  pe_close: number
  ce_oi: number
  pe_oi: number
  ce_chg_oi: number
  pe_chg_oi: number
  ce_vol: number
  pe_vol: number
  ce_iv: number | null
  pe_iv: number | null
  ce_delta: number | null
  pe_delta: number | null
  ce_gamma: number | null
  pe_gamma: number | null
  ce_gex_cr: number
  pe_gex_cr: number
  net_gex_cr: number
}

export interface GexSnapshotResponse {
  has_data: boolean
  source: string
  message?: string
  underlying?: string
  trading_date?: string
  expiry_date?: string
  dte?: number
  spot?: number
  lot_size?: number
  available_expiries: string[]
  summary?: {
    atm_strike: number
    atm_iv: number | null
    skew_25d: number | null
    pe_25d_iv: number | null
    ce_25d_iv: number | null
    pcr_oi: number | null
    total_ce_oi: number
    total_pe_oi: number
    total_net_gex_cr: number
    gamma_regime: string
    gamma_flip: number | null
    max_pain: number | null
    call_wall: number | null
    put_wall: number | null
  }
  strikes: GexStrikeRow[]
}

export interface PayoffLegInput {
  action: 'BUY' | 'SELL'
  option_type: 'CE' | 'PE'
  strike: number
  lots: number
  premium: number
  iv: number
}

export interface PayoffAnalysisResponse {
  error?: string
  spot: number
  expiry_days: number
  lot_size: number
  net_credit_rs: number
  max_profit_rs: number | null
  max_loss_rs: number | null
  unlimited_profit: boolean
  unlimited_loss: boolean
  breakevens: number[]
  pop_pct: number
  risk_reward: number | null
  greeks: {
    delta: number
    gamma: number
    theta_per_day_rs: number
    vega_per_1pct_rs: number
  }
  combined_sl_monitor: {
    combined_sl_rs: number | null
    combined_target_rs: number | null
    sl_pct_of_credit: number | null
    status: string
  }
  payoff_curve: { price: number; pnl: number }[]
}

export interface StrategyTemplatePlan {
  template_id: string
  name: string
  dry_run: boolean
  safety_note: string
  atm_strike: number
  legs: {
    seq: number
    priority: number
    role: string
    action: string
    option_type: string
    strike: number
    lots: number
    qty: number
  }[]
}

export interface StockMockMetaItem {
  symbol: string
  expiries_count: number
  min_expiry: string
  max_expiry: string
  default_lot_size: number
  strike_step: number
}

export interface StockMockLegInput {
  action: 'BUY' | 'SELL'
  option_type: 'CE' | 'PE'
  strike_mode?: 'offset' | 'closest_premium' | 'straddle_width' | 'dte_pct_wing'
  strike_offset: number
  target_premium?: number | null
  straddle_width_mult?: number | null
  wing_base_pct?: number | null
  wing_dte_step_pct?: number | null
  wing_cap_pct?: number | null
  lots: number
  sl_pct: number | null
  tgt_pct: number | null
  trail_mode?: 'NONE' | 'PCT' | 'PTS'
  trail_pct?: number | null
  trail_pts?: number | null
}

export interface StockMockHeatmapCell {
  entry_time: string
  sl_pct: number
  days: number
  net_pnl_rs: number
  win_rate_pct: number
  max_drawdown_rs: number
  return_to_dd: number | null
  sharpe: number
}

export interface StockMockHeatmapResponse {
  has_data: boolean
  error?: string
  entry_times?: string[]
  sl_pcts?: number[]
  sessions_loaded?: number
  rows: { entry_time: string; cells: StockMockHeatmapCell[] }[]
}

export interface StockMockSaveResponse {
  saved: boolean
  error?: string
  strategy_id?: string
  score?: number
  verdict?: string
  experiments_file?: string
}

export interface StockMockTradeRow {
  date: string
  weekday: string
  expiry: string
  dte: number
  atm: number
  gross_pnl_rs: number
  charges_rs: number
  net_pnl_rs: number
  legs: {
    action: string
    option_type: string
    strike: number
    lots: number
    entry_px: number
    exit_px: number
    exit_time: string
    reason: string
    pnl_rs: number
  }[]
}

export interface StockMockResponse {
  has_data: boolean
  source?: string
  error?: string
  skipped_by_regime?: number
  params?: Record<string, unknown>
  summary: {
    total_days: number
    win_days?: number
    loss_days?: number
    win_rate_pct?: number
    net_pnl_rs?: number
    total_charges_rs?: number
    expectancy_rs?: number
    avg_win_rs?: number
    avg_loss_rs?: number
    max_profit_rs?: number
    max_loss_rs?: number
    max_drawdown_rs?: number
    return_to_dd?: number | null
    profit_factor?: number
    sharpe?: number
    max_win_streak?: number
    max_loss_streak?: number
    day_of_week?: { day: string; days: number; total_pnl_rs: number; avg_pnl_rs: number; win_rate_pct: number }[]
    monthly_pnl?: { month: string; pnl_rs: number }[]
    equity_curve?: { date: string; equity_rs: number; pnl_rs: number; dd_rs: number }[]
  }
  trades: StockMockTradeRow[]
}

export async function fetchGexSnapshot(underlying = 'NIFTY', expiry?: string): Promise<GexSnapshotResponse> {
  const q = new URLSearchParams({ underlying })
  if (expiry) q.set('expiry', expiry)
  const res = await webClient.get<{ status: string; data: GexSnapshotResponse }>(`/api/ouroboros/options/gex?${q.toString()}`)
  return res.data.data
}

export async function runPayoffAnalysis(payload: {
  spot: number
  expiry_days: number
  legs: PayoffLegInput[]
  combined_sl_rs?: number | null
  combined_target_rs?: number | null
  lot_size?: number
}): Promise<PayoffAnalysisResponse> {
  const res = await webClient.post<{ status: string; data: PayoffAnalysisResponse }>('/api/ouroboros/options/payoff', payload)
  return res.data.data
}

export async function fetchTemplatePlan(templateId: string, spot: number, step = 50, lots = 1, lotSize = 75): Promise<StrategyTemplatePlan> {
  const q = new URLSearchParams({ template_id: templateId, spot: String(spot), step: String(step), lots: String(lots), lot_size: String(lotSize) })
  const res = await webClient.get<{ status: string; data: StrategyTemplatePlan }>(`/api/ouroboros/options/templates?${q.toString()}`)
  return res.data.data
}

export async function fetchStockMockMeta(): Promise<{ has_data: boolean; underlyings: StockMockMetaItem[] }> {
  const res = await webClient.get<{ status: string; data: { has_data: boolean; underlyings: StockMockMetaItem[] } }>('/api/ouroboros/options/stockmock/meta')
  return res.data.data
}

export async function runStockMockBacktest(payload: {
  underlying: string
  start_date: string
  end_date: string
  entry_time: string
  exit_time: string
  backtest_mode?: 'intraday' | 'positional'
  legs: StockMockLegInput[]
  weekdays?: string[]
  expiry_only?: boolean
  min_dte?: number | null
  max_dte?: number | null
  strike_round_to?: number | null
  ema_period?: number | null
  ema_condition?: 'OFF' | 'ABOVE' | 'BELOW'
  vix_min?: number | null
  vix_max?: number | null
  mmi_zones?: string[]
  move_sl_to_cost?: boolean
  reentry_mode?: 'NONE' | 'RE_COST' | 'RE_ASAP'
  max_reentries?: number
  wt_pct?: number | null
  wt_dir?: 'UP' | 'DOWN'
  orb_end_time?: string | null
  orb_dir?: 'NONE' | 'HIGH' | 'LOW'
  combined_sl_rs?: number | null
  combined_target_rs?: number | null
  combined_sl_pct?: number | null
  use_historical_lot_size?: boolean
  port_trail_mode?: 'RS' | 'PCT'
  port_trail_trigger_rs?: number | null
  port_trail_step_rs?: number | null
  port_trail_trigger_pct?: number | null
  port_trail_floor_pct?: number | null
  slippage_pct?: number
  charges_per_leg_rs?: number
  lot_size?: number
}): Promise<StockMockResponse> {
  const res = await webClient.post<{ status: string; data: StockMockResponse }>('/api/ouroboros/options/stockmock', payload)
  return res.data.data
}

export async function runStockMockHeatmap(payload: Record<string, unknown>): Promise<StockMockHeatmapResponse> {
  const res = await webClient.post<{ status: string; data: StockMockHeatmapResponse }>('/api/ouroboros/options/stockmock/heatmap', payload)
  return res.data.data
}

export async function saveStockMockRun(payload: {
  title: string
  backtest_result: StockMockResponse
  initial_capital_rs?: number
  num_tests?: number
}): Promise<StockMockSaveResponse> {
  const res = await webClient.post<{ status: string; data: StockMockSaveResponse }>('/api/ouroboros/options/stockmock/save', payload)
  return res.data.data
}
