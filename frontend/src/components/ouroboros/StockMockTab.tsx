import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  fetchStockMockMeta,
  runStockMockBacktest,
  runStockMockHeatmap,
  saveStockMockRun,
  type StockMockHeatmapResponse,
  type StockMockLegInput,
  type StockMockMetaItem,
  type StockMockResponse,
} from '@/api/ouroboros'

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'] as const
const MMI_ZONES = ['Extreme Fear', 'Fear', 'Neutral', 'Greed', 'Extreme Greed'] as const
const EMA_QUICK = [5, 10, 15, 20, 22, 30, 50, 100, 180, 200]

const PRESETS: Record<string, { label: string; legs: StockMockLegInput[]; moveToCost: boolean; entryTime?: string; exitTime?: string; combSlPct?: string }> = {
  flagship_0924: {
    label: 'Flagship 09:24',
    moveToCost: false,
    entryTime: '09:24',
    exitTime: '15:14',
    combSlPct: '20',
    legs: [
      { action: 'SELL', option_type: 'CE', strike_mode: 'offset', strike_offset: 0, lots: 3, sl_pct: 25, tgt_pct: null, trail_pct: null },
      { action: 'SELL', option_type: 'PE', strike_mode: 'offset', strike_offset: 0, lots: 3, sl_pct: 25, tgt_pct: null, trail_pct: null },
      { action: 'BUY', option_type: 'CE', strike_mode: 'dte_pct_wing', strike_offset: 0, wing_base_pct: 1.75, wing_dte_step_pct: 0.25, wing_cap_pct: 2.0, lots: 4, sl_pct: null, tgt_pct: null, trail_pct: null },
      { action: 'BUY', option_type: 'PE', strike_mode: 'dte_pct_wing', strike_offset: 0, wing_base_pct: 1.75, wing_dte_step_pct: 0.25, wing_cap_pct: 2.0, lots: 4, sl_pct: null, tgt_pct: null, trail_pct: null },
    ],
  },
  straddle: {
    label: '9:20 Straddle',
    moveToCost: false,
    legs: [
      { action: 'SELL', option_type: 'CE', strike_mode: 'offset', strike_offset: 0, lots: 1, sl_pct: 25, tgt_pct: null, trail_pct: null },
      { action: 'SELL', option_type: 'PE', strike_mode: 'offset', strike_offset: 0, lots: 1, sl_pct: 25, tgt_pct: null, trail_pct: null },
    ],
  },
  strangle: {
    label: 'Strangle (±200)',
    moveToCost: true,
    legs: [
      { action: 'SELL', option_type: 'CE', strike_mode: 'offset', strike_offset: 200, lots: 1, sl_pct: 30, tgt_pct: null, trail_pct: null },
      { action: 'SELL', option_type: 'PE', strike_mode: 'offset', strike_offset: -200, lots: 1, sl_pct: 30, tgt_pct: null, trail_pct: null },
    ],
  },
  closest_100: {
    label: 'Closest ₹100',
    moveToCost: true,
    legs: [
      { action: 'SELL', option_type: 'CE', strike_mode: 'closest_premium', strike_offset: 0, target_premium: 100, lots: 1, sl_pct: 30, tgt_pct: null, trail_pct: null },
      { action: 'SELL', option_type: 'PE', strike_mode: 'closest_premium', strike_offset: 0, target_premium: 100, lots: 1, sl_pct: 30, tgt_pct: null, trail_pct: null },
    ],
  },
  straddle_width: {
    label: 'Straddle Width 1×',
    moveToCost: false,
    legs: [
      { action: 'SELL', option_type: 'CE', strike_mode: 'straddle_width', strike_offset: 0, straddle_width_mult: 1.0, lots: 1, sl_pct: 30, tgt_pct: null, trail_pct: null },
      { action: 'SELL', option_type: 'PE', strike_mode: 'straddle_width', strike_offset: 0, straddle_width_mult: 1.0, lots: 1, sl_pct: 30, tgt_pct: null, trail_pct: null },
    ],
  },
  iron_fly: {
    label: 'Iron Fly (±300)',
    moveToCost: false,
    legs: [
      { action: 'BUY', option_type: 'CE', strike_mode: 'offset', strike_offset: 300, lots: 1, sl_pct: null, tgt_pct: null, trail_pct: null },
      { action: 'BUY', option_type: 'PE', strike_mode: 'offset', strike_offset: -300, lots: 1, sl_pct: null, tgt_pct: null, trail_pct: null },
      { action: 'SELL', option_type: 'CE', strike_mode: 'offset', strike_offset: 0, lots: 1, sl_pct: 30, tgt_pct: null, trail_pct: null },
      { action: 'SELL', option_type: 'PE', strike_mode: 'offset', strike_offset: 0, lots: 1, sl_pct: 30, tgt_pct: null, trail_pct: null },
    ],
  },
  iron_condor: {
    label: 'Iron Condor',
    moveToCost: false,
    legs: [
      { action: 'BUY', option_type: 'CE', strike_mode: 'offset', strike_offset: 350, lots: 1, sl_pct: null, tgt_pct: null, trail_pct: null },
      { action: 'BUY', option_type: 'PE', strike_mode: 'offset', strike_offset: -350, lots: 1, sl_pct: null, tgt_pct: null, trail_pct: null },
      { action: 'SELL', option_type: 'CE', strike_mode: 'offset', strike_offset: 150, lots: 1, sl_pct: 35, tgt_pct: null, trail_pct: null },
      { action: 'SELL', option_type: 'PE', strike_mode: 'offset', strike_offset: -150, lots: 1, sl_pct: 35, tgt_pct: null, trail_pct: null },
    ],
  },
}

