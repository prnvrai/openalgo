import { useEffect, useState } from 'react'
import { Activity, BarChart3, Compass, Database, FlaskConical, Gauge, Library, LineChart, ShieldCheck, Users, Zap } from 'lucide-react'
import GexPayoffTab from '@/components/ouroboros/GexPayoffTab'
import StockMockTab from '@/components/ouroboros/StockMockTab'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  fetchBacktests,
  fetchCopyTradingStatus,
  fetchIndexSheet,
  fetchMarketMood,
  fetchOptionsCoverage,
  fetchOverview,
  fetchPortfolioLab,
  queryOptionsBars,
  runWorkbenchEvaluate,
  type BacktestExperiment,
  type BacktestsResponse,
  type CopyTradingStatus,
  type DmaBreadthPoint,
  type IndexSheetRow,
  type MarketMoodHistoryPoint,
  type MarketMoodResponse,
  type OptionsCoverageItem,
  type OuroborosOverview,
  type PortfolioLabResponse,
  type PortfolioOptimizeResult,
  type QuantTearsheetResult,
  type SkipReportResult,
  type WorkbenchResult,
} from '@/api/ouroboros'

type TabKey = 'overview' | 'mmi' | 'gex-payoff' | 'stockmock' | 'index-sheet' | 'workbench' | 'options-lab' | 'quant-lab' | 'backtests' | 'copy-trading'

