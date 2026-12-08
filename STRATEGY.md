# Strategy

The bot trades ETH, SOL and RAY against BTC on 15-minute candles. The score
is the final BTC multiplied by one minus the worst drawdown of the equity
curve, so the strategy is built capital-first: it would rather sit in BTC
than hold an asset that is not trending, and it never chases.

## Signals (per asset, on BTC-quoted closes)

- Two exponential moving averages of the close: fast EMA over 12 candles
  (3 hours) and slow EMA over 48 candles (12 hours).
- **Entry:** the fast EMA crosses above the slow EMA by more than a 0.15%
  hysteresis band while the bot holds none of the asset. The band keeps
  sideways chop from whipsawing entries and exits.
- **Exit:** the fast EMA falls below the slow EMA by more than the band:
  the whole position is sold. There are no partial exits and no averaging
  down; a position is either on-trend or closed.

## Sizing and risk

- Each entry buys **20% of total holdings** (the minimum the market allows),
  so all three assets together deploy at most about 60% of the stack and a
  single asset's slide can only dent the equity curve.
- Every order fills at the next candle's open with a 0.3% fee, which the
  slow signal cadence keeps rare: the practice window produced 11 filled
  trades and 0.0085 BTC of fees, against the one-candle momentum baseline's
  440 trades and 0.232 BTC of fees.
- **Drawdown brake:** the bot tracks its own equity curve at each step's
  close. If equity ever falls 8% or more below its peak, it sells every
  position and parks in BTC for 32 steps (8 hours) before any new entry.
  This is tail insurance for the scored window; it did not trigger on the
  practice window (worst drawdown 1.74%).

## Bookkeeping

The bot keeps an exact integer copy of the ledger (BTC balance, quantities,
pending orders, fill prices, fees) using the market's own arithmetic, so its
view of holdings and of its equity curve matches the replay's. Decisions are
a pure function of the candle lines received: no clock, no randomness, no
network, nothing read from disk — two runs over the same window answer
identically.

## Practice-window result (development data, 2026-12-01 to 2026-12-04)

Score 1.0130 BTC (final BTC 1.0310, worst drawdown 1.74%, 11 trades) versus
0.6209 for the shipped momentum baseline and 1.0000 for holding (which takes
no prize, having no filled trade). Parameters were chosen for a flat
worst case across the window's halves and quarters, not for the best single
number: every quarter scored between 0.992 and 1.000.