function EquitySvg({ curve }: { curve: { date: string; equity_rs: number }[] }) {
  if (curve.length < 2) return null
  const vals = curve.map((c) => c.equity_rs)
  const min = Math.min(...vals, 0)
  const max = Math.max(...vals, 0)
  const span = max - min || 1
  const w = 720
  const h = 180
  const xOf = (i: number) => 48 + (i / (curve.length - 1)) * (w - 64)
  const yOf = (v: number) => 12 + (1 - (v - min) / span) * (h - 32)
  const zeroY = yOf(0)
  const pts = curve.map((c, i) => `${xOf(i).toFixed(1)},${yOf(c.equity_rs).toFixed(1)}`).join(' ')
  const last = vals[vals.length - 1]
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-52 overflow-visible">
      <line x1={48} x2={w - 16} y1={zeroY} y2={zeroY} stroke="currentColor" opacity="0.25" strokeDasharray="4 3" />
      <polyline fill="none" stroke={last >= 0 ? '#22c55e' : '#ef4444'} strokeWidth="2.2" points={pts} />
      <text x={42} y={16} textAnchor="end" className="fill-muted-foreground text-[9px]">₹{Math.round(max).toLocaleString()}</text>
      <text x={42} y={h - 20} textAnchor="end" className="fill-muted-foreground text-[9px]">₹{Math.round(min).toLocaleString()}</text>
      <text x={48} y={h - 4} className="fill-muted-foreground text-[9px]">{curve[0].date}</text>
      <text x={w - 16} y={h - 4} textAnchor="end" className="fill-muted-foreground text-[9px]">{curve[curve.length - 1].date}</text>
    </svg>
  )
}

