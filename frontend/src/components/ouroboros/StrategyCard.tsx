import { ChevronDown, Lock, ShieldCheck } from 'lucide-react'
import { useId, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Progress } from '@/components/ui/progress'
import { MICRO } from '@/lib/classes'
import {
  formatCompactRupees,
  formatRupees,
  type StrategyCardConfig,
  type StrategyCardMode,
  type StrategyCardStatus,
} from '@/lib/ouroboros/strategyCards'
import { cn } from '@/lib/utils'

const STATUS_VARIANT = {
  READY: 'status-done',
  RUNNING: 'status-working',
  PAUSED: 'status-off',
  'SKIP DAY': 'status-warning',
} as const

export interface StrategyCardProps {
  config: StrategyCardConfig
  /** Derived from the live analyzer-mode state, never hard-coded. */
  mode: StrategyCardMode
  status: StrategyCardStatus
  todayPnlRs: number | null
  openLegs: number | null
  /** Share of the daily loss cushion already used, 0-100. Null until paper days exist. */
  cushionUsedPct?: number | null
}

/**
 * Read-only strategy snapshot for the Ouroboros page. Every number is either
 * verified backtest data from the config or a live paper figure; this card has
 * no order control and never calls an order endpoint.
 */
export function StrategyCard({
  config,
  mode,
  status,
  todayPnlRs,
  openLegs,
  cushionUsedPct = null,
}: StrategyCardProps) {
  const [rulesOpen, setRulesOpen] = useState(false)
  const [checkOpen, setCheckOpen] = useState(false)
  const titleId = useId()
  const checkId = useId()

  const hasPnl = todayPnlRs !== null
  const pnlTone =
    !hasPnl || todayPnlRs === 0 ? 'text-foreground' : todayPnlRs > 0 ? 'text-profit' : 'text-loss'
  const cushion = cushionUsedPct ?? 0
  const cushionTone = cushion >= 80 ? 'loss' : cushion >= 50 ? 'warning' : 'profit'
  const analyzerMode = mode === 'PAPER / ANALYZER'

  return (
    <article aria-labelledby={titleId} className="h-full">
      <Card className="h-full">
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle id={titleId} className="text-base">
                  {config.name}
                </CardTitle>
                <Badge variant={config.badgeTone}>{config.badge}</Badge>
              </div>
              <CardDescription>{config.subtitle}</CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={STATUS_VARIANT[status]}>{status}</Badge>
              <Badge variant={analyzerMode ? 'profit' : 'loss'}>{mode}</Badge>
            </div>
          </div>
        </CardHeader>

        <CardContent className="flex-1 space-y-4">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-4">
            <div>
              <dt className={MICRO}>Today&apos;s PnL</dt>
              <dd className={cn('mt-1 font-mono text-xl font-semibold tabular-nums', pnlTone)}>
                {todayPnlRs !== null ? formatRupees(todayPnlRs, { signed: true }) : '₹0'}
              </dd>
              <dd className="text-xs text-text-2">
                {hasPnl ? 'Paper / analyzer' : 'Waiting for paper run'}
              </dd>
            </div>

            <div>
              <dt className={MICRO}>Open Legs</dt>
              <dd className="mt-1 font-mono text-xl font-semibold tabular-nums text-foreground">
                {openLegs ?? 0}
              </dd>
              <dd className="text-xs text-text-2">
                {openLegs === null ? 'Waiting for paper run' : 'Open paper legs'}
              </dd>
            </div>

            <div className="col-span-2">
              <dt className={MICRO}>Backtest Edge</dt>
              <dd className="mt-1.5 flex flex-wrap items-baseline gap-x-2 gap-y-1 font-mono text-sm font-medium tabular-nums">
                <span className="text-profit">
                  {formatCompactRupees(config.edge.netPnlRs, { signed: true })}
                </span>
                <span aria-hidden="true" className="text-text-3">
                  ·
                </span>
                <span className="text-foreground">{config.edge.score}/100</span>
                <span aria-hidden="true" className="text-text-3">
                  ·
                </span>
                <span className="text-foreground">
                  {config.edge.oosSharpe.toFixed(2)} OOS Sharpe
                </span>
                <span aria-hidden="true" className="text-text-3">
                  ·
                </span>
                <span className="text-loss">{config.edge.maxDropLabel}</span>
              </dd>
              <dd className="mt-1 text-xs text-text-2">
                Saved backtest 2018–2026 · includes costs &amp; slippage
              </dd>
            </div>
          </dl>

          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className={MICRO}>Daily Loss Cushion</span>
              <span className="font-mono text-xs tabular-nums text-text-2">
                {cushionUsedPct === null
                  ? hasPnl && (todayPnlRs ?? 0) >= 0
                    ? 'No loss today · cushion intact'
                    : 'Full cushion · waiting for paper run'
                  : `${Math.round(cushion)}% used`}
              </span>
            </div>
            <Progress value={cushion} tone={cushionTone} aria-label="Daily loss cushion used" />
          </div>

          <Collapsible open={rulesOpen} onOpenChange={setRulesOpen}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <CollapsibleTrigger asChild>
                  <Button type="button" variant="outline" size="sm">
                    <ChevronDown
                      aria-hidden="true"
                      className={cn(
                        'transition-transform duration-150 motion-reduce:transition-none',
                        rulesOpen && 'rotate-180'
                      )}
                    />
                    {rulesOpen ? 'Hide Rules' : 'View Rules'}
                  </Button>
                </CollapsibleTrigger>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  aria-expanded={checkOpen}
                  aria-controls={checkId}
                  onClick={() => setCheckOpen((open) => !open)}
                >
                  <ShieldCheck aria-hidden="true" />
                  Open Analyzer Check
                </Button>
              </div>
              <span className="inline-flex items-center gap-1.5 text-xs font-medium text-text-2">
                <Lock className="size-3.5" aria-hidden="true" />
                {analyzerMode ? 'Analyzer Mode Locked' : 'Analyzer Mode Off'}
              </span>
            </div>

            {checkOpen && (
              <output
                id={checkId}
                className="mt-2 block border border-line bg-raised px-3 py-2 text-xs text-text-2"
              >
                {analyzerMode
                  ? 'Analyzer check: PAPER / ANALYZER mode is active. This card is read-only and has no live order trigger.'
                  : 'Analyzer check: LIVE mode is active. This card stays paused and has no live order trigger; switch to Analyzer mode before paper runs.'}
              </output>
            )}

            <CollapsibleContent className="mt-3 border-t border-line pt-3">
              <dl className="space-y-3 text-sm">
                <div>
                  <dt className={MICRO}>Calendar Router</dt>
                  <dd className="mt-1 text-text-2">
                    <ul className="space-y-1">
                      {config.rules.calendar.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  </dd>
                </div>
                <div>
                  <dt className={MICRO}>Skip Rule</dt>
                  <dd className="mt-1 text-text-2">{config.rules.skip}</dd>
                </div>
                <div>
                  <dt className={MICRO}>Set Timings</dt>
                  <dd className="mt-1 text-text-2">{config.rules.timing}</dd>
                </div>
                <div>
                  <dt className={MICRO}>Stops &amp; Exits</dt>
                  <dd className="mt-1 text-text-2">{config.rules.exits}</dd>
                </div>
              </dl>
            </CollapsibleContent>
          </Collapsible>
        </CardContent>
      </Card>
    </article>
  )
}
