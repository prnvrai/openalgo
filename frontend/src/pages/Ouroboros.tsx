import { useEffect, useState } from 'react'
import { BarChart3, Compass, Database, FlaskConical, LineChart, Lock, ShieldCheck } from 'lucide-react'
import {
  fetchIndexSheet,
  fetchLiveQuantSummary,
  fetchOptionsCoverage,
  fetchOverview,
  queryOptionsBars,
  runPortfolioOptimize,
  runQuantTearsheet,
  runSkipReport,
  runWorkbenchEvaluate,
  type IndexSheetRow,
  type LiveQuantSummary,
  type OptionsCoverageItem,
  type OuroborosOverview,
  type PortfolioOptimizeResult,
  type QuantTearsheetResult,
  type SkipReportResult,
  type WorkbenchResult,
} from '@/api/ouroboros'
import { SkipFilterBenefit } from '@/components/ouroboros/SkipFilterBenefit'
import { StrategyCard } from '@/components/ouroboros/StrategyCard'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  cardModeFromAppMode,
  FLAGSHIP_STRATEGY_CARDS,
  strategyCardStatus,
  todayIstDate,
} from '@/lib/ouroboros/strategyCards'
import { useThemeStore } from '@/stores/themeStore'

type TabKey = 'overview' | 'index-sheet' | 'workbench' | 'options-lab' | 'quant-lab'

const TABS: { key: TabKey; label: string; icon: typeof Compass }[] = [
  { key: 'overview', label: 'Data Lake & Trust', icon: Database },
  { key: 'index-sheet', label: 'Index Sheet & Regime', icon: LineChart },
  { key: 'workbench', label: 'Research Workbench', icon: ShieldCheck },
  { key: 'options-lab', label: '1-Min Options Lab', icon: FlaskConical },
  { key: 'quant-lab', label: 'Portfolio & Quant Lab', icon: BarChart3 },
]

function SparkSvg({ values, stroke }: { values: number[]; stroke: string }) {
  if (values.length < 2) return null
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const w = 360
  const h = 90
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * w
      const y = h - ((v - min) / span) * (h - 10) - 5
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-24 overflow-visible">
      <polyline fill="none" stroke={stroke} strokeWidth="2" points={pts} />
    </svg>
  )
}