const TABS: { key: TabKey; label: string; icon: typeof Compass }[] = [
  { key: 'overview', label: 'Data Lake & Trust', icon: Database },
  { key: 'mmi', label: 'Market Mood', icon: Gauge },
  { key: 'gex-payoff', label: 'GEX & Payoff', icon: Activity },
  { key: 'stockmock', label: 'Options Backtest', icon: Zap },
  { key: 'index-sheet', label: 'Index Sheet & Regime', icon: LineChart },
  { key: 'workbench', label: 'Research Workbench', icon: ShieldCheck },
  { key: 'options-lab', label: '1-Min Options Lab', icon: FlaskConical },
  { key: 'quant-lab', label: 'Portfolio & Quant Lab', icon: BarChart3 },
  { key: 'backtests', label: 'Backtest Library', icon: Library },
  { key: 'copy-trading', label: 'Copy Trading', icon: Users },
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

function mmiZoneColor(score: number | null | undefined): string {
  if (score == null) return '#94a3b8'
  if (score < 20) return '#ef4444'
  if (score < 40) return '#f97316'
  if (score < 60) return '#eab308'
  if (score < 80) return '#84cc16'
  return '#22c55e'
}

function MmiGauge({ score, zone }: { score: number | null; zone: string | null }) {
  const s = score == null ? 50 : Math.max(0, Math.min(100, score))
  const cx = 140
  const cy = 128
  const r = 98
  const pt = (pct: number, radius = r) => {
    const angle = Math.PI - (pct / 100) * Math.PI
    return { x: cx + radius * Math.cos(angle), y: cy - radius * Math.sin(angle) }
  }
  const arc = (startPct: number, endPct: number, color: string) => {
    const p1 = pt(startPct)
    const p2 = pt(endPct)
    return (
      <path
        key={`${startPct}-${endPct}`}
        d={`M ${p1.x.toFixed(1)} ${p1.y.toFixed(1)} A ${r} ${r} 0 0 1 ${p2.x.toFixed(1)} ${p2.y.toFixed(1)}`}
        fill="none"
        stroke={color}
        strokeWidth="18"
        strokeLinecap="butt"
      />
    )
  }
  const needleTip = pt(s, r - 18)
  const zoneCol = mmiZoneColor(score)
  return (
    <div className="flex flex-col items-center">
      <svg viewBox="0 0 280 155" className="w-full max-w-[300px]">
        {arc(0, 20, '#ef4444')}
        {arc(20, 40, '#f97316')}
        {arc(40, 60, '#eab308')}
        {arc(60, 80, '#84cc16')}
        {arc(80, 100, '#22c55e')}
        <line x1={cx} y1={cy} x2={needleTip.x} y2={needleTip.y} stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" />
        <circle cx={cx} cy={cy} r="6" fill="currentColor" />
        <text x="32" y="146" className="fill-muted-foreground text-[10px]">0</text>
        <text x="134" y="18" className="fill-muted-foreground text-[10px]">50</text>
        <text x="236" y="146" className="fill-muted-foreground text-[10px]">100</text>
      </svg>
      <div className="text-4xl font-bold tabular-nums tracking-tight -mt-2" style={{ color: zoneCol }}>
        {score != null ? score.toFixed(1) : '—'}
      </div>
      <div className="text-sm font-semibold mt-0.5" style={{ color: zoneCol }}>
        {zone ?? 'Unavailable'}
      </div>
    </div>
  )
}

function DmaBreadthChart({ points }: { points: DmaBreadthPoint[] }) {
  if (points.length < 2) return null
  const w = 720
  const h = 180
  const padL = 36
  const padR = 16
  const padT = 12
  const padB = 22
  const plotW = w - padL - padR
  const plotH = h - padT - padB
  const xOf = (i: number) => padL + (i / (points.length - 1)) * plotW
  const yOf = (v: number) => padT + (1 - Math.max(0, Math.min(100, v)) / 100) * plotH
  const line = (key: 'pct_above_20dma' | 'pct_above_50dma' | 'pct_above_200dma') =>
    points
      .map((p, i) => (p[key] != null ? `${xOf(i).toFixed(1)},${yOf(p[key] as number).toFixed(1)}` : null))
      .filter(Boolean)
      .join(' ')
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-48 overflow-visible">
      <rect x={padL} y={yOf(100)} width={plotW} height={yOf(80) - yOf(100)} fill="#22c55e" opacity="0.06" />
      <rect x={padL} y={yOf(20)} width={plotW} height={yOf(0) - yOf(20)} fill="#ef4444" opacity="0.06" />
      {[0, 20, 50, 80, 100].map((lvl) => (
        <g key={lvl}>
          <line x1={padL} x2={w - padR} y1={yOf(lvl)} y2={yOf(lvl)} stroke="currentColor" opacity="0.12" strokeDasharray={lvl === 50 ? '4 4' : undefined} />
          <text x={padL - 6} y={yOf(lvl) + 3} textAnchor="end" className="fill-muted-foreground text-[9px]">{lvl}%</text>
        </g>
      ))}
      <polyline fill="none" stroke="#3b82f6" strokeWidth="1.8" points={line('pct_above_200dma')} />
      <polyline fill="none" stroke="#f59e0b" strokeWidth="1.5" opacity="0.85" points={line('pct_above_50dma')} />
      <polyline fill="none" stroke="#22c55e" strokeWidth="1.2" opacity="0.7" points={line('pct_above_20dma')} />
      <text x={padL} y={h - 5} className="fill-muted-foreground text-[9px]">{points[0].date}</text>
      <text x={w - padR} y={h - 5} textAnchor="end" className="fill-muted-foreground text-[9px]">{points[points.length - 1].date}</text>
    </svg>
  )
}

