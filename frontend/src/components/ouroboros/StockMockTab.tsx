import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  fetchStockMockMeta,
  runStockMockBacktest,
  type StockMockLegInput,
  type StockMockMetaItem,
  type StockMockResponse,
} from '@/api/ouroboros'

const PRESETS: Record<string, { label: string; legs: StockMockLegInput[]; moveToCost: boolean }> = {
  straddle: {
    label: '9:20 Short Straddle',
    moveToCost: false,
    legs: [
      { action: 'SELL', option_type: 'CE', strike_offset: 0, lots: 1, sl_pct: 25, tgt_pct: null },
      { action: 'SELL', option_type: 'PE', strike_offset: 0, lots: 1, sl_pct: 25, tgt_pct: null },
    ],
  },
  strangle: {
    label: 'Short Strangle (±200)',
    moveToCost: true,
    legs: [
      { action: 'SELL', option_type: 'CE', strike_offset: 200, lots: 1, sl_pct: 30, tgt_pct: null },
      { action: 'SELL', option_type: 'PE', strike_offset: -200, lots: 1, sl_pct: 30, tgt_pct: null },
    ],
  },
  iron_fly: {
    label: 'Iron Fly (±300 wings)',
    moveToCost: false,
    legs: [
      { action: 'BUY', option_type: 'CE', strike_offset: 300, lots: 1, sl_pct: null, tgt_pct: null },
      { action: 'BUY', option_type: 'PE', strike_offset: -300, lots: 1, sl_pct: null, tgt_pct: null },
      { action: 'SELL', option_type: 'CE', strike_offset: 0, lots: 1, sl_pct: 30, tgt_pct: null },
      { action: 'SELL', option_type: 'PE', strike_offset: 0, lots: 1, sl_pct: 30, tgt_pct: null },
    ],
  },
  iron_condor: {
    label: 'Iron Condor (±150/±350)',
    moveToCost: false,
    legs: [
      { action: 'BUY', option_type: 'CE', strike_offset: 350, lots: 1, sl_pct: null, tgt_pct: null },
      { action: 'BUY', option_type: 'PE', strike_offset: -350, lots: 1, sl_pct: null, tgt_pct: null },
      { action: 'SELL', option_type: 'CE', strike_offset: 150, lots: 1, sl_pct: 35, tgt_pct: null },
      { action: 'SELL', option_type: 'PE', strike_offset: -150, lots: 1, sl_pct: 35, tgt_pct: null },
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
  const [slippagePct, setSlippagePct] = useState('0.5')
  const [chargesPerLeg, setChargesPerLeg] = useState('40')
  const [combinedSl, setCombinedSl] = useState('')
  const [combinedTgt, setCombinedTgt] = useState('')
  const [moveToCost, setMoveToCost] = useState(false)
  const [expiryOnly, setExpiryOnly] = useState(false)
  const [legs, setLegs] = useState<StockMockLegInput[]>(PRESETS.straddle.legs)

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<StockMockResponse | null>(null)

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
  }

  const run = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await runStockMockBacktest({
        underlying,
        start_date: startDate,
        end_date: endDate,
        entry_time: entryTime,
        exit_time: exitTime,
        legs,
        expiry_only: expiryOnly,
        move_sl_to_cost: moveToCost,
        combined_sl_rs: combinedSl ? Number(combinedSl) : null,
        combined_target_rs: combinedTgt ? Number(combinedTgt) : null,
        slippage_pct: Number(slippagePct) || 0,
        charges_per_leg_rs: Number(chargesPerLeg) || 0,
      })
      setResult(res)
      if (res.error) setError(res.error)
    } catch (e) {
      setError(String(e))
    } finally {
      setLoading(false)
    }
  }

  const s = result?.summary

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold">No-Code Options Backtester (StockMock-Style)</h2>
          <p className="text-xs text-muted-foreground">
            Test any straddle, strangle, iron fly, or iron condor on real 1-minute NFO options Parquet data — zero Python required.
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

      <Card>
        <CardContent className="pt-4 space-y-3">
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
              <span className="text-muted-foreground">Slippage %</span>
              <input type="number" step="0.1" className="w-full h-8 rounded border border-border bg-background px-2" value={slippagePct} onChange={(e) => setSlippagePct(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Charges/Leg ₹</span>
              <input type="number" className="w-full h-8 rounded border border-border bg-background px-2" value={chargesPerLeg} onChange={(e) => setChargesPerLeg(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Port SL / Tgt ₹</span>
              <div className="flex gap-1">
                <input placeholder="SL" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={combinedSl} onChange={(e) => setCombinedSl(e.target.value)} />
                <input placeholder="Tgt" className="w-1/2 h-8 rounded border border-border bg-background px-1.5" value={combinedTgt} onChange={(e) => setCombinedTgt(e.target.value)} />
              </div>
            </label>
          </div>

          <div className="space-y-1.5">
            <div className="grid grid-cols-7 gap-1.5 text-[10px] text-muted-foreground px-0.5">
              <span>Action</span>
              <span>Type</span>
              <span>ATM Offset (pts)</span>
              <span>Lots</span>
              <span>Leg SL %</span>
              <span>Leg Target %</span>
              <span />
            </div>
            {legs.map((leg, i) => (
              <div key={i} className="grid grid-cols-7 gap-1.5 text-xs items-center">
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
                <input
                  type="number"
                  step={underlying === 'BANKNIFTY' ? 100 : 50}
                  className="h-8 rounded border border-border bg-background px-2"
                  value={leg.strike_offset}
                  onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, strike_offset: Number(e.target.value) } : l)))}
                />
                <input
                  type="number"
                  min={1}
                  className="h-8 rounded border border-border bg-background px-2"
                  value={leg.lots}
                  onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, lots: Math.max(1, Number(e.target.value)) } : l)))}
                />
                <input
                  type="number"
                  placeholder="None"
                  className="h-8 rounded border border-border bg-background px-2"
                  value={leg.sl_pct ?? ''}
                  onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, sl_pct: e.target.value ? Number(e.target.value) : null } : l)))}
                />
                <input
                  type="number"
                  placeholder="None"
                  className="h-8 rounded border border-border bg-background px-2"
                  value={leg.tgt_pct ?? ''}
                  onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, tgt_pct: e.target.value ? Number(e.target.value) : null } : l)))}
                />
                <Button size="sm" variant="outline" onClick={() => setLegs(legs.filter((_, idx) => idx !== i))}>
                  Remove
                </Button>
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="flex items-center gap-4 text-xs">
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={moveToCost} onChange={(e) => setMoveToCost(e.target.checked)} />
                Move SL to Cost on hit
              </label>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={expiryOnly} onChange={(e) => setExpiryOnly(e.target.checked)} />
                Expiry Day only
              </label>
              <Button
                size="sm"
                variant="outline"
                onClick={() => setLegs([...legs, { action: 'SELL', option_type: 'CE', strike_offset: 0, lots: 1, sl_pct: 25, tgt_pct: null }])}
              >
                + Add Leg
              </Button>
            </div>
            <Button size="sm" onClick={run} disabled={loading || legs.length === 0}>
              {loading ? 'Running 1m Backtest…' : 'Run Backtest'}
            </Button>
          </div>
        </CardContent>
      </Card>

      {error && <div className="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-500">{error}</div>}

      {s && s.total_days > 0 && (
        <>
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
