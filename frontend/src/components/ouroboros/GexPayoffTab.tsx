import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  fetchGexSnapshot,
  fetchTemplatePlan,
  runPayoffAnalysis,
  type GexSnapshotResponse,
  type PayoffAnalysisResponse,
  type PayoffLegInput,
  type StrategyTemplatePlan,
} from '@/api/ouroboros'

function GexBarChart({ strikes, spot }: { strikes: GexSnapshotResponse['strikes']; spot: number }) {
  if (!strikes.length) return null
  const maxAbs = Math.max(...strikes.map((s) => Math.abs(s.net_gex_cr)), 1)
  const w = 720
  const h = 190
  const midY = h / 2
  const barW = Math.max(8, (w - 40) / strikes.length - 3)
  return (
    <svg viewBox={`0 0 ${w} ${h + 24}`} className="w-full h-56 overflow-visible">
      <line x1={20} x2={w - 20} y1={midY} y2={midY} stroke="currentColor" opacity="0.25" />
      {strikes.map((s, i) => {
        const x = 20 + i * ((w - 40) / strikes.length)
        const barH = (Math.abs(s.net_gex_cr) / maxAbs) * (midY - 14)
        const y = s.net_gex_cr >= 0 ? midY - barH : midY
        const fill = s.net_gex_cr >= 0 ? '#22c55e' : '#ef4444'
        const isAtm = Math.abs(s.strike - spot) === Math.min(...strikes.map((k) => Math.abs(k.strike - spot)))
        return (
          <g key={s.strike}>
            <rect x={x} y={y} width={barW} height={Math.max(1.5, barH)} fill={fill} opacity={isAtm ? 1 : 0.78} rx={2}>
              <title>{`${s.strike}: Net GEX ${s.net_gex_cr} Cr (CE OI ${s.ce_oi.toLocaleString()}, PE OI ${s.pe_oi.toLocaleString()})`}</title>
            </rect>
            {i % 3 === 0 && (
              <text x={x + barW / 2} y={h + 14} textAnchor="middle" className="fill-muted-foreground text-[9px]">
                {s.strike}
              </text>
            )}
          </g>
        )
      })}
    </svg>
  )
}

function IvSkewChart({ strikes }: { strikes: GexSnapshotResponse['strikes'] }) {
  const ivs = strikes.flatMap((s) => [s.ce_iv, s.pe_iv]).filter((v): v is number => v != null)
  if (ivs.length < 2) return <div className="text-xs text-muted-foreground py-6 text-center">IV skew unavailable.</div>
  const minIv = Math.max(0, Math.min(...ivs) - 1)
  const maxIv = Math.max(...ivs) + 1
  const span = maxIv - minIv || 1
  const w = 720
  const h = 150
  const xOf = (i: number) => 28 + (i / Math.max(strikes.length - 1, 1)) * (w - 48)
  const yOf = (v: number) => 12 + (1 - (v - minIv) / span) * (h - 28)
  const cePts = strikes
    .map((s, i) => (s.ce_iv != null ? `${xOf(i).toFixed(1)},${yOf(s.ce_iv).toFixed(1)}` : null))
    .filter(Boolean)
    .join(' ')
  const pePts = strikes
    .map((s, i) => (s.pe_iv != null ? `${xOf(i).toFixed(1)},${yOf(s.pe_iv).toFixed(1)}` : null))
    .filter(Boolean)
    .join(' ')
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-40 overflow-visible">
      <text x={22} y={16} textAnchor="end" className="fill-muted-foreground text-[9px]">{maxIv.toFixed(1)}%</text>
      <text x={22} y={h - 16} textAnchor="end" className="fill-muted-foreground text-[9px]">{minIv.toFixed(1)}%</text>
      {cePts && <polyline fill="none" stroke="#22c55e" strokeWidth="2" points={cePts} />}
      {pePts && <polyline fill="none" stroke="#ef4444" strokeWidth="2" points={pePts} />}
    </svg>
  )
}