export default function Ouroboros() {
  const [tab, setTab] = useState<TabKey>('overview')
  const [overview, setOverview] = useState<OuroborosOverview | null>(null)
  const [symbol, setSymbol] = useState('NIFTY')
  const [sheetRows, setSheetRows] = useState<IndexSheetRow[]>([])
  const [totalDays, setTotalDays] = useState(0)
  const [hvMax, setHvMax] = useState('1.0')
  const [rocMin, setRocMin] = useState('0.0')
  const [horizon, setHorizon] = useState('5')
  const [numTests, setNumTests] = useState('1')
  const [wbResult, setWbResult] = useState<WorkbenchResult | null>(null)
  const [coverage, setCoverage] = useState<OptionsCoverageItem[]>([])
  const [bars, setBars] = useState<Record<string, unknown>[]>([])
  const [barsFile, setBarsFile] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [maxTotalLots, setMaxTotalLots] = useState('8')
  const [tearsheet, setTearsheet] = useState<QuantTearsheetResult | null>(null)
  const [portfolioOpt, setPortfolioOpt] = useState<PortfolioOptimizeResult | null>(null)
  const [skipReport, setSkipReport] = useState<SkipReportResult | null>(null)
  const [paperSummary, setPaperSummary] = useState<LiveQuantSummary | null>(null)
  const appMode = useThemeStore((state) => state.appMode)

  useEffect(() => {
    let active = true
    fetchLiveQuantSummary()
      .then((data) => {
        if (active) setPaperSummary(data)
      })
      .catch(() => {
        // Paper figures are optional: cards fall back to "Waiting for paper run".
      })
    return () => {
      active = false
    }
  }, [])

  const cardMode = cardModeFromAppMode(appMode)
  const todayPaperPnl = paperSummary?.has_live_data
    ? (paperSummary.tearsheet?.charts.equity_curve.find(
        (point) => point.date === todayIstDate(),
      )?.pnl ?? null)
    : null
  const livePaperSkip =
    paperSummary?.has_live_data && paperSummary.skip_stats
      ? {
          daysSkipped: paperSummary.skip_stats.skipped_trades,
          pnlSavedRs: paperSummary.skip_stats.skip_pnl_saved_rs,
        }
      : null

  useEffect(() => {
    let active = true
    setError(null)
    if (tab === 'overview' && !overview) {
      setLoading(true)
      fetchOverview()
        .then((d) => active && setOverview(d))
        .catch((e) => active && setError(String(e)))
        .finally(() => active && setLoading(false))
    } else if (tab === 'index-sheet') {
      setLoading(true)
      fetchIndexSheet(symbol, 60)
        .then((d) => {
          if (!active) return
          setSheetRows(d.rows)
          setTotalDays(d.total_days)
        })
        .catch((e) => active && setError(String(e)))
        .finally(() => active && setLoading(false))
    } else if (tab === 'options-lab' && coverage.length === 0) {
      setLoading(true)
      fetchOptionsCoverage()
        .then((d) => active && setCoverage(d.datasets))
        .catch((e) => active && setError(String(e)))
        .finally(() => active && setLoading(false))
    } else if (tab === 'quant-lab' && !tearsheet && !portfolioOpt) {
      setLoading(true)
      fetchLiveQuantSummary()
        .then((d) => {
          if (!active) return
          if (d.tearsheet) setTearsheet(d.tearsheet)
          if (d.portfolio_opt) setPortfolioOpt(d.portfolio_opt)
          if (d.skip_stats) setSkipReport(d.skip_stats)
        })
        .catch((e) => active && setError(String(e)))
        .finally(() => active && setLoading(false))
    }
    return () => {
      active = false
    }
  }, [tab, symbol, overview, coverage.length])

  const handleEvaluate = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await runWorkbenchEvaluate({
        symbol,
        hv_ratio_max: Number(hvMax) || 1.0,
        roc_min: Number(rocMin) || 0.0,
        horizon_days: Number(horizon) || 5,
        num_tests: Number(numTests) || 1,
      })
      setWbResult(res)
    } catch (e) {
      setError(String(e))
    } finally {
      setLoading(false)
    }
  }

  const handleQueryBars = async (item: OptionsCoverageItem) => {
    setLoading(true)
    setError(null)
    try {
      const res = await queryOptionsBars({
        dataset: item.dataset,
        exchange: item.exchange,
        underlying: item.underlying,
        limit: 50,
      })
      setBarsFile(res.file ?? null)
      setBars(res.rows)
    } catch (e) {
      setError(String(e))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="py-6 space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Compass className="h-6 w-6 text-primary" />
            Ouroboros Research Engine
          </h1>
          <p className="text-muted-foreground mt-1">
            Unified Parquet data lake, Index Sheet, validation gates, and 1-min options lab
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-sm text-muted-foreground" htmlFor="ouro-symbol">
            Index:
          </label>
          <select
            id="ouro-symbol"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            className="h-9 rounded-md border border-border bg-card px-3 text-sm text-foreground"
          >
            <option value="NIFTY">NIFTY</option>
            <option value="BANKNIFTY">BANKNIFTY</option>
            <option value="SENSEX">SENSEX</option>
            <option value="FINNIFTY">FINNIFTY</option>
          </select>
        </div>
      </div>

      <section aria-labelledby="strategy-cards-heading" className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div className="space-y-1">
            <h2 id="strategy-cards-heading" className="text-lg font-semibold">
              Strategy Cards
            </h2>
            <p className="text-sm text-text-2">
              Paper-safe status for the locked flagship and its benchmark. Read-only: no order can
              be placed from these cards.
            </p>
          </div>
          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-text-2">
            <Lock className="size-3.5" aria-hidden="true" />
            Paper / Analyzer only
          </span>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {FLAGSHIP_STRATEGY_CARDS.map((config) => {
            const cardPnl = config.kind === 'primary' ? todayPaperPnl : null
            return (
              <StrategyCard
                key={config.id}
                config={config}
                mode={cardMode}
                status={strategyCardStatus(cardMode, cardPnl)}
                todayPnlRs={cardPnl}
                openLegs={null}
                cushionUsedPct={null}
              />
            )
          })}
        </div>

        <SkipFilterBenefit livePaper={livePaperSkip} />
      </section>

      <div className="flex flex-wrap gap-2 border-b border-border pb-3">
        {TABS.map(({ key, label, icon: Icon }) => (
          <Button
            key={key}
            variant={tab === key ? 'default' : 'outline'}
            size="sm"
            onClick={() => setTab(key)}
            className="gap-2"
          >
            <Icon className="h-4 w-4" />
            {label}
          </Button>
        ))}
      </div>

      {error && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {error}
        </div>
      )}

      {tab === 'overview' && overview && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Verified Lake</CardTitle>
              <CardDescription className="truncate">{overview.lake.path}</CardDescription>
            </CardHeader>
            <CardContent className="text-sm space-y-1">
              {Object.entries(overview.lake.parquet_files).map(([seg, count]) => (
                <div key={seg} className="flex justify-between">
                  <span className="text-muted-foreground capitalize">{seg}</span>
                  <span className="font-mono font-medium">{count} files</span>
                </div>
              ))}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Track A (P1 / TA6)</CardTitle>
              <CardDescription>{overview.tracka.parquet_files} parquet files</CardDescription>
            </CardHeader>
            <CardContent className="text-sm space-y-1">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Manifest</span>
                <span className="font-mono">{overview.tracka.manifest.total}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">OK / No-data</span>
                <span className="font-mono">
                  {overview.tracka.manifest.ok} / {overview.tracka.manifest.no_data}
                </span>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Track A (MCX Isolated)</CardTitle>
              <CardDescription>
                {overview.mcx.parquet_files} parquet files (gate: unverified)
              </CardDescription>
            </CardHeader>
            <CardContent className="text-sm space-y-1">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Manifest</span>
                <span className="font-mono">{overview.mcx.manifest.total}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">OK / No-data</span>
                <span className="font-mono">
                  {overview.mcx.manifest.ok} / {overview.mcx.manifest.no_data}
                </span>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">BSE Equity Bhavcopy</CardTitle>
              <CardDescription>2007-01-02 to 2024-07-05</CardDescription>
            </CardHeader>
            <CardContent className="text-sm space-y-1">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Total days</span>
                <span className="font-mono">{overview.bse_bhavcopy.total}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">OK / Errors</span>
                <span className="font-mono">
                  {overview.bse_bhavcopy.ok} / {overview.bse_bhavcopy.errors}
                </span>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {tab === 'index-sheet' && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">
              {symbol} Index Sheet ({totalDays} total trading days)
            </CardTitle>
            <CardDescription>
              EOD OHLC, ROC(20), HV20/HV250 volatility ratio, and 20-day range position
            </CardDescription>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-muted-foreground">
                  <th className="py-2 pr-3">Date</th>
                  <th className="py-2 pr-3">Close</th>
                  <th className="py-2 pr-3">ROC(20)%</th>
                  <th className="py-2 pr-3">HV20</th>
                  <th className="py-2 pr-3">HV250</th>
                  <th className="py-2 pr-3">HV Ratio</th>
                  <th className="py-2 pr-3">20d Pos%</th>
                  <th className="py-2">Regime</th>
                </tr>
              </thead>
              <tbody>
                {sheetRows.map((r) => (
                  <tr key={r.date} className="border-b border-border/50 font-mono text-xs">
                    <td className="py-1.5 pr-3">{r.date}</td>
                    <td className="py-1.5 pr-3">{r.close}</td>
                    <td className="py-1.5 pr-3">{r.roc_20 ?? '—'}</td>
                    <td className="py-1.5 pr-3">{r.hv_20 ?? '—'}</td>
                    <td className="py-1.5 pr-3">{r.hv_250 ?? '—'}</td>
                    <td className="py-1.5 pr-3">{r.hv_ratio ?? '—'}</td>
                    <td className="py-1.5 pr-3">{r.range_20_pos ?? '—'}</td>
                    <td className="py-1.5 font-sans">{r.regime}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}

      {tab === 'workbench' && (
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Validation-Gate Pattern Evaluator</CardTitle>
              <CardDescription>
                Requires Sample Gate (N &ge; 25), Validation Gate (1/p &ge; 20 &times; tests), and
                Year Consistency (&ge; 60% positive years).
              </CardDescription>
            </CardHeader>
            <CardContent className="grid grid-cols-2 md:grid-cols-5 gap-3 items-end">
              <div>
                <label className="text-xs text-muted-foreground">Max HV20/HV250</label>
                <input
                  value={hvMax}
                  onChange={(e) => setHvMax(e.target.value)}
                  className="mt-1 w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
                />
              </div>
              <div>
                <label className="text-xs text-muted-foreground">Min ROC(20)%</label>
                <input
                  value={rocMin}
                  onChange={(e) => setRocMin(e.target.value)}
                  className="mt-1 w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
                />
              </div>
              <div>
                <label className="text-xs text-muted-foreground">Horizon (days)</label>
                <input
                  value={horizon}
                  onChange={(e) => setHorizon(e.target.value)}
                  className="mt-1 w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
                />
              </div>
              <div>
                <label className="text-xs text-muted-foreground">Tests run (Bonferroni)</label>
                <input
                  value={numTests}
                  onChange={(e) => setNumTests(e.target.value)}
                  className="mt-1 w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
                />
              </div>
              <Button onClick={handleEvaluate} disabled={loading}>
                {loading ? 'Evaluating...' : 'Run Gate Check'}
              </Button>
            </CardContent>
          </Card>

          {wbResult && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base flex items-center justify-between">
                  <span>Verdict: {wbResult.verdict}</span>
                  <span className="font-mono text-sm text-muted-foreground">N = {wbResult.n}</span>
                </CardTitle>
              </CardHeader>
              <CardContent className="text-sm space-y-2">
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3 font-mono">
                  <div>Mean: {wbResult.mean_return_pct ?? '—'}%</div>
                  <div>Win rate: {wbResult.win_rate_pct ?? '—'}%</div>
                  <div>t-stat: {wbResult.t_stat ?? '—'}</div>
                  <div>Positive yrs: {wbResult.positive_years ?? '—'}</div>
                </div>
                {wbResult.reasons && wbResult.reasons.length > 0 && (
                  <div className="text-xs text-muted-foreground">
                    Gate notes: {wbResult.reasons.join(' | ')}
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      )}

      {tab === 'options-lab' && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {coverage.map((item) => (
              <Card key={`${item.dataset}-${item.exchange}-${item.underlying}`}>
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">
                    {item.exchange}:{item.underlying} ({item.dataset})
                  </CardTitle>
                  <CardDescription>{item.files} parquet files</CardDescription>
                </CardHeader>
                <CardContent>
                  <Button size="sm" variant="outline" onClick={() => handleQueryBars(item)}>
                    Inspect Latest Bars
                  </Button>
                </CardContent>
              </Card>
            ))}
          </div>

          {barsFile && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Sample 1-Min Bars: {barsFile}</CardTitle>
              </CardHeader>
              <CardContent className="overflow-x-auto">
                <table className="w-full text-xs font-mono">
                  <thead>
                    <tr className="border-b border-border text-left text-muted-foreground">
                      <th className="py-1.5 pr-3">Symbol</th>
                      <th className="py-1.5 pr-3">Date</th>
                      <th className="py-1.5 pr-3">Close</th>
                      <th className="py-1.5 pr-3">Vol</th>
                      <th className="py-1.5">OI</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bars.slice(0, 20).map((b, i) => (
                      <tr key={i} className="border-b border-border/40">
                        <td className="py-1 pr-3">{String(b.symbol ?? '')}</td>
                        <td className="py-1 pr-3">{String(b.trading_date ?? '')}</td>
                        <td className="py-1 pr-3">{String(b.close ?? '')}</td>
                        <td className="py-1 pr-3">{String(b.volume ?? '')}</td>
                        <td className="py-1">{String(b.open_interest ?? '')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}
        </div>
      )}

      {tab === 'quant-lab' && (
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Portfolio Optimizer, Skip-Filter Attribution & Quant Tearsheet</CardTitle>
              <CardDescription>
                Analyze strategy correlations, optimal lot multipliers, skip vs non-skip PnL saved, and equity/drawdown curves.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap items-end gap-3">
              <div>
                <label className="block text-xs text-muted-foreground mb-1">Max Total Lots</label>
                <input
                  value={maxTotalLots}
                  onChange={(e) => setMaxTotalLots(e.target.value)}
                  className="h-9 w-28 rounded-md border border-border bg-background px-2.5 text-sm"
                />
              </div>
              <Button
                size="sm"
                disabled={loading}
                onClick={async () => {
                  setLoading(true)
                  setError(null)
                  try {
                    const samplePnls: Record<string, Record<string, number>> = {
                      straddle: { '2026-12-01': 1200, '2026-12-02': -400, '2026-12-03': 950, '2026-12-04': 700, '2026-12-05': -250 },
                      trend_breakout: { '2026-12-01': -200, '2026-12-02': 1400, '2026-12-03': 300, '2026-12-04': -100, '2026-12-05': 1100 },
                      iron_condor: { '2026-12-01': 650, '2026-12-02': 450, '2026-12-03': -300, '2026-12-04': 550, '2026-12-05': 400 },
                    }
                    const [ts, opt, sk] = await Promise.all([
                      runQuantTearsheet({ daily_pnls: samplePnls.straddle, initial_capital_rs: 500000 }),
                      runPortfolioOptimize({
                        daily_pnl_by_strategy: samplePnls,
                        max_total_lots: Number(maxTotalLots) || 8,
                        max_lots_per_strategy: 4,
                      }),
                      runSkipReport({
                        taken: [{ trading_date: '2026-12-17', strategy: 'straddle', symbol: 'NIFTY', net_pnl_rs: 1200, charges_rs: 90 }],
                        skipped: [
                          { trading_date: '2026-12-17', strategy: 'straddle', symbol: 'NIFTY', skip_reason: 'wide_spread', hypothetical_net_pnl_rs: -950, est_charges_rs: 85, orders_saved: 2 },
                          { trading_date: '2026-12-17', strategy: 'straddle', symbol: 'NIFTY', skip_reason: 'regime_chop', hypothetical_net_pnl_rs: -350, est_charges_rs: 85, orders_saved: 2 },
                        ],
                      }),
                    ])
                    setTearsheet(ts)
                    setPortfolioOpt(opt)
                    setSkipReport(sk)
                  } catch (e) {
                    setError(String(e))
                  } finally {
                    setLoading(false)
                  }
                }}
              >
                Run Portfolio & Quant Analysis
              </Button>
            </CardContent>
          </Card>

          {tearsheet && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm">Equity Curve</CardTitle>
                  <CardDescription>
                    Sharpe: {String(tearsheet.metrics.sharpe ?? '—')} | Sortino: {String(tearsheet.metrics.sortino ?? '—')} | Max DD: Rs {String(tearsheet.metrics.max_drawdown_rs ?? '—')}
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <SparkSvg values={tearsheet.charts.equity_curve.map((p) => p.equity)} stroke="#22c55e" />
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm">Drawdown Curve (%)</CardTitle>
                  <CardDescription>
                    Calmar: {String(tearsheet.metrics.calmar ?? '—')} | Omega: {String(tearsheet.metrics.omega_ratio ?? '—')} | Ulcer: {String(tearsheet.metrics.ulcer_index ?? '—')}
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <SparkSvg values={tearsheet.charts.drawdown_curve.map((p) => p.dd_pct)} stroke="#ef4444" />
                </CardContent>
              </Card>
            </div>
          )}

          {portfolioOpt && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Recommended Lot Multipliers & Correlation</CardTitle>
                <CardDescription>
                  Portfolio Sharpe: {portfolioOpt.portfolio_sharpe} | Expected Daily PnL: Rs {portfolioOpt.expected_daily_pnl_rs} | Daily Vol: Rs {portfolioOpt.portfolio_daily_vol_rs}
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-xs font-mono">
                <div className="flex flex-wrap gap-3">
                  {Object.entries(portfolioOpt.multipliers).map(([k, v]) => (
                    <div key={k} className="rounded border border-border px-3 py-1.5">
                      {k}: <span className="font-semibold text-foreground">{v} lots</span>
                    </div>
                  ))}
                </div>
                {portfolioOpt.correlation.high_overlap_pairs.length > 0 && (
                  <div className="text-amber-500">
                    High overlap pairs: {portfolioOpt.correlation.high_overlap_pairs.map((p) => `${p.a} vs ${p.b} (${p.corr})`).join(', ')}
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {skipReport && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Skip vs Non-Skip Attribution</CardTitle>
                <CardDescription>
                  Taken Net: Rs {skipReport.taken_net_pnl_rs} | Without Skips: Rs {skipReport.non_skip_pnl_rs} | Skip PnL Saved: Rs {skipReport.skip_pnl_saved_rs} ({skipReport.orders_saved} orders saved, Rs {skipReport.charges_saved_rs} charges saved)
                </CardDescription>
              </CardHeader>
              <CardContent className="text-xs font-mono space-y-1">
                {Object.entries(skipReport.by_reason).map(([reason, stats]) => (
                  <div key={reason}>
                    {reason}: skipped={stats.skipped}, orders_saved={stats.orders_saved}, pnl_saved=Rs {stats.pnl_saved_rs}
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  )
}