function MmiOverlayChart({ points }: { points: MarketMoodHistoryPoint[] }) {
  const valid = points.filter((p) => p.mmi != null && p.nifty != null)
  if (valid.length < 2) return <div className="text-xs text-muted-foreground py-8 text-center">Not enough history to plot.</div>
  const w = 720
  const h = 210
  const padL = 38
  const padR = 52
  const padT = 12
  const padB = 24
  const plotW = w - padL - padR
  const plotH = h - padT - padB

  const nifties = valid.map((p) => p.nifty as number)
  const nMin = Math.min(...nifties)
  const nMax = Math.max(...nifties)
  const nSpan = nMax - nMin || 1

  const xOf = (i: number) => padL + (i / (valid.length - 1)) * plotW
  const yMmi = (v: number) => padT + (1 - v / 100) * plotH
  const yNifty = (v: number) => padT + (1 - (v - nMin) / nSpan) * plotH

  const mmiPts = valid.map((p, i) => `${xOf(i).toFixed(1)},${yMmi(p.mmi as number).toFixed(1)}`).join(' ')
  const niftyPts = valid.map((p, i) => `${xOf(i).toFixed(1)},${yNifty(p.nifty as number).toFixed(1)}`).join(' ')

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-56 overflow-visible">
      <rect x={padL} y={yMmi(100)} width={plotW} height={yMmi(80) - yMmi(100)} fill="#22c55e" opacity="0.07" />
      <rect x={padL} y={yMmi(20)} width={plotW} height={yMmi(0) - yMmi(20)} fill="#ef4444" opacity="0.07" />
      {[0, 20, 40, 60, 80, 100].map((lvl) => (
        <g key={lvl}>
          <line x1={padL} x2={w - padR} y1={yMmi(lvl)} y2={yMmi(lvl)} stroke="currentColor" opacity="0.1" strokeDasharray={lvl === 50 ? '4 4' : undefined} />
          <text x={padL - 6} y={yMmi(lvl) + 3} textAnchor="end" className="fill-muted-foreground text-[10px]">{lvl}</text>
        </g>
      ))}
      <polyline fill="none" stroke="#94a3b8" strokeWidth="1.5" opacity="0.85" points={niftyPts} />
      <polyline fill="none" stroke="#3b82f6" strokeWidth="2" points={mmiPts} />
      <text x={w - padR + 6} y={padT + 8} className="fill-muted-foreground text-[10px]">{Math.round(nMax).toLocaleString()}</text>
      <text x={w - padR + 6} y={padT + plotH} className="fill-muted-foreground text-[10px]">{Math.round(nMin).toLocaleString()}</text>
      <text x={padL} y={h - 6} className="fill-muted-foreground text-[10px]">{valid[0].date}</text>
      <text x={w - padR} y={h - 6} textAnchor="end" className="fill-muted-foreground text-[10px]">{valid[valid.length - 1].date}</text>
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
  const [quantLabMeta, setQuantLabMeta] = useState<Pick<PortfolioLabResponse, 'has_data' | 'source' | 'log_dir' | 'skip_log_path' | 'pnl_log_path'> | null>(null)
  const [tearsheet, setTearsheet] = useState<QuantTearsheetResult | null>(null)
  const [portfolioOpt, setPortfolioOpt] = useState<PortfolioOptimizeResult | null>(null)
  const [skipReport, setSkipReport] = useState<SkipReportResult | null>(null)
  const [copyStatus, setCopyStatus] = useState<CopyTradingStatus | null>(null)
  const [backtests, setBacktests] = useState<BacktestsResponse | null>(null)
  const [selectedBt, setSelectedBt] = useState<BacktestExperiment | null>(null)
  const [verdictFilter, setVerdictFilter] = useState<'ALL' | 'PROMOTE' | 'REVIEW' | 'REJECT'>('ALL')
  const [mmi, setMmi] = useState<MarketMoodResponse | null>(null)
  const [mmiLookback, setMmiLookback] = useState<number>(756)

  useEffect(() => {
    let active = true
    setError(null)
    if (tab === 'overview' && !overview) {
      setLoading(true)
      fetchOverview()
        .then((d) => active && setOverview(d))
        .catch((e) => active && setError(String(e)))
        .finally(() => active && setLoading(false))
    } else if (tab === 'mmi') {
      setLoading(true)
      fetchMarketMood(mmiLookback, false)
        .then((d) => active && setMmi(d))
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
    }
    return () => {
      active = false
    }
  }, [tab, symbol, mmiLookback, overview, coverage.length])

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

      {tab === 'mmi' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-lg font-semibold">Ouroboros Market Mood Index</h2>
              <p className="text-xs text-muted-foreground">
                Native 6-factor sentiment composite computed from your DuckDB EOD lake (no external scraping).
              </p>
            </div>
            <div className="flex items-center gap-2">
              {([
                { label: '6M', days: 126 },
                { label: '1Y', days: 252 },
                { label: '3Y', days: 756 },
                { label: '5Y', days: 1260 },
              ] as const).map((opt) => (
                <Button
                  key={opt.label}
                  size="sm"
                  variant={mmiLookback === opt.days ? 'default' : 'outline'}
                  onClick={() => setMmiLookback(opt.days)}
                >
                  {opt.label}
                </Button>
              ))}
              <Button
                size="sm"
                variant="outline"
                onClick={async () => {
                  setLoading(true)
                  setError(null)
                  try {
                    const fresh = await fetchMarketMood(mmiLookback, true)
                    setMmi(fresh)
                  } catch (e) {
                    setError(String(e))
                  } finally {
                    setLoading(false)
                  }
                }}
              >
                Refresh
              </Button>
            </div>
          </div>

          {!mmi && loading && (
            <Card>
              <CardContent className="py-10 text-center text-sm text-muted-foreground">Computing Market Mood from EOD lake…</CardContent>
            </Card>
          )}

          {mmi && !mmi.has_data && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Market Mood Unavailable</CardTitle>
                <CardDescription>{mmi.message ?? 'No cached snapshot or local EOD lake found.'}</CardDescription>
              </CardHeader>
            </Card>
          )}

          {mmi && mmi.has_data && mmi.current && (
            <>
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                <Card className="lg:col-span-1">
                  <CardHeader className="pb-2">
                    <CardTitle className="text-sm">Current Mood</CardTitle>
                    <CardDescription>As of {mmi.current.date}</CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    <MmiGauge score={mmi.current.score} zone={mmi.current.zone} />
                    <div className="grid grid-cols-3 gap-2 text-center text-xs">
                      {[
                        { label: '1D', val: mmi.current.change_1d },
                        { label: '1W', val: mmi.current.change_1w },
                        { label: '1M', val: mmi.current.change_1m },
                      ].map((d) => (
                        <div key={d.label} className="rounded-md border border-border py-1.5 px-2">
                          <div className="text-muted-foreground">{d.label}</div>
                          <div
                            className={`font-semibold tabular-nums ${
                              d.val == null ? '' : d.val >= 0 ? 'text-emerald-500' : 'text-red-500'
                            }`}
                          >
                            {d.val == null ? '—' : `${d.val >= 0 ? '+' : ''}${d.val.toFixed(1)}`}
                          </div>
                        </div>
                      ))}
                    </div>
                    <div className="flex justify-between text-xs text-muted-foreground border-t border-border pt-2">
                      <span>Nifty 50: <strong className="text-foreground tabular-nums">{mmi.current.nifty_close?.toLocaleString() ?? '—'}</strong></span>
                      <span>India VIX: <strong className="text-foreground tabular-nums">{mmi.current.vix_close?.toFixed(2) ?? '—'}</strong></span>
                    </div>
                  </CardContent>
                </Card>

                <Card className="lg:col-span-2">
                  <CardHeader className="pb-2">
                    <CardTitle className="text-sm">MMI vs Nifty 50 History</CardTitle>
                    <CardDescription>
                      Blue line = Market Mood (left 0–100) · Gray line = Nifty 50 close (right axis)
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <MmiOverlayChart points={mmi.history} />
                  </CardContent>
                </Card>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                {mmi.components.map((c) => {
                  const col = mmiZoneColor(c.score)
                  return (
                    <Card key={c.key}>
                      <CardContent className="pt-4 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <div className="font-medium text-sm">{c.label}</div>
                          <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                            {c.weight_pct}% wt
                          </span>
                        </div>
                        <div className="flex items-baseline justify-between">
                          <span className="text-2xl font-bold tabular-nums" style={{ color: col }}>
                            {c.score != null ? c.score.toFixed(1) : '—'}
                          </span>
                          <span className="text-xs text-muted-foreground tabular-nums">
                            {c.raw_value != null ? `${c.raw_value} ${c.raw_unit}` : 'No data'}
                          </span>
                        </div>
                        <div className="h-2 w-full rounded-full bg-muted overflow-hidden">
                          <div
                            className="h-full rounded-full transition-all"
                            style={{ width: `${Math.max(0, Math.min(100, c.score ?? 0))}%`, backgroundColor: col }}
                          />
                        </div>
                        <p className="text-[11px] text-muted-foreground">{c.description}</p>
                      </CardContent>
                    </Card>
                  )
                })}
              </div>

              {mmi.dma_breadth?.has_data && mmi.dma_breadth.current && (
                <Card>
                  <CardHeader className="pb-2">
                    <CardTitle className="text-sm">Market Breadth (% Stocks Above 20 / 50 / 100 / 200 DMA)</CardTitle>
                    <CardDescription>
                      Universe: {mmi.dma_breadth.current.stocks_tracked.toLocaleString()} active NSE EQ stocks as of {mmi.dma_breadth.current.date} · Blue = 200 DMA · Amber = 50 DMA · Green = 20 DMA
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
                      {[
                        { label: 'Above 20 DMA', val: mmi.dma_breadth.current.pct_above_20dma, color: '#22c55e' },
                        { label: 'Above 50 DMA', val: mmi.dma_breadth.current.pct_above_50dma, color: '#f59e0b' },
                        { label: 'Above 100 DMA', val: mmi.dma_breadth.current.pct_above_100dma, color: '#a855f7' },
                        { label: 'Above 200 DMA', val: mmi.dma_breadth.current.pct_above_200dma, color: '#3b82f6' },
                      ].map((item) => {
                        const v = item.val ?? 0
                        const tag = v >= 80 ? 'Overbought' : v <= 20 ? 'Oversold' : v >= 50 ? 'Healthy' : 'Weak'
                        return (
                          <div key={item.label} className="rounded-md border border-border p-2.5 space-y-1">
                            <div className="flex items-center justify-between text-[10px] text-muted-foreground">
                              <span>{item.label}</span>
                              <span>{tag}</span>
                            </div>
                            <div className="text-xl font-bold tabular-nums" style={{ color: item.color }}>
                              {item.val != null ? `${item.val.toFixed(1)}%` : '—'}
                            </div>
                            <div className="h-1.5 w-full rounded-full bg-muted overflow-hidden">
                              <div className="h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, v))}%`, backgroundColor: item.color }} />
                            </div>
                          </div>
                        )
                      })}
                    </div>
                    <DmaBreadthChart points={mmi.dma_breadth.history} />
                  </CardContent>
                </Card>
              )}

              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">Historical Forward Nifty 50 Returns by Zone</CardTitle>
                  <CardDescription>
                    {mmi.date_range
                      ? `Computed across ${mmi.date_range.sessions.toLocaleString()} sessions (${mmi.date_range.start} → ${mmi.date_range.end})`
                      : 'Historical sample'}
                  </CardDescription>
                </CardHeader>
                <CardContent className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-border text-left text-muted-foreground">
                        <th className="py-2 pr-3">Zone</th>
                        <th className="py-2 px-2">Range</th>
                        <th className="py-2 px-2 text-right">Days</th>
                        <th className="py-2 px-2 text-right">1M Avg</th>
                        <th className="py-2 px-2 text-right">3M Avg</th>
                        <th className="py-2 px-2 text-right">6M Avg</th>
                        <th className="py-2 px-2 text-right">12M Avg</th>
                      </tr>
                    </thead>
                    <tbody>
                      {mmi.zone_returns.map((z) => (
                        <tr key={z.zone} className="border-b border-border/50 last:border-0">
                          <td className="py-2 pr-3 font-medium">
                            <span className="inline-block h-2 w-2 rounded-full mr-2" style={{ backgroundColor: z.color }} />
                            {z.zone}
                          </td>
                          <td className="py-2 px-2 text-muted-foreground tabular-nums">{z.range}</td>
                          <td className="py-2 px-2 text-right tabular-nums">{z.days} ({z.pct_of_time}%)</td>
                          {(['1M', '3M', '6M', '12M'] as const).map((hKey) => {
                            const h = z.horizons[hKey]
                            const v = h?.avg_return_pct
                            return (
                              <td key={hKey} className="py-2 px-2 text-right tabular-nums">
                                {v == null ? (
                                  <span className="text-muted-foreground">—</span>
                                ) : (
                                  <div>
                                    <span className={v >= 0 ? 'text-emerald-500 font-medium' : 'text-red-500 font-medium'}>
                                      {v >= 0 ? '+' : ''}{v.toFixed(2)}%
                                    </span>
                                    <div className="text-[10px] text-muted-foreground">
                                      win {h.win_rate_pct?.toFixed(0)}% (n={h.n})
                                    </div>
                                  </div>
                                )}
                              </td>
                            )
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </CardContent>
              </Card>

              <div className="text-[11px] text-muted-foreground text-right">
                Source: {mmi.source} · Latest session: {mmi.current.date} · Contrarian research indicator only (not trade advice)
              </div>
            </>
          )}
        </div>
      )}

      {tab === 'gex-payoff' && <GexPayoffTab />}

      {tab === 'stockmock' && <StockMockTab />}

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
                    const lab = await fetchPortfolioLab({
                      max_total_lots: Number(maxTotalLots) || 8,
                      max_lots_per_strategy: 4,
                      initial_capital_rs: 500000,
                    })
                    setQuantLabMeta({
                      has_data: lab.has_data,
                      source: lab.source,
                      log_dir: lab.log_dir,
                      skip_log_path: lab.skip_log_path,
                      pnl_log_path: lab.pnl_log_path,
                    })
                    setTearsheet(lab.tearsheet)
                    setPortfolioOpt(lab.portfolio_opt)
                    setSkipReport(lab.skip_report)
                  } catch (e) {
                    setError(String(e))
                  } finally {
                    setLoading(false)
                  }
                }}
              >
                Load Real Portfolio & Quant Logs
              </Button>
            </CardContent>
          </Card>

          {quantLabMeta && !quantLabMeta.has_data && (
            <Card>
              <CardHeader>
                <CardTitle className="text-sm">No Live or Analyzer Trade Logs Yet</CardTitle>
                <CardDescription>
                  No fake sample data is shown. Once your strategies write logs to{' '}
                  <code className="font-mono">{quantLabMeta.skip_log_path}</code> or{' '}
                  <code className="font-mono">{quantLabMeta.pnl_log_path}</code>, this tab will render your real equity curve, drawdown, optimal lot multipliers, and skip attribution.
                </CardDescription>
              </CardHeader>
            </Card>
          )}

          {quantLabMeta?.has_data && (
            <div className="text-xs text-muted-foreground font-mono">
              Source: {quantLabMeta.source} ({quantLabMeta.log_dir})
            </div>
          )}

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

      {tab === 'backtests' && (
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Backtest Library (CREATE-Quant Scored)</CardTitle>
              <CardDescription>
                Every strategy evaluated by <code>research-lab/tearsheet.py</code> appears here automatically with its 0–100 Robustness Score, IS vs OOS stats, Deflated Sharpe, Monte Carlo DD, and anti-overfitting gates.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                disabled={loading}
                onClick={async () => {
                  setLoading(true)
                  setError(null)
                  try {
                    const res = await fetchBacktests()
                    setBacktests(res)
                    setSelectedBt(res.experiments[0] ?? null)
                  } catch (e) {
                    setError(String(e))
                  } finally {
                    setLoading(false)
                  }
                }}
              >
                Refresh Library
              </Button>
              {(['ALL', 'PROMOTE', 'REVIEW', 'REJECT'] as const).map((v) => (
                <Button
                  key={v}
                  size="sm"
                  variant={verdictFilter === v ? 'default' : 'outline'}
                  onClick={() => setVerdictFilter(v)}
                >
                  {v}
                </Button>
              ))}
            </CardContent>
          </Card>

          {backtests && backtests.count === 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="text-sm">No Backtests Logged Yet</CardTitle>
                <CardDescription>
                  Zero fake data is shown. Once your first strategy finishes via <code>tearsheet.py</code>, it will save to{' '}
                  <code className="font-mono">{backtests.experiments_file}</code> and show up here automatically.
                </CardDescription>
              </CardHeader>
            </Card>
          )}

          {backtests && backtests.count > 0 && (
            <Card>
              <CardContent className="pt-4 overflow-x-auto">
                <table className="w-full text-xs font-mono">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground text-left">
                      <th className="py-2 pr-3">Score</th>
                      <th className="py-2 pr-3">Verdict</th>
                      <th className="py-2 pr-3">Strategy</th>
                      <th className="py-2 pr-3">Range</th>
                      <th className="py-2 pr-3 text-right">IS → OOS Sharpe</th>
                      <th className="py-2 pr-3 text-right">DSR</th>
                      <th className="py-2 pr-3 text-right">Max DD</th>
                      <th className="py-2 pr-3 text-right">Net PnL</th>
                      <th className="py-2 text-right">Tests</th>
                    </tr>
                  </thead>
                  <tbody>
                    {backtests.experiments
                      .filter((b) => verdictFilter === 'ALL' || b.verdict === verdictFilter)
                      .map((b, idx) => {
                        const badgeCls =
                          b.verdict === 'PROMOTE'
                            ? 'bg-emerald-500/15 text-emerald-500 border-emerald-500/30'
                            : b.verdict === 'REVIEW'
                              ? 'bg-amber-500/15 text-amber-500 border-amber-500/30'
                              : 'bg-red-500/15 text-red-500 border-red-500/30'
                        return (
                          <tr
                            key={`${b.strategy_id}-${idx}`}
                            onClick={() => setSelectedBt(b)}
                            className={`border-b border-border/50 cursor-pointer hover:bg-accent/50 ${selectedBt === b ? 'bg-accent/60' : ''}`}
                          >
                            <td className="py-2 pr-3 font-bold text-foreground">{b.score}/100</td>
                            <td className="py-2 pr-3">
                              <span className={`inline-block rounded border px-1.5 py-0.5 text-[10px] ${badgeCls}`}>{b.verdict}</span>
                            </td>
                            <td className="py-2 pr-3">{b.strategy_id}</td>
                            <td className="py-2 pr-3 text-muted-foreground">{b.date_range}</td>
                            <td className="py-2 pr-3 text-right">{b.is.sharpe} → {b.oos.sharpe}</td>
                            <td className="py-2 pr-3 text-right">{b.dsr_sharpe}</td>
                            <td className="py-2 pr-3 text-right text-red-500">{b.full.max_drawdown_pct}%</td>
                            <td className={`py-2 pr-3 text-right ${b.full.total_return_rs >= 0 ? 'text-emerald-500' : 'text-red-500'}`}>
                              Rs {b.full.total_return_rs.toLocaleString('en-IN')}
                            </td>
                            <td className="py-2 text-right">{b.num_tests}</td>
                          </tr>
                        )
                      })}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}

          {selectedBt && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm">{selectedBt.title} ({selectedBt.strategy_id})</CardTitle>
                  <CardDescription>
                    Score {selectedBt.score}/100 ({selectedBt.verdict}) · MC p95 DD: {selectedBt.mc_dd_p95_pct}% · Win: {selectedBt.full.win_rate_pct}% · PF: {selectedBt.full.profit_factor}
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  <SparkSvg values={selectedBt.equity_curve.map((p) => p.equity)} stroke={selectedBt.full.total_return_rs >= 0 ? '#22c55e' : '#ef4444'} />
                  <div className="grid grid-cols-2 gap-2 text-xs font-mono">
                    <div>Sortino: {selectedBt.full.sortino}</div>
                    <div>Calmar: {selectedBt.full.calmar}</div>
                    <div>CVaR 95%: Rs {selectedBt.full.cvar_95_rs}</div>
                    <div>Ulcer: {selectedBt.full.ulcer_index}</div>
                    <div>OOS Retention: {selectedBt.oos_retention_ratio}</div>
                    <div>Trades: {selectedBt.total_trades}</div>
                  </div>
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm">Score Breakdown & Anti-Overfitting Gates</CardTitle>
                  <CardDescription>{selectedBt.notes || 'Click any row in the library to compare.'}</CardDescription>
                </CardHeader>
                <CardContent className="space-y-2 text-xs font-mono">
                  <div className="space-y-1">
                    {Object.entries(selectedBt.score_breakdown).map(([k, v]) => (
                      <div key={k} className="flex justify-between">
                        <span className="text-muted-foreground">{k}</span>
                        <span>{v}</span>
                      </div>
                    ))}
                  </div>
                  <div className="border-t border-border pt-2 flex flex-wrap gap-2">
                    {Object.entries(selectedBt.gates).map(([k, ok]) => (
                      <span
                        key={k}
                        className={`rounded border px-2 py-0.5 text-[10px] ${
                          ok === true
                            ? 'border-emerald-500/40 text-emerald-500'
                            : ok === false
                              ? 'border-red-500/40 text-red-500'
                              : 'border-border text-muted-foreground'
                        }`}
                      >
                        {k}: {ok === null ? 'n/a' : ok ? 'PASS' : 'FAIL'}
                      </span>
                    ))}
                  </div>
                </CardContent>
              </Card>
            </div>
          )}
        </div>
      )}

      {tab === 'copy-trading' && (
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Multi-Account & Copy Trading</CardTitle>
              <CardDescription>
                Use either standalone AlgoMirror (full multi-account portal) OR the built-in broadcaster (lightweight parallel fan-out). Never route the same account/signal through both at once.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex items-center gap-3">
              <Button
                size="sm"
                disabled={loading}
                onClick={async () => {
                  setLoading(true)
                  setError(null)
                  try {
                    const st = await fetchCopyTradingStatus()
                    setCopyStatus(st)
                  } catch (e) {
                    setError(String(e))
                  } finally {
                    setLoading(false)
                  }
                }}
              >
                Check Status
              </Button>
            </CardContent>
          </Card>

          {copyStatus && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm">Option 1: AlgoMirror (Standalone)</CardTitle>
                  <CardDescription>
                    Status: {copyStatus.algomirror.reachable ? 'Online' : 'Offline (start wsgi.py on port 8000)'}
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-2 text-xs">
                  <div className="font-mono text-muted-foreground">{copyStatus.algomirror.url}</div>
                  <a
                    href={copyStatus.algomirror.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex h-8 items-center rounded-md border border-border px-3 text-xs font-medium hover:bg-accent"
                  >
                    Open AlgoMirror
                  </a>
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle className="text-sm">Option 2: Built-In Broadcaster</CardTitle>
                  <CardDescription>
                    Ready ({copyStatus.broadcaster.default_dry_run ? 'dry-run default' : 'live'}) · Idempotency records: {copyStatus.broadcaster.idempotency_intents_count}
                  </CardDescription>
                </CardHeader>
                <CardContent className="text-xs font-mono text-muted-foreground">
                  {copyStatus.broadcaster.module}
                </CardContent>
              </Card>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