function PayoffSvg({ curve, breakevens }: { curve: { price: number; pnl: number }[]; breakevens: number[] }) {
  if (curve.length < 2) return null
  const pnls = curve.map((c) => c.pnl)
  const minP = Math.min(...pnls, -1000)
  const maxP = Math.max(...pnls, 1000)
  const span = maxP - minP || 1
  const w = 680
  const h = 190
  const xOf = (i: number) => 36 + (i / (curve.length - 1)) * (w - 52)
  const yOf = (v: number) => 12 + (1 - (v - minP) / span) * (h - 32)
  const zeroY = yOf(0)
  const pts = curve.map((c, i) => `${xOf(i).toFixed(1)},${yOf(c.pnl).toFixed(1)}`).join(' ')
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-52 overflow-visible">
      <line x1={36} x2={w - 16} y1={zeroY} y2={zeroY} stroke="currentColor" opacity="0.3" strokeDasharray="4 3" />
      <polyline fill="none" stroke="#3b82f6" strokeWidth="2.2" points={pts} />
      <text x={32} y={16} textAnchor="end" className="fill-emerald-500 text-[9px]">₹{Math.round(maxP).toLocaleString()}</text>
      <text x={32} y={h - 20} textAnchor="end" className="fill-red-500 text-[9px]">₹{Math.round(minP).toLocaleString()}</text>
      <text x={36} y={h - 4} className="fill-muted-foreground text-[9px]">{curve[0].price}</text>
      <text x={w - 16} y={h - 4} textAnchor="end" className="fill-muted-foreground text-[9px]">{curve[curve.length - 1].price}</text>
      {breakevens.length > 0 && (
        <text x={w / 2} y={h - 4} textAnchor="middle" className="fill-muted-foreground text-[9px]">
          BE: {breakevens.join(' / ')}
        </text>
      )}
    </svg>
  )
}

