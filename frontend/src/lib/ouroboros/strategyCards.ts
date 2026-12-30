import type { AppMode } from '@/stores/themeStore'

export type StrategyCardStatus = 'READY' | 'RUNNING' | 'PAUSED' | 'SKIP DAY'
export type StrategyCardMode = 'PAPER / ANALYZER' | 'LIVE'

export interface StrategyBacktestEdge {
  netPnlRs: number
  score: number
  oosSharpe: number
  maxDropLabel: string
}

export interface StrategyRules {
  calendar: string[]
  skip: string
  timing: string
  exits: string
}

export interface StrategyCardConfig {
  id: string
  name: string
  subtitle: string
  badge: string
  badgeTone: 'accent' | 'outline'
  kind: 'primary' | 'control'
  skipFilterEnabled: boolean
  edge: StrategyBacktestEdge
  rules: StrategyRules
}

const CALENDAR_ROUTER = [
  'Bank Nifty monthly expiry day → trade Bank Nifty.',
  'Otherwise nearest expiry: Nifty first, then Sensex, then Bank Nifty (0DTE before 1DTE).',
  'No expiry that week? Friday → Nifty, Monday → Nifty (Monday is never skipped).',
]

const SET_TIMINGS =
  'Entries at 09:24, 11:15 and 13:15 IST · every position exits at 15:14 IST. On a Friday Nifty front-load day (Tuesday weekly expiry) only 09:24 is used, with a larger entry.'

const STOPS_AND_EXITS =
  'Flat stop-loss 25% / 35% / 35% across the three entries · a stopped leg moves to cost and may re-enter once · no profit-target cap.'

/**
 * Verified figures, reviewed 2026-12-30:
 * - Primary: research-lab/runs/ouroboros_flagship_0dte/LOCKED_SPEC_V3_INTRADAY.md and
 *   step7_final_tuefri_summary.json (`v3_tue_fri_front`, score 86).
 * - Control: research-lab/runs/ouroboros_flagship_0dte/step7_v3_tearsheet.json
 *   (`v3_25_35_35_NO_SKIP_FriFront`: net 29,36,124, max drop 1,53,433, score 81, OOS 2.19).
 * Never edit a figure without re-running the backtest and updating its source.
 */
export const FLAGSHIP_STRATEGY_CARDS: StrategyCardConfig[] = [
  {
    id: 'flagship-v3-skip-on',
    name: 'Ouroboros Flagship',
    subtitle: 'Intraday 0DTE/1DTE · With -1 SD Skip Filter',
    badge: 'Locked Primary',
    badgeTone: 'accent',
    kind: 'primary',
    skipFilterEnabled: true,
    edge: {
      netPnlRs: 2_168_086,
      score: 86,
      oosSharpe: 2.67,
      maxDropLabel: '-5.36% Max Drop',
    },
    rules: {
      calendar: CALENDAR_ROUTER,
      skip: 'Skip the whole day if Nifty fell 1 standard deviation or more yesterday (measured over the past 20 days).',
      timing: SET_TIMINGS,
      exits: STOPS_AND_EXITS,
    },
  },
  {
    id: 'flagship-v3-skip-off',
    name: 'Ouroboros Flagship',
    subtitle: 'Intraday 0DTE/1DTE · No Skip Filter',
    badge: 'Control / Benchmark',
    badgeTone: 'outline',
    kind: 'control',
    skipFilterEnabled: false,
    edge: {
      netPnlRs: 2_936_124,
      score: 81,
      oosSharpe: 2.19,
      maxDropLabel: '-₹1.53L Max Drop',
    },
    rules: {
      calendar: CALENDAR_ROUTER,
      skip: 'Skip filter is OFF — every scheduled trading day is traded, even after a big Nifty fall. Benchmark only.',
      timing: SET_TIMINGS,
      exits: STOPS_AND_EXITS,
    },
  },
]

export interface SkipFilterBenefitData {
  onDays: number
  offDays: number
  daysSkipped: number
  worstDayRs: number
  worstDaySavedRs: number
  onNetRs: number
  offNetRs: number
  backtestDeltaPnlRs: number
  onScore: number
  offScore: number
  onMaxDropRs: number
  offMaxDropRs: number
  onSharpe: number
  offSharpe: number
}

/**
 * Same -1 SD comparison, read from step7_final_tuefri_summary.json and
 * step7_v3_tearsheet.json. Filter ON trades 1,636 of 1,722 days (86 skipped),
 * earns less raw PnL but lifts score 81 → 86 and cuts the worst drawdown.
 */
export const SKIP_FILTER_BENEFIT: SkipFilterBenefitData = {
  onDays: 1_636,
  offDays: 1_722,
  daysSkipped: 86,
  worstDayRs: -42_388,
  worstDaySavedRs: 0,
  onNetRs: 2_168_086,
  offNetRs: 2_936_124,
  backtestDeltaPnlRs: -768_038,
  onScore: 86,
  offScore: 81,
  onMaxDropRs: -101_954,
  offMaxDropRs: -153_433,
  onSharpe: 2.2,
  offSharpe: 1.4,
}

export function cardModeFromAppMode(appMode: AppMode): StrategyCardMode {
  return appMode === 'analyzer' ? 'PAPER / ANALYZER' : 'LIVE'
}

export function strategyCardStatus(
  mode: StrategyCardMode,
  todayPnlRs: number | null
): StrategyCardStatus {
  if (mode === 'LIVE') return 'PAUSED'
  return todayPnlRs === null ? 'READY' : 'RUNNING'
}

const INR_COUNTS = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })

export function formatRupees(value: number, opts: { signed?: boolean } = {}): string {
  const body = `₹${INR_COUNTS.format(Math.abs(value))}`
  if (value < 0) return `-${body}`
  if (opts.signed && value > 0) return `+${body}`
  return body
}

export function formatCompactRupees(value: number, opts: { signed?: boolean } = {}): string {
  const abs = Math.abs(value)
  const compact = abs >= 1e5 ? `${(abs / 1e5).toFixed(2)}L` : INR_COUNTS.format(abs)
  const body = `₹${compact}`
  if (value < 0) return `-${body}`
  if (opts.signed && value > 0) return `+${body}`
  return body
}

export function formatCount(value: number): string {
  return INR_COUNTS.format(value)
}

/** Today's date in IST as YYYY-MM-DD, matching the paper equity curve dates. */
export function todayIstDate(now: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(now)
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((entry) => entry.type === type)?.value ?? ''
  return `${part('year')}-${part('month')}-${part('day')}`
}
