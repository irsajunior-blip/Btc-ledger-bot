# BTC Ledger bot

A trading bot for make.fun's "BTC Ledger" bounty (harness `btc-ledger/v1`).
It reads closed 15-minute candles of ETH, SOL and RAY quoted in BTC from
stdin and answers one decision per line on stdout, following the strategy in
[STRATEGY.md](STRATEGY.md).

- `main.py` — the whole bot. Python 3.13, standard library only.
- Run: `python3 main.py < candles.ndjson` (one JSON candle per line).
- Starts with 1 BTC of paper money; every trade is 20% of total holdings;
  orders fill at the next candle's open with a 0.3% fee.