export default function StockMockTab() {
  const [meta, setMeta] = useState<StockMockMetaItem[]>([])
  const [underlying, setUnderlying] = useState('NIFTY')
  const [startDate, setStartDate] = useState('2026-06-01')
  const [endDate, setEndDate] = useState('2026-12-08')
  const [entryTime, setEntryTime] = useState('09:20')
  const [exitTime, setExitTime] = useState('15:15')
  const [backtestMode, setBacktestMode] = useState<'intraday' | 'positional'>('intraday')
  const [slippagePct, setSlippagePct] = useState('0.5')
  const [chargesPerLeg, setChargesPerLeg] = useState('40')
  const [strikeRoundTo, setStrikeRoundTo] = useState('')

  // Regime Filters (strictly prior-day EOD, zero look-ahead)
  const [emaCondition, setEmaCondition] = useState<'OFF' | 'ABOVE' | 'BELOW'>('OFF')
  const [emaPeriod, setEmaPeriod] = useState('20')
  const [vixMin, setVixMin] = useState('')
  const [vixMax, setVixMax] = useState('')
  const [selectedMmi, setSelectedMmi] = useState<string[]>([])
  const [selectedDays, setSelectedDays] = useState<string[]>([...WEEKDAYS])
  const [minDte, setMinDte] = useState('')
  const [maxDte, setMaxDte] = useState('')
  const [expiryOnly, setExpiryOnly] = useState(false)

  // Execution Controls
  const [moveToCost, setMoveToCost] = useState(false)
  const [reentryMode, setReentryMode] = useState<'NONE' | 'RE_COST' | 'RE_ASAP'>('NONE')
  const [maxReentries, setMaxReentries] = useState('1')
  const [wtPct, setWtPct] = useState('')
  const [wtDir, setWtDir] = useState<'UP' | 'DOWN'>('UP')
  const [orbEndTime, setOrbEndTime] = useState('')
  const [orbDir, setOrbDir] = useState<'NONE' | 'HIGH' | 'LOW'>('NONE')
  const [combinedSl, setCombinedSl] = useState('')
  const [combinedTgt, setCombinedTgt] = useState('')
  const [combinedSlPct, setCombinedSlPct] = useState('')
  const [useHistLots, setUseHistLots] = useState(true)
  const [portTrailMode, setPortTrailMode] = useState<'RS' | 'PCT'>('RS')
  const [portTrailTrig, setPortTrailTrig] = useState('')
  const [portTrailStep, setPortTrailStep] = useState('')
  const [portTrailTrigPct, setPortTrailTrigPct] = useState('')
  const [portTrailFloorPct, setPortTrailFloorPct] = useState('')

  const [legs, setLegs] = useState<StockMockLegInput[]>(PRESETS.straddle.legs)
  const [loading, setLoading] = useState(false)
  const [hmLoading, setHmLoading] = useState(false)
  const [saveTitle, setSaveTitle] = useState('NIFTY 9:20 Straddle')
  const [saveMsg, setSaveMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<StockMockResponse | null>(null)
  const [heatmap, setHeatmap] = useState<StockMockHeatmapResponse | null>(null)

  useEffect(() => {
    fetchStockMockMeta()
      .then((d) => {
        setMeta(d.underlyings)
        const n = d.underlyings.find((u) => u.symbol === 'NIFTY') ?? d.underlyings[0]
        if (n) setEndDate(n.max_expiry)
      })
      .catch(() => {})
  }, [])

  const applyPreset = (key: string) => {
    const p = PRESETS[key]
    if (!p) return
    setLegs(p.legs.map((l) => ({ ...l })))
    setMoveToCost(p.moveToCost)
    if (p.entryTime) setEntryTime(p.entryTime)
    if (p.exitTime) setExitTime(p.exitTime)
    setCombinedSlPct(p.combSlPct ?? '')
    setSaveTitle(`${underlying} ${p.label}`)
  }

  const toggleDay = (d: string) => {
    setSelectedDays((prev) => (prev.includes(d) ? prev.filter((x) => x !== d) : [...prev, d]))
  }

  const toggleMmi = (z: string) => {
    setSelectedMmi((prev) => (prev.includes(z) ? prev.filter((x) => x !== z) : [...prev, z]))
  }

  const buildCommonPayload = () => ({
    underlying,
    start_date: startDate,
    end_date: endDate,
    exit_time: exitTime,
    legs,
    weekdays: selectedDays.length < 5 ? selectedDays : undefined,
    expiry_only: expiryOnly,
    min_dte: minDte ? Number(minDte) : null,
    max_dte: maxDte ? Number(maxDte) : null,
    strike_round_to: strikeRoundTo ? Number(strikeRoundTo) : null,
    ema_period: emaCondition !== 'OFF' && emaPeriod ? Number(emaPeriod) : null,
    ema_condition: emaCondition,
    vix_min: vixMin ? Number(vixMin) : null,
    vix_max: vixMax ? Number(vixMax) : null,
    mmi_zones: selectedMmi.length > 0 ? selectedMmi : undefined,
    move_sl_to_cost: moveToCost,
    reentry_mode: reentryMode,
    max_reentries: reentryMode !== 'NONE' ? Number(maxReentries) || 1 : 0,
    slippage_pct: Number(slippagePct) || 0,
    charges_per_leg_rs: Number(chargesPerLeg) || 0,
  })

  const run = async () => {
    setLoading(true)
    setError(null)
    setSaveMsg(null)
    try {
      const res = await runStockMockBacktest({
        ...buildCommonPayload(),
        entry_time: entryTime,
        backtest_mode: backtestMode,
        wt_pct: wtPct ? Number(wtPct) : null,
        wt_dir: wtDir,
        orb_end_time: orbDir !== 'NONE' && orbEndTime ? orbEndTime : null,
        orb_dir: orbDir,
        combined_sl_rs: combinedSl ? Number(combinedSl) : null,
        combined_target_rs: combinedTgt ? Number(combinedTgt) : null,
        combined_sl_pct: combinedSlPct ? Number(combinedSlPct) : null,
        use_historical_lot_size: useHistLots,
        port_trail_mode: portTrailMode,
        port_trail_trigger_rs: portTrailMode === 'RS' && portTrailTrig ? Number(portTrailTrig) : null,
        port_trail_step_rs: portTrailMode === 'RS' && portTrailStep ? Number(portTrailStep) : null,
        port_trail_trigger_pct: portTrailMode === 'PCT' && portTrailTrigPct ? Number(portTrailTrigPct) : null,
        port_trail_floor_pct: portTrailMode === 'PCT' && portTrailFloorPct ? Number(portTrailFloorPct) : null,
      })
      setResult(res)
      if (res.error) setError(res.error)
    } catch (e) {
      setError(String(e))
    } finally {
      setLoading(false)
    }
  }

  const runHeatmap = async () => {
    setHmLoading(true)
    setError(null)
    try {
      const hm = await runStockMockHeatmap(buildCommonPayload())
      setHeatmap(hm)
      if (hm.error) setError(hm.error)
    } catch (e) {
      setError(String(e))
    } finally {
      setHmLoading(false)
    }
  }

  const saveToLibrary = async () => {
    if (!result || !result.summary?.total_days) return
    setSaveMsg(null)
    try {
      const r = await saveStockMockRun({
        title: saveTitle.trim() || `${underlying} Options Strategy`,
        backtest_result: result,
        initial_capital_rs: 500000,
        num_tests: heatmap?.entry_times && heatmap?.sl_pcts ? heatmap.entry_times.length * heatmap.sl_pcts.length : 1,
      })
      if (r.saved) {
        setSaveMsg(`Saved! Score: ${r.score}/100 (${r.verdict}) → open Backtest Library tab.`)
      } else {
        setError(r.error ?? 'Failed to save run.')
      }
    } catch (e) {
      setError(String(e))
    }
  }

  const s = result?.summary

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold">No-Code Options Backtester (StockMock + AlgoTest Style)</h2>
          <p className="text-xs text-muted-foreground">
            Real 1-minute NFO options Parquet engine · Custom EMA, Strike Rounding, Closest Premium, Straddle Width, Re-Entry, W&amp;T, ORB, Trailing SL &amp; Heatmap.
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {Object.entries(PRESETS).map(([k, p]) => (
            <Button key={k} size="sm" variant="outline" onClick={() => applyPreset(k)}>
              {p.label}
            </Button>
          ))}
        </div>
      </div>

      {/* Core Setup */}
      <Card>
        <CardContent className="pt-4 space-y-4">
          <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-8 gap-2 text-xs">
            <label className="space-y-1">
              <span className="text-muted-foreground">Underlying</span>
              <select className="w-full h-8 rounded border border-border bg-background px-2" value={underlying} onChange={(e) => setUnderlying(e.target.value)}>
                {(meta.length ? meta.map((m) => m.symbol) : ['NIFTY', 'BANKNIFTY']).map((sym) => (
                  <option key={sym} value={sym}>{sym}</option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">From</span>
              <input type="date" className="w-full h-8 rounded border border-border bg-background px-2" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">To</span>
              <input type="date" className="w-full h-8 rounded border border-border bg-background px-2" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Entry IST</span>
              <input type="time" className="w-full h-8 rounded border border-border bg-background px-2" value={entryTime} onChange={(e) => setEntryTime(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Exit IST</span>
              <input type="time" className="w-full h-8 rounded border border-border bg-background px-2" value={exitTime} onChange={(e) => setExitTime(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Round Strikes</span>
              <select className="w-full h-8 rounded border border-border bg-background px-2" value={strikeRoundTo} onChange={(e) => setStrikeRoundTo(e.target.value)}>
                <option value="">Default Step</option>
                <option value="50">Closest 50</option>
                <option value="100">Closest 100</option>
                <option value="200">Closest 200</option>
                <option value="500">Closest 500</option>
                <option value="1000">Closest 1000</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Slippage %</span>
              <input type="number" step="0.1" className="w-full h-8 rounded border border-border bg-background px-2" value={slippagePct} onChange={(e) => setSlippagePct(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Charges/Leg ₹</span>
              <input type="number" className="w-full h-8 rounded border border-border bg-background px-2" value={chargesPerLeg} onChange={(e) => setChargesPerLeg(e.target.value)} />
            </label>
          </div>

          {/* Regime Filter Strip (zero look-ahead: prior EOD close) */}
          <div className="rounded-md border border-border/70 p-3 space-y-2.5">
            <div className="text-[11px] font-medium text-muted-foreground">Regime Filters (strictly prior EOD close — zero look-ahead)</div>
            <div className="grid grid-cols-2 md:grid-cols-6 gap-2 text-xs">
              <label className="space-y-1">
                <span className="text-muted-foreground">Index EMA Filter</span>
                <select className="w-full h-8 rounded border border-border bg-background px-2" value={emaCondition} onChange={(e) => setEmaCondition(e.target.value as 'OFF' | 'ABOVE' | 'BELOW')}>
                  <option value="OFF">OFF</option>
                  <option value="ABOVE">Close ABOVE EMA</option>
                  <option value="BELOW">Close BELOW EMA</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">EMA Period (any)</span>
                <input
                  type="number"
                  min={2}
                  max={500}
                  list="ema-presets"
                  className="w-full h-8 rounded border border-border bg-background px-2"
                  value={emaPeriod}
                  onChange={(e) => setEmaPeriod(e.target.value)}
                />
                <datalist id="ema-presets">
                  {EMA_QUICK.map((p) => <option key={p} value={p} />)}
                </datalist>
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">VIX Min</span>
                <input type="number" step="0.5" placeholder="Any" className="w-full h-8 rounded border border-border bg-background px-2" value={vixMin} onChange={(e) => setVixMin(e.target.value)} />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">VIX Max</span>
                <input type="number" step="0.5" placeholder="Any" className="w-full h-8 rounded border border-border bg-background px-2" value={vixMax} onChange={(e) => setVixMax(e.target.value)} />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Min / Max DTE</span>
                <div className="flex gap-1">
                  <input type="number" placeholder="Min" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={minDte} onChange={(e) => setMinDte(e.target.value)} />
                  <input type="number" placeholder="Max" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={maxDte} onChange={(e) => setMaxDte(e.target.value)} />
                </div>
              </label>
              <div className="flex items-end pb-1">
                <label className="flex items-center gap-1.5 cursor-pointer text-xs">
                  <input type="checkbox" checked={expiryOnly} onChange={(e) => setExpiryOnly(e.target.checked)} />
                  Expiry Day only
                </label>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 text-[11px]">
              <span className="text-muted-foreground">Days:</span>
              {WEEKDAYS.map((d) => (
                <label key={d} className="flex items-center gap-1 cursor-pointer">
                  <input type="checkbox" checked={selectedDays.includes(d)} onChange={() => toggleDay(d)} />
                  {d}
                </label>
              ))}
              <span className="text-muted-foreground ml-3">MMI Zones (blank = all):</span>
              {MMI_ZONES.map((z) => (
                <label key={z} className="flex items-center gap-1 cursor-pointer">
                  <input type="checkbox" checked={selectedMmi.includes(z)} onChange={() => toggleMmi(z)} />
                  {z}
                </label>
              ))}
            </div>
          </div>

          {/* Execution Engine Strip */}
          <div className="rounded-md border border-border/70 p-3 space-y-2.5">
            <div className="text-[11px] font-medium text-muted-foreground">Execution Rules (Re-Entry · Wait &amp; Trade · ORB · Portfolio Trailing SL)</div>
            <div className="grid grid-cols-2 md:grid-cols-6 gap-2 text-xs">
              <label className="space-y-1">
                <span className="text-muted-foreground">Re-Entry Mode</span>
                <select className="w-full h-8 rounded border border-border bg-background px-2" value={reentryMode} onChange={(e) => setReentryMode(e.target.value as 'NONE' | 'RE_COST' | 'RE_ASAP')}>
                  <option value="NONE">Off</option>
                  <option value="RE_COST">RE-COST (at entry)</option>
                  <option value="RE_ASAP">RE-ASAP (immediate)</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Max Re-Entries</span>
                <input type="number" min={0} max={3} className="w-full h-8 rounded border border-border bg-background px-2" value={maxReentries} onChange={(e) => setMaxReentries(e.target.value)} />
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Wait &amp; Trade %</span>
                <div className="flex gap-1">
                  <input type="number" step="1" placeholder="Off" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={wtPct} onChange={(e) => setWtPct(e.target.value)} />
                  <select className="w-1/2 h-8 rounded border border-border bg-background px-1" value={wtDir} onChange={(e) => setWtDir(e.target.value as 'UP' | 'DOWN')}>
                    <option value="UP">↑</option>
                    <option value="DOWN">↓</option>
                  </select>
                </div>
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">ORB Breakout</span>
                <div className="flex gap-1">
                  <select className="w-1/2 h-8 rounded border border-border bg-background px-1" value={orbDir} onChange={(e) => setOrbDir(e.target.value as 'NONE' | 'HIGH' | 'LOW')}>
                    <option value="NONE">Off</option>
                    <option value="HIGH">High</option>
                    <option value="LOW">Low</option>
                  </select>
                  <input type="time" className="w-1/2 h-8 rounded border border-border bg-background px-1" value={orbEndTime} onChange={(e) => setOrbEndTime(e.target.value)} />
                </div>
              </label>
              <label className="space-y-1">
                <span className="text-muted-foreground">Port SL / Target ₹</span>
                <div className="flex gap-1">
                  <input placeholder="SL" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={combinedSl} onChange={(e) => setCombinedSl(e.target.value)} />
                  <input placeholder="Tgt" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={combinedTgt} onChange={(e) => setCombinedTgt(e.target.value)} />
                </div>
              </label>
              <label className="space-y-1">
                <div className="flex items-center justify-between text-muted-foreground">
                  <span>Port Trail</span>
                  <button
                    type="button"
                    className="text-[10px] underline hover:text-foreground"
                    onClick={() => setPortTrailMode(portTrailMode === 'RS' ? 'PCT' : 'RS')}
                  >
                    {portTrailMode === 'RS' ? '₹ Mode' : '% Mode'}
                  </button>
                </div>
                {portTrailMode === 'RS' ? (
                  <div className="flex gap-1">
                    <input placeholder="Trig₹" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={portTrailTrig} onChange={(e) => setPortTrailTrig(e.target.value)} />
                    <input placeholder="Step₹" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={portTrailStep} onChange={(e) => setPortTrailStep(e.target.value)} />
                  </div>
                ) : (
                  <div className="flex gap-1">
                    <input placeholder="Trig%" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={portTrailTrigPct} onChange={(e) => setPortTrailTrigPct(e.target.value)} />
                    <input placeholder="Lock%" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={portTrailFloorPct} onChange={(e) => setPortTrailFloorPct(e.target.value)} />
                  </div>
                )}
              </label>
            </div>
          </div>

          {/* Leg Builder */}
          <div className="space-y-1.5 overflow-x-auto">
            <div className="grid grid-cols-9 gap-1.5 text-[10px] text-muted-foreground px-0.5 min-w-[700px]">
              <span>Action</span>
              <span>Type</span>
              <span>Strike Mode</span>
              <span>Offset / ₹ / ×</span>
              <span>Lots</span>
              <span>Leg SL %</span>
              <span>Leg Tgt %</span>
              <span>Leg Trail %</span>
              <span />
            </div>
            {legs.map((leg, i) => {
              const mode = leg.strike_mode ?? 'offset'
              return (
                <div key={i} className="grid grid-cols-9 gap-1.5 text-xs items-center min-w-[700px]">
                  <select
                    className="h-8 rounded border border-border bg-background px-1.5"
                    value={leg.action}
                    onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, action: e.target.value as 'BUY' | 'SELL' } : l)))}
                  >
                    <option value="SELL">SELL</option>
                    <option value="BUY">BUY</option>
                  </select>
                  <select
                    className="h-8 rounded border border-border bg-background px-1.5"
                    value={leg.option_type}
                    onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, option_type: e.target.value as 'CE' | 'PE' } : l)))}
                  >
                    <option value="CE">CE</option>
                    <option value="PE">PE</option>
                  </select>
                  <select
                    className="h-8 rounded border border-border bg-background px-1.5"
                    value={mode}
                    onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, strike_mode: e.target.value as StockMockLegInput['strike_mode'] } : l)))}
                  >
                    <option value="offset">ATM Offset</option>
                    <option value="closest_premium">Closest ₹</option>
                    <option value="straddle_width">Straddle ×</option>
                    <option value="dte_pct_wing">DTE % Wing</option>
                  </select>
                  {mode === 'dte_pct_wing' ? (
                    <input
                      type="number"
                      step="0.25"
                      title="Base wing % at 0DTE (caps at 2.0%)"
                      className="h-8 rounded border border-border bg-background px-2"
                      value={leg.wing_base_pct ?? 1.75}
                      onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, wing_base_pct: Number(e.target.value), wing_dte_step_pct: l.wing_dte_step_pct ?? 0.25, wing_cap_pct: l.wing_cap_pct ?? 2.0 } : l)))}
                    />
                  ) : mode === 'closest_premium' ? (
                    <input
                      type="number"
                      className="h-8 rounded border border-border bg-background px-2"
                      value={leg.target_premium ?? 100}
                      onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, target_premium: Number(e.target.value) } : l)))}
                    />
                  ) : mode === 'straddle_width' ? (
                    <input
                      type="number"
                      step="0.25"
                      className="h-8 rounded border border-border bg-background px-2"
                      value={leg.straddle_width_mult ?? 1.0}
                      onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, straddle_width_mult: Number(e.target.value) } : l)))}
                    />
                  ) : (
                    <input
                      type="number"
                      step={underlying === 'BANKNIFTY' ? 100 : 50}
                      className="h-8 rounded border border-border bg-background px-2"
                      value={leg.strike_offset}
                      onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, strike_offset: Number(e.target.value) } : l)))}
                    />
                  )}
                  <input
                    type="number"
                    min={1}
                    className="h-8 rounded border border-border bg-background px-2"
                    value={leg.lots}
                    onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, lots: Math.max(1, Number(e.target.value)) } : l)))}
                  />
                  <input
                    type="number"
                    placeholder="Off"
                    className="h-8 rounded border border-border bg-background px-2"
                    value={leg.sl_pct ?? ''}
                    onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, sl_pct: e.target.value ? Number(e.target.value) : null } : l)))}
                  />
                  <input
                    type="number"
                    placeholder="Off"
                    className="h-8 rounded border border-border bg-background px-2"
                    value={leg.tgt_pct ?? ''}
                    onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, tgt_pct: e.target.value ? Number(e.target.value) : null } : l)))}
                  />
                  <div className="flex gap-1">
                    <input
                      type="number"
                      placeholder="Off"
                      className="w-2/3 h-8 rounded border border-border bg-background px-1.5"
                      value={(leg.trail_mode === 'PTS' ? leg.trail_pts : leg.trail_pct) ?? ''}
                      onChange={(e) => {
                        const val = e.target.value ? Number(e.target.value) : null
                        setLegs(legs.map((l, idx) => (idx === i ? (l.trail_mode === 'PTS' ? { ...l, trail_pts: val, trail_pct: null } : { ...l, trail_pct: val, trail_pts: null }) : l)))
                      }}
                    />
                    <button
                      type="button"
                      title="Toggle Leg TSL between % and ₹ pts"
                      className="w-1/3 h-8 rounded border border-border bg-muted px-1 text-[10px] font-medium"
                      onClick={() =>
                        setLegs(legs.map((l, idx) => (idx === i ? { ...l, trail_mode: l.trail_mode === 'PTS' ? 'PCT' : 'PTS', trail_pct: null, trail_pts: null } : l)))
                      }
                    >
                      {leg.trail_mode === 'PTS' ? '₹' : '%'}
                    </button>
                  </div>
                  <Button size="sm" variant="outline" onClick={() => setLegs(legs.filter((_, idx) => idx !== i))}>
                    Remove
                  </Button>
                </div>
              )
            })}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <div className="inline-flex rounded-md border border-border overflow-hidden">
                <button
                  type="button"
                  className={`px-2.5 py-1 text-[11px] font-medium ${backtestMode === 'intraday' ? 'bg-primary text-primary-foreground' : 'hover:bg-accent'}`}
                  onClick={() => setBacktestMode('intraday')}
                >
                  Intraday
                </button>
                <button
                  type="button"
                  className={`px-2.5 py-1 text-[11px] font-medium ${backtestMode === 'positional' ? 'bg-primary text-primary-foreground' : 'hover:bg-accent'}`}
                  onClick={() => setBacktestMode('positional')}
                >
                  Positional
                </button>
              </div>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={moveToCost} onChange={(e) => setMoveToCost(e.target.checked)} />
                Move SL to Cost on hit
              </label>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={useHistLots} onChange={(e) => setUseHistLots(e.target.checked)} />
                Historical Lot Sizes
              </label>
              <label className="flex items-center gap-1.5">
                <span className="text-muted-foreground">Comb SL %:</span>
                <input
                  type="number"
                  placeholder="Off"
                  className="w-16 h-7 rounded border border-border bg-background px-1.5"
                  value={combinedSlPct}
                  onChange={(e) => setCombinedSlPct(e.target.value)}
                />
              </label>
              <Button
                size="sm"
                variant="outline"
                onClick={() =>
                  setLegs([
                    ...legs,
                    { action: 'SELL', option_type: 'CE', strike_mode: 'offset', strike_offset: 0, lots: 1, sl_pct: 25, tgt_pct: null, trail_pct: null },
                  ])
                }
              >
                + Add Leg
              </Button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="outline" onClick={runHeatmap} disabled={hmLoading || legs.length === 0}>
                {hmLoading ? 'Sweeping…' : 'Run Heatmap'}
              </Button>
              <Button size="sm" onClick={run} disabled={loading || legs.length === 0}>
                {loading ? 'Running 1m Backtest…' : 'Run Backtest'}
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      {error && <div className="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-500">{error}</div>}
      {saveMsg && <div className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-600">{saveMsg}</div>}

      {/* Parameter Heatmap */}
      {heatmap && heatmap.has_data && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm">Parameter Heatmap (Entry Time × Leg SL %)</CardTitle>
            <CardDescription>{heatmap.sessions_loaded} filtered sessions swept locally (0 LLM tokens)</CardDescription>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-1.5 pr-2 text-left">Entry \ SL</th>
                  {(heatmap.sl_pcts ?? []).map((sl) => (
                    <th key={sl} className="py-1.5 px-2 text-right">{sl}%</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {heatmap.rows.map((row) => (
                  <tr key={row.entry_time} className="border-b border-border/40 last:border-0">
                    <td className="py-1.5 pr-2 font-medium tabular-nums">{row.entry_time}</td>
                    {row.cells.map((c) => {
                      const pos = c.net_pnl_rs >= 0
                      return (
                        <td
                          key={c.sl_pct}
                          className={`py-1.5 px-2 text-right tabular-nums ${pos ? 'bg-emerald-500/10 text-emerald-600' : 'bg-red-500/10 text-red-500'}`}
                        >
                          <div className="font-semibold">₹{c.net_pnl_rs.toLocaleString()}</div>
                          <div className="text-[10px] opacity-80">{c.win_rate_pct}% · S={c.sharpe}</div>
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}

      {/* Results */}
      {s && s.total_days > 0 && (
        <>
          <Card>
            <CardContent className="pt-4 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 flex-1 min-w-[220px]">
                <span className="text-muted-foreground whitespace-nowrap">Save as:</span>
                <input
                  className="h-8 flex-1 max-w-xs rounded border border-border bg-background px-2"
                  value={saveTitle}
                  onChange={(e) => setSaveTitle(e.target.value)}
                />
                <Button size="sm" variant="outline" onClick={saveToLibrary}>
                  Save to Backtest Library
                </Button>
              </div>
              {result?.skipped_by_regime ? (
                <span className="text-muted-foreground">Skipped by regime filters: {result.skipped_by_regime} days</span>
              ) : null}
            </CardContent>
          </Card>

          <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-2.5">
            {[
              { label: 'Net PnL', value: `₹${(s.net_pnl_rs ?? 0).toLocaleString()}`, cls: (s.net_pnl_rs ?? 0) >= 0 ? 'text-emerald-500' : 'text-red-500' },
              { label: 'Win Rate', value: `${s.win_rate_pct ?? 0}% (${s.win_days}/${s.total_days})`, cls: '' },
              { label: 'Expectancy / Day', value: `₹${(s.expectancy_rs ?? 0).toLocaleString()}`, cls: '' },
              { label: 'Max Drawdown', value: `₹${(s.max_drawdown_rs ?? 0).toLocaleString()}`, cls: 'text-red-500' },
              { label: 'Return / DD · PF', value: `${s.return_to_dd ?? '—'} · ${s.profit_factor ?? '—'}`, cls: '' },
              { label: 'Sharpe (ann.)', value: `${s.sharpe ?? '—'}`, cls: '' },
            ].map((k) => (
              <Card key={k.label}>
                <CardContent className="pt-3 pb-3">
                  <div className="text-[10px] text-muted-foreground">{k.label}</div>
                  <div className={`text-sm font-bold tabular-nums mt-0.5 ${k.cls}`}>{k.value}</div>
                </CardContent>
              </Card>
            ))}
          </div>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm">Equity Curve</CardTitle>
              <CardDescription>
                {result?.source} · Charges: ₹{(s.total_charges_rs ?? 0).toLocaleString()} · Avg Win ₹{(s.avg_win_rs ?? 0).toLocaleString()} / Avg Loss ₹{(s.avg_loss_rs ?? 0).toLocaleString()} · Streaks {s.max_win_streak}W / {s.max_loss_streak}L
              </CardDescription>
            </CardHeader>
            <CardContent>
              <EquitySvg curve={s.equity_curve ?? []} />
            </CardContent>
          </Card>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Day-of-Week Performance</CardTitle>
              </CardHeader>
              <CardContent>
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-border text-left text-muted-foreground">
                      <th className="py-1.5">Day</th>
                      <th className="py-1.5 text-right">Sessions</th>
                      <th className="py-1.5 text-right">Win %</th>
                      <th className="py-1.5 text-right">Avg PnL</th>
                      <th className="py-1.5 text-right">Total PnL</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(s.day_of_week ?? []).map((d) => (
                      <tr key={d.day} className="border-b border-border/40 last:border-0">
                        <td className="py-1.5 font-medium">{d.day}</td>
                        <td className="py-1.5 text-right tabular-nums">{d.days}</td>
                        <td className="py-1.5 text-right tabular-nums">{d.win_rate_pct}%</td>
                        <td className={`py-1.5 text-right tabular-nums ${d.avg_pnl_rs >= 0 ? 'text-emerald-500' : 'text-red-500'}`}>
                          ₹{d.avg_pnl_rs.toLocaleString()}
                        </td>
                        <td className={`py-1.5 text-right font-medium tabular-nums ${d.total_pnl_rs >= 0 ? 'text-emerald-500' : 'text-red-500'}`}>
                          ₹{d.total_pnl_rs.toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Monthly PnL</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-3 sm:grid-cols-4 gap-2 text-xs">
                  {(s.monthly_pnl ?? []).map((m) => (
                    <div
                      key={m.month}
                      className={`rounded border p-2 tabular-nums ${
                        m.pnl_rs >= 0 ? 'border-emerald-500/30 bg-emerald-500/10' : 'border-red-500/30 bg-red-500/10'
                      }`}
                    >
                      <div className="text-[10px] text-muted-foreground">{m.month}</div>
                      <div className={`font-semibold ${m.pnl_rs >= 0 ? 'text-emerald-500' : 'text-red-500'}`}>
                        ₹{m.pnl_rs.toLocaleString()}
                      </div>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm">Recent Sessions Log (Latest {result?.trades.length ?? 0})</CardTitle>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-border text-left text-muted-foreground">
                    <th className="py-1.5 pr-2">Date</th>
                    <th className="py-1.5 px-2">Exp (DTE)</th>
                    <th className="py-1.5 px-2 text-right">ATM</th>
                    <th className="py-1.5 px-2">Legs / Exit</th>
                    <th className="py-1.5 px-2 text-right">Net PnL</th>
                  </tr>
                </thead>
                <tbody>
                  {(result?.trades ?? []).slice(0, 40).map((t) => (
                    <tr key={t.date} className="border-b border-border/40 last:border-0">
                      <td className="py-1.5 pr-2 whitespace-nowrap tabular-nums">{t.date} ({t.weekday})</td>
                      <td className="py-1.5 px-2 whitespace-nowrap tabular-nums text-muted-foreground">{t.expiry} ({t.dte}d)</td>
                      <td className="py-1.5 px-2 text-right tabular-nums">{t.atm}</td>
                      <td className="py-1.5 px-2 text-[11px] text-muted-foreground">
                        {t.legs.map((l) => `${l.action[0]} ${l.strike}${l.option_type} ${l.entry_px}→${l.exit_px} (${l.reason} ${l.exit_time})`).join(' | ')}
                      </td>
                      <td className={`py-1.5 px-2 text-right font-semibold tabular-nums whitespace-nowrap ${t.net_pnl_rs >= 0 ? 'text-emerald-500' : 'text-red-500'}`}>
                        ₹{t.net_pnl_rs.toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  )
}
