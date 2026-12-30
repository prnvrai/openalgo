import { describe, expect, it } from 'vitest'
import { FLAGSHIP_STRATEGY_CARDS } from '@/lib/ouroboros/strategyCards'
import { render, screen, userEvent } from '@/test/test-utils'
import { SkipFilterBenefit } from './SkipFilterBenefit'
import { StrategyCard } from './StrategyCard'

const [primary, control] = FLAGSHIP_STRATEGY_CARDS

describe('StrategyCard', () => {
  it('shows the locked primary with verified backtest edge and rule drawer collapsed by default', async () => {
    const user = userEvent.setup()
    render(
      <StrategyCard
        config={primary}
        mode="PAPER / ANALYZER"
        status="READY"
        todayPnlRs={null}
        openLegs={null}
      />
    )

    expect(screen.getByText('Ouroboros Flagship')).toBeInTheDocument()
    expect(screen.getByText('Intraday 0DTE/1DTE · With -1 SD Skip Filter')).toBeInTheDocument()
    expect(screen.getByText('Locked Primary')).toBeInTheDocument()
    expect(screen.getByText('READY')).toBeInTheDocument()
    expect(screen.getByText('PAPER / ANALYZER')).toBeInTheDocument()
    expect(screen.getByText('Analyzer Mode Locked')).toBeInTheDocument()
    expect(screen.getByText('₹0')).toBeInTheDocument()
    expect(screen.getAllByText('Waiting for paper run')).toHaveLength(2)
    expect(screen.getByText('+₹21.68L')).toBeInTheDocument()
    expect(screen.getByText('86/100')).toBeInTheDocument()
    expect(screen.getByText('2.67 OOS Sharpe')).toBeInTheDocument()
    expect(screen.getByText('-5.36% Max Drop')).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'Daily loss cushion used' })).toBeInTheDocument()

    const rulesButton = screen.getByRole('button', { name: /view rules/i })
    expect(rulesButton).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Calendar Router')).not.toBeInTheDocument()

    await user.click(rulesButton)

    expect(screen.getByRole('button', { name: /hide rules/i })).toHaveAttribute(
      'aria-expanded',
      'true'
    )
    expect(screen.getByText('Calendar Router')).toBeInTheDocument()
    expect(screen.getByText(/Monday is never skipped/)).toBeInTheDocument()
    expect(
      screen.getByText(/Skip the whole day if Nifty fell 1 standard deviation or more yesterday/)
    ).toBeInTheDocument()
    expect(screen.getByText(/Entries at 09:24, 11:15 and 13:15 IST/)).toBeInTheDocument()
    expect(screen.getByText(/Flat stop-loss 25% \/ 35% \/ 35%/)).toBeInTheDocument()
  })

  it('labels the control card as a benchmark with the unfiltered backtest figures', async () => {
    const user = userEvent.setup()
    render(
      <StrategyCard
        config={control}
        mode="PAPER / ANALYZER"
        status="READY"
        todayPnlRs={null}
        openLegs={null}
      />
    )

    expect(screen.getByText('Control / Benchmark')).toBeInTheDocument()
    expect(screen.getByText('Intraday 0DTE/1DTE · No Skip Filter')).toBeInTheDocument()
    expect(screen.getByText('+₹29.36L')).toBeInTheDocument()
    expect(screen.getByText('81/100')).toBeInTheDocument()
    expect(screen.getByText('2.19 OOS Sharpe')).toBeInTheDocument()
    expect(screen.getByText('-₹1.53L Max Drop')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /view rules/i }))

    expect(screen.getByText(/Skip filter is OFF/)).toBeInTheDocument()
  })

  it('pauses in live mode and only exposes read-only analyzer controls', async () => {
    const user = userEvent.setup()
    render(
      <StrategyCard
        config={primary}
        mode="LIVE"
        status="PAUSED"
        todayPnlRs={null}
        openLegs={null}
      />
    )

    expect(screen.getByText('LIVE')).toBeInTheDocument()
    expect(screen.getByText('PAUSED')).toBeInTheDocument()
    expect(screen.getByText('Analyzer Mode Off')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /open analyzer check/i }))

    expect(screen.getByRole('status')).toHaveTextContent('stays paused')
    expect(screen.getByRole('status')).toHaveTextContent('no live order trigger')

    const labels = screen.getAllByRole('button').map((button) => button.textContent ?? '')
    for (const label of labels) {
      expect(label).not.toMatch(/buy|sell|place|execute|deploy|submit|order now/i)
    }
  })
})

describe('SkipFilterBenefit', () => {
  it('shows verified backtest benefit and waits for real paper days', () => {
    render(<SkipFilterBenefit livePaper={null} />)

    expect(screen.getByText('86 days')).toBeInTheDocument()
    expect(screen.getByText(/-₹7\.68L/)).toBeInTheDocument()
    expect(screen.getByText('Waiting for paper days')).toBeInTheDocument()
    expect(screen.getAllByText('₹0').length).toBeGreaterThan(0)
    expect(screen.queryByText(/Paper log so far/)).not.toBeInTheDocument()
  })

  it('shows live paper skip figures only when the paper log has them', () => {
    render(<SkipFilterBenefit livePaper={{ daysSkipped: 3, pnlSavedRs: 4200 }} />)

    expect(screen.getByText('+₹4,200')).toBeInTheDocument()
    expect(screen.getByText(/Paper log so far: 3 skips recorded/)).toBeInTheDocument()
    expect(screen.queryByText('Waiting for paper days')).not.toBeInTheDocument()
  })
})
