import { useId } from 'react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { MICRO } from '@/lib/classes'
import {
  formatCompactRupees,
  formatCount,
  formatRupees,
  SKIP_FILTER_BENEFIT,
} from '@/lib/ouroboros/strategyCards'

export interface LivePaperSkipStats {
  daysSkipped: number
  pnlSavedRs: number
}

export interface SkipFilterBenefitProps {
  /** Real paper log totals from the authenticated live-summary endpoint, when any exist. */
  livePaper: LivePaperSkipStats | null
}

/**
 * Side-by-side filter ON vs OFF strip under the two Flagship cards.
 * Backtest figures come from the saved v3 tearsheet; live paper figures only
 * ever come from the authenticated paper log, never estimated.
 */
export function SkipFilterBenefit({ livePaper }: SkipFilterBenefitProps) {
  const titleId = useId()
  const data = SKIP_FILTER_BENEFIT

  return (
    <Card role="region" aria-labelledby={titleId}>
      <CardHeader>
        <CardTitle id={titleId} className="text-base">
          Skip-Filter Benefit — Filter ON vs OFF
        </CardTitle>
        <CardDescription>
          Same Flagship v3 rules and timings; only the −1 SD skip filter differs.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <dt className={MICRO}>Days Skipped</dt>
            <dd className="mt-1 font-mono text-lg font-semibold tabular-nums text-foreground">
              {formatCount(data.daysSkipped)} days
            </dd>
            <dd className="mt-1 text-xs leading-5 text-text-2">
              {formatCount(data.offDays)} trading days with the filter OFF vs{' '}
              {formatCount(data.onDays)} with it ON.
            </dd>
          </div>

          <div>
            <dt className={MICRO}>Live Paper Δ PnL</dt>
            <dd
              className={
                livePaper
                  ? 'mt-1 font-mono text-lg font-semibold tabular-nums text-profit'
                  : 'mt-1 text-sm font-medium text-text-2'
              }
            >
              {livePaper
                ? formatRupees(livePaper.pnlSavedRs, { signed: true })
                : 'Waiting for paper days'}
            </dd>
            <dd className="mt-1 text-xs leading-5 text-text-2">
              {livePaper
                ? `Paper log so far: ${formatCount(livePaper.daysSkipped)} skips recorded.`
                : 'No paper days saved yet; this stays empty until the paper run records real days.'}
            </dd>
          </div>

          <div>
            <dt className={MICRO}>Worst Day Saved</dt>
            <dd className="mt-1 font-mono text-lg font-semibold tabular-nums text-foreground">
              {formatCompactRupees(data.worstDaySavedRs)}
            </dd>
            <dd className="mt-1 text-xs leading-5 text-text-2">
              Worst day is the same either way: {formatRupees(data.worstDayRs)}.
            </dd>
          </div>

          <div>
            <dt className={MICRO}>Backtest Δ PnL</dt>
            <dd className="mt-1 font-mono text-lg font-semibold tabular-nums text-loss">
              {formatCompactRupees(data.backtestDeltaPnlRs, { signed: true })}
            </dd>
            <dd className="mt-1 text-xs leading-5 text-text-2">
              Filter ON {formatCompactRupees(data.onNetRs, { signed: true })} vs OFF{' '}
              {formatCompactRupees(data.offNetRs, { signed: true })}. Max drop{' '}
              {formatCompactRupees(data.onMaxDropRs)} vs {formatCompactRupees(data.offMaxDropRs)},
              score {data.onScore} vs {data.offScore}, Sharpe {data.onSharpe.toFixed(2)} vs{' '}
              {data.offSharpe.toFixed(2)}.
            </dd>
          </div>
        </dl>

        <p className="mt-4 border-t border-line pt-2 text-xs leading-5 text-text-2">
          Backtest source: saved Flagship v3 results, 10 Oct 2018 to 10 Dec 2026, ₹10L reference
          capital, costs and slippage included. Live paper figures appear only after real paper days
          are recorded.
        </p>
      </CardContent>
    </Card>
  )
}