export default function GexPayoffTab() {
  const [underlying, setUnderlying] = useState('NIFTY')
  const [expiry, setExpiry] = useState<string>('')
  const [gex, setGex] = useState<GexSnapshotResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [spot, setSpot] = useState('25500')
  const [dte, setDte] = useState('5')
  const [lotSize, setLotSize] = useState('75')
  const [combinedSl, setCombinedSl] = useState('5000')
  const [combinedTgt, setCombinedTgt] = useState('10000')
  const [legs, setLegs] = useState<PayoffLegInput[]>([
    { action: 'BUY', option_type: 'CE', strike: 25800, lots: 1, premium: 25, iv: 13.5 },
    { action: 'BUY', option_type: 'PE', strike: 25200, lots: 1, premium: 28, iv: 14.5 },
    { action: 'SELL', option_type: 'CE', strike: 25500, lots: 1, premium: 120, iv: 13.2 },
    { action: 'SELL', option_type: 'PE', strike: 25500, lots: 1, premium: 118, iv: 13.4 },
  ])
  const [payoff, setPayoff] = useState<PayoffAnalysisResponse | null>(null)
  const [plan, setPlan] = useState<StrategyTemplatePlan | null>(null)

  const loadGex = async (sym: string, exp?: string) => {
    setLoading(true)
    setError(null)
    try {
      const data = await fetchGexSnapshot(sym, exp)
      setGex(data)
      if (data.has_data) {
        if (data.spot) setSpot(String(Math.round(data.spot)))
        if (data.dte != null) setDte(String(Math.max(data.dte, 1)))
        if (data.lot_size) setLotSize(String(data.lot_size))
        if (data.expiry_date) setExpiry(data.expiry_date)
      }
    } catch (e) {
      setError(String(e))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadGex(underlying)
  }, [underlying])

  const calcPayoff = async () => {
    setError(null)
    try {
      const res = await runPayoffAnalysis({
        spot: Number(spot),
        expiry_days: Number(dte),
        lot_size: Number(lotSize),
        combined_sl_rs: combinedSl ? Number(combinedSl) : null,
        combined_target_rs: combinedTgt ? Number(combinedTgt) : null,
        legs,
      })
      setPayoff(res)
    } catch (e) {
      setError(String(e))
    }
  }

  const loadTemplate = async (templateId: string) => {
    const step = underlying === 'BANKNIFTY' ? 100 : 50
    try {
      const p = await fetchTemplatePlan(templateId, Number(spot) || 25500, step, 1, Number(lotSize) || 75)
      setPlan(p)
    } catch (e) {
      setError(String(e))
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold">IV, Greeks, GEX & Payoff Desk</h2>
          <p className="text-xs text-muted-foreground">
            Gamma Exposure, IV Skew, Max Pain, lognormal POP & hedge-first execution templates (dry-run only).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            className="h-8 rounded-md border border-border bg-background px-2 text-xs"
            value={underlying}
            onChange={(e) => {
              setExpiry('')
              setUnderlying(e.target.value)
            }}
          >
            <option value="NIFTY">NIFTY</option>
            <option value="BANKNIFTY">BANKNIFTY</option>
            <option value="FINNIFTY">FINNIFTY</option>
          </select>
          {gex?.available_expiries && gex.available_expiries.length > 0 && (
            <select
              className="h-8 rounded-md border border-border bg-background px-2 text-xs"
              value={expiry}
              onChange={(e) => {
                setExpiry(e.target.value)
                loadGex(underlying, e.target.value)
              }}
            >
              {gex.available_expiries.map((exp) => (
                <option key={exp} value={exp}>{exp}</option>
              ))}
            </select>
          )}
          <Button size="sm" variant="outline" onClick={() => loadGex(underlying, expiry)} disabled={loading}>
            {loading ? 'Loading…' : 'Reload'}
          </Button>
        </div>
      </div>

      {error && <div className="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-500">{error}</div>}

      {gex && !gex.has_data && (
        <Card>
          <CardContent className="py-8 text-center text-xs text-muted-foreground">{gex.message}</CardContent>
        </Card>
      )}

      {gex && gex.has_data && gex.summary && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-2.5">
            {[
              { label: 'Spot / DTE', value: `${gex.spot?.toLocaleString()} (${gex.dte}d)` },
              { label: 'ATM IV', value: gex.summary.atm_iv != null ? `${gex.summary.atm_iv}%` : '—' },
              { label: '25Δ Skew (PE-CE)', value: gex.summary.skew_25d != null ? `${gex.summary.skew_25d > 0 ? '+' : ''}${gex.summary.skew_25d}%` : '—' },
              { label: 'Net GEX', value: `${gex.summary.total_net_gex_cr >= 0 ? '+' : ''}${gex.summary.total_net_gex_cr} Cr` },
              { label: 'Max Pain / PCR', value: `${gex.summary.max_pain ?? '—'} · ${gex.summary.pcr_oi ?? '—'}` },
              { label: 'Call / Put Wall', value: `${gex.summary.call_wall ?? '—'} / ${gex.summary.put_wall ?? '—'}` },
            ].map((k) => (
              <Card key={k.label}>
                <CardContent className="pt-3 pb-3">
                  <div className="text-[10px] text-muted-foreground">{k.label}</div>
                  <div className="text-sm font-semibold tabular-nums mt-0.5">{k.value}</div>
                </CardContent>
              </Card>
            ))}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Net Gamma Exposure (GEX) by Strike</CardTitle>
                <CardDescription>
                  {gex.summary.gamma_regime} · Flip: {gex.summary.gamma_flip ?? '—'} · As of {gex.trading_date}
                </CardDescription>
              </CardHeader>
              <CardContent>
                <GexBarChart strikes={gex.strikes} spot={gex.spot ?? 0} />
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">IV Skew Curve (CE green · PE red)</CardTitle>
                <CardDescription>
                  CE 25Δ: {gex.summary.ce_25d_iv ?? '—'}% · PE 25Δ: {gex.summary.pe_25d_iv ?? '—'}% · {gex.source}
                </CardDescription>
              </CardHeader>
              <CardContent>
                <IvSkewChart strikes={gex.strikes} />
              </CardContent>
            </Card>
          </div>
        </>
      )}

      {/* POP & Combined SL Payoff Calculator */}
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm">Multi-Leg POP & Combined SL Monitor</CardTitle>
          <CardDescription>Lognormal Black-Scholes Probability of Profit, combined Greeks & spread-level SL check.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="grid grid-cols-2 md:grid-cols-5 gap-2 text-xs">
            <label className="space-y-1">
              <span className="text-muted-foreground">Spot</span>
              <input className="w-full h-8 rounded border border-border bg-background px-2" value={spot} onChange={(e) => setSpot(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">DTE (days)</span>
              <input className="w-full h-8 rounded border border-border bg-background px-2" value={dte} onChange={(e) => setDte(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Lot Size</span>
              <input className="w-full h-8 rounded border border-border bg-background px-2" value={lotSize} onChange={(e) => setLotSize(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Combined SL (₹)</span>
              <input className="w-full h-8 rounded border border-border bg-background px-2" value={combinedSl} onChange={(e) => setCombinedSl(e.target.value)} />
            </label>
            <label className="space-y-1">
              <span className="text-muted-foreground">Combined Target (₹)</span>
              <input className="w-full h-8 rounded border border-border bg-background px-2" value={combinedTgt} onChange={(e) => setCombinedTgt(e.target.value)} />
            </label>
          </div>

          <div className="space-y-1.5">
            {legs.map((leg, i) => (
              <div key={i} className="grid grid-cols-6 gap-1.5 text-xs items-center">
                <select
                  className="h-8 rounded border border-border bg-background px-1.5"
                  value={leg.action}
                  onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, action: e.target.value as 'BUY' | 'SELL' } : l)))}
                >
                  <option value="BUY">BUY</option>
                  <option value="SELL">SELL</option>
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
                  className="h-8 rounded border border-border bg-background px-2"
                  value={leg.strike}
                  onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, strike: Number(e.target.value) } : l)))}
                />
                <input
                  type="number"
                  className="h-8 rounded border border-border bg-background px-2"
                  placeholder="Premium"
                  value={leg.premium}
                  onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, premium: Number(e.target.value) } : l)))}
                />
                <input
                  type="number"
                  step="0.5"
                  className="h-8 rounded border border-border bg-background px-2"
                  placeholder="IV %"
                  value={leg.iv}
                  onChange={(e) => setLegs(legs.map((l, idx) => (idx === i ? { ...l, iv: Number(e.target.value) } : l)))}
                />
                <Button size="sm" variant="outline" onClick={() => setLegs(legs.filter((_, idx) => idx !== i))}>
                  Remove
                </Button>
              </div>
            ))}
          </div>

          <div className="flex gap-2">
            <Button size="sm" onClick={calcPayoff}>Analyze Payoff & POP</Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => setLegs([...legs, { action: 'SELL', option_type: 'CE', strike: Number(spot) || 25500, lots: 1, premium: 100, iv: 13.5 }])}
            >
              + Add Leg
            </Button>
          </div>

          {payoff && !payoff.error && (
            <div className="space-y-3 pt-2 border-t border-border">
              <div className="grid grid-cols-2 md:grid-cols-5 gap-2 text-xs">
                <div className="rounded border border-border p-2">
                  <div className="text-muted-foreground">POP</div>
                  <div className="text-base font-bold text-emerald-500 tabular-nums">{payoff.pop_pct}%</div>
                </div>
                <div className="rounded border border-border p-2">
                  <div className="text-muted-foreground">Net Credit</div>
                  <div className="text-base font-bold tabular-nums">₹{payoff.net_credit_rs.toLocaleString()}</div>
                </div>
                <div className="rounded border border-border p-2">
                  <div className="text-muted-foreground">Max Profit</div>
                  <div className="text-base font-bold text-emerald-500 tabular-nums">
                    {payoff.unlimited_profit ? 'Unlimited' : `₹${payoff.max_profit_rs?.toLocaleString()}`}
                  </div>
                </div>
                <div className="rounded border border-border p-2">
                  <div className="text-muted-foreground">Max Loss</div>
                  <div className="text-base font-bold text-red-500 tabular-nums">
                    {payoff.unlimited_loss ? 'Unlimited' : `₹${payoff.max_loss_rs?.toLocaleString()}`}
                  </div>
                </div>
                <div className="rounded border border-border p-2">
                  <div className="text-muted-foreground">Theta / Vega</div>
                  <div className="text-sm font-semibold tabular-nums">
                    ₹{payoff.greeks.theta_per_day_rs}/d · ₹{payoff.greeks.vega_per_1pct_rs}
                  </div>
                </div>
              </div>
              <PayoffSvg curve={payoff.payoff_curve} breakevens={payoff.breakevens} />
            </div>
          )}
        </CardContent>
      </Card>

      {/* Hedge-First Execution Priority Templates */}
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm">Reusable Hedge-First Execution Templates (Dry-Run Preview)</CardTitle>
          <CardDescription>Always queues BUY protective wings (Priority 1) before SELL short legs (Priority 2).</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap gap-2">
            {[
              { id: 'iron_condor', label: 'Iron Condor' },
              { id: 'iron_fly', label: 'Iron Fly' },
              { id: 'short_straddle', label: 'Short Straddle' },
              { id: 'short_strangle', label: 'Short Strangle' },
            ].map((t) => (
              <Button key={t.id} size="sm" variant="outline" onClick={() => loadTemplate(t.id)}>
                {t.label}
              </Button>
            ))}
          </div>
          {plan && (
            <div className="rounded-md border border-border p-3 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold">{plan.name} · ATM {plan.atm_strike}</span>
                <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-600">DRY-RUN ONLY</span>
              </div>
              <table className="w-full">
                <thead>
                  <tr className="text-left text-muted-foreground border-b border-border">
                    <th className="py-1">Seq</th>
                    <th className="py-1">Priority</th>
                    <th className="py-1">Role</th>
                    <th className="py-1">Action</th>
                    <th className="py-1">Option</th>
                    <th className="py-1 text-right">Qty</th>
                  </tr>
                </thead>
                <tbody>
                  {plan.legs.map((l) => (
                    <tr key={l.seq} className="border-b border-border/40 last:border-0">
                      <td className="py-1 tabular-nums">{l.seq}</td>
                      <td className="py-1">P{l.priority}</td>
                      <td className="py-1">{l.role}</td>
                      <td className={`py-1 font-medium ${l.action === 'BUY' ? 'text-emerald-500' : 'text-red-500'}`}>{l.action}</td>
                      <td className="py-1 tabular-nums">{l.strike} {l.option_type}</td>
                      <td className="py-1 text-right tabular-nums">{l.qty}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="text-[11px] text-muted-foreground">{plan.safety_note}</div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
