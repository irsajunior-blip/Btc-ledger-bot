# BTC Ledger bot: per-asset EMA trend following with hysteresis, full exits,
# and a portfolio drawdown brake, over an exact internal copy of the ledger.
#
# Protocol (agent-fun/btc-ledger/v1): read one closed 15-minute candle per
# line (prices are integer strings of pBTC per whole unit, quoted in BTC) and
# answer exactly one decision line per input line:
#   {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}
# Orders fill at the open of the asset's next candle with a 0.3% fee; a trade
# is 20..100 percent of total holdings. The score is the final BTC times one
# minus the worst drawdown of the step-close equity curve, so the bot's first
# job is not to bleed: it trades only with a confirmed trend, exits in full
# when the trend breaks, and parks in BTC after a deep portfolio drawdown.
#
# The bot mirrors the engine's arithmetic in integers (spend, quantities,
# fees, fills) so its view of its balance, positions and equity curve matches
# the replay's. Decisions are a pure function of the lines seen: no clock, no
# randomness, no state outside this process.

import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
ASSETS = ("ETH", "SOL", "RAY")

FAST = 12           # fast EMA, in candles (3 hours)
SLOW = 48           # slow EMA, in candles (12 hours)
BAND = 0.0015       # hysteresis band around the crossover (0.15%)
BUY_PCT = 20        # percent of total holdings per entry
BRAKE_DD = 0.08     # portfolio drawdown that triggers the brake (8%)
BRAKE_STEPS = 32    # steps parked in BTC after a brake trigger (8 hours)
STOP_PCT = 0.0      # per-position hard stop from the entry price (0 = off)
SLOPE_K = 0         # buy only while the slow EMA rises over this many candles (0 = off)

HOLD = '{"action":"hold"}'


def _value(q, p):
    return (q * p) // PBTC


def _after_fee(x):
    return (x * 9970) // 10000


class _Asset:
    __slots__ = ("qty", "pending", "last_t", "n", "ema_f", "ema_s", "entry", "ema_s_hist")

    def __init__(self):
        self.qty = 0
        self.pending = None  # (side, amount, decided_t); amount = spend (buy) or qty (sell)
        self.last_t = None
        self.n = 0
        self.ema_f = 0.0
        self.ema_s = 0.0
        self.entry = 0       # fill price of the current position (0 = flat)
        self.ema_s_hist = []  # slow EMA values, oldest first, capped at SLOPE_K + 1


class Bot:
    def __init__(self):
        self.btc = PBTC
        self.assets = {a: _Asset() for a in ASSETS}
        self.latest = {}       # asset -> latest close (int)
        self.cur_t = None
        self.step = -1
        self.peak = PBTC
        self.brake_until = -1

    # -- ledger ---------------------------------------------------------

    def _equity(self):
        e = self.btc
        for a, st in self.assets.items():
            if st.qty > 0 and a in self.latest:
                e += _value(st.qty, self.latest[a])
        return e

    def _step_open(self, t):
        """A line with a new t closes the previous step: snapshot its equity
        (the bot's state here is exactly the engine's post-step state) and
        arm the drawdown brake when the snapshot is deep under the peak."""
        snap = self._equity()
        if snap > self.peak:
            self.peak = snap
        if self.peak > 0 and (self.peak - snap) * 100 >= self.peak * int(BRAKE_DD * 100):
            if self.step + 1 + BRAKE_STEPS > self.brake_until:
                self.brake_until = self.step + 1 + BRAKE_STEPS
        self.cur_t = t
        self.step += 1

    def _fill(self, st, open_):
        side, amount, _ = st.pending
        st.pending = None
        if side == "buy":
            q = (_after_fee(amount) * PBTC) // open_
            if q > 0:
                self.btc -= amount
                st.qty += q
                st.entry = open_
        else:
            gross = _value(amount, open_)
            self.btc += _after_fee(gross)
            st.qty -= amount
            if st.qty == 0:
                st.entry = 0

    # -- main entry ------------------------------------------------------

    def answer(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset, t, open_, close = c.get("asset"), c.get("t"), c.get("open"), c.get("close")
        if asset not in self.assets or type(t) is not int:
            return HOLD
        if not (isinstance(open_, str) and open_.isascii() and open_.isdigit()
                and isinstance(close, str) and close.isascii() and close.isdigit()):
            return HOLD
        if len(open_) > 20 or len(close) > 20:
            return HOLD
        o, cl = int(open_), int(close)
        st = self.assets[asset]

        if self.cur_t is None or t != self.cur_t:
            self._step_open(t)
        if st.pending is not None:
            if t == st.pending[2] + STEP_MS:
                self._fill(st, o)
            elif t > st.pending[2] + STEP_MS:
                st.pending = None  # no candle at the next step: rejected
        st.last_t = t
        self.latest[asset] = cl

        st.n += 1
        if st.n == 1:
            st.ema_f = st.ema_s = float(cl)
        else:
            kf = 2.0 / (FAST + 1)
            ks = 2.0 / (SLOW + 1)
            st.ema_f += kf * (cl - st.ema_f)
            st.ema_s += ks * (cl - st.ema_s)
        if SLOPE_K > 0:
            st.ema_s_hist.append(st.ema_s)
            if len(st.ema_s_hist) > SLOPE_K + 1:
                del st.ema_s_hist[0]

        braking = self.step < self.brake_until
        if braking:
            if st.qty > 0:
                st.pending = ("sell", st.qty, t)
                return '{"action":"sell","pct":100}'
            return HOLD
        if st.n < SLOW:
            return HOLD

        if (STOP_PCT > 0.0 and st.qty > 0 and st.entry > 0
                and cl <= st.entry * (1.0 - STOP_PCT)):
            st.pending = ("sell", st.qty, t)
            return '{"action":"sell","pct":100}'

        up = st.ema_f > st.ema_s * (1.0 + BAND)
        down = st.ema_f < st.ema_s * (1.0 - BAND)
        if SLOPE_K > 0 and up and len(st.ema_s_hist) > SLOPE_K:
            if not st.ema_s > st.ema_s_hist[0]:
                up = False
        if st.qty == 0 and st.pending is None and up:
            e = self._equity()
            spend = (e * BUY_PCT) // 100
            waiting = sum(s.pending[1] for s in self.assets.values()
                          if s.pending is not None and s.pending[0] == "buy")
            free = self.btc - waiting
            # The engine rejects a buy whose spend tops the free BTC; keep a
            # 2%-of-equity margin so an estimate gap never books a phantom buy.
            if 0 < spend <= free - e // 50:
                st.pending = ("buy", spend, t)
                return '{"action":"buy","pct":%d}' % BUY_PCT
            return HOLD
        if st.qty > 0 and down:
            st.pending = ("sell", st.qty, t)
            return '{"action":"sell","pct":100}'
        return HOLD


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(bot.answer(line) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
