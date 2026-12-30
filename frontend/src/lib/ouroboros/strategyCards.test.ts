import { describe, expect, it } from 'vitest'
import {
  cardModeFromAppMode,
  FLAGSHIP_STRATEGY_CARDS,
  formatCompactRupees,
  formatRupees,
  SKIP_FILTER_BENEFIT,
  strategyCardStatus,
  todayIstDate,
} from './strategyCards'

describe('strategyCards helpers', () => {
  it('maps the analyzer state to the mode pill and status', () => {
    expect(cardModeFromAppMode('analyzer')).toBe('PAPER / ANALYZER')
    expect(cardModeFromAppMode('live')).toBe('LIVE')
    expect(strategyCardStatus('PAPER / ANALYZER', null)).toBe('READY')
    expect(strategyCardStatus('PAPER / ANALYZER', 0)).toBe('RUNNING')
    expect(strategyCardStatus('LIVE', null)).toBe('PAUSED')
  })

  it('formats rupees in Indian style and lakhs for compact figures', () => {
    expect(formatRupees(12345, { signed: true })).toBe('+₹12,345')
    expect(formatRupees(-4200)).toBe('-₹4,200')
    expect(formatCompactRupees(2168086, { signed: true })).toBe('+₹21.68L')
    expect(formatCompactRupees(-768038, { signed: true })).toBe('-₹7.68L')
    expect(formatCompactRupees(0)).toBe('₹0')
  })

  it('reads today in IST, not the browser timezone', () => {
    expect(todayIstDate(new Date('2026-12-30T20:00:00Z'))).toBe('2026-12-31')
  })

  it('keeps the verified skip-filter pair consistent with the summary table', () => {
    const [primary, control] = FLAGSHIP_STRATEGY_CARDS
    expect(FLAGSHIP_STRATEGY_CARDS).toHaveLength(2)
    expect(primary.skipFilterEnabled).toBe(true)
    expect(control.skipFilterEnabled).toBe(false)
    expect(primary.edge.netPnlRs).toBe(SKIP_FILTER_BENEFIT.onNetRs)
    expect(control.edge.netPnlRs).toBe(SKIP_FILTER_BENEFIT.offNetRs)
    expect(SKIP_FILTER_BENEFIT.daysSkipped).toBe(
      SKIP_FILTER_BENEFIT.offDays - SKIP_FILTER_BENEFIT.onDays
    )
    expect(SKIP_FILTER_BENEFIT.backtestDeltaPnlRs).toBe(
      SKIP_FILTER_BENEFIT.onNetRs - SKIP_FILTER_BENEFIT.offNetRs
    )
  })
})
