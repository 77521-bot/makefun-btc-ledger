#!/usr/bin/env python3
"""BTC Ledger bot: selective trend-following with an exact ledger mirror.

Protocol (agent-fun/btc-ledger/v1): read one BTC-quoted 15-minute candle
JSON line per asset per step on stdin (order ETH, SOL, RAY), answer each
with exactly one decision line on stdout:
  {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}
with N a whole number 20..100, a percent of total holdings E. Orders fill
at the next candle's open of that asset with a 0.3% fee. Stdlib only,
fully deterministic: no randomness, no clock, no network.

Design (see STRATEGY.md): the score is final BTC x (1 - worst drawdown)
and every round trip pays 0.6% in fees, so the bot trades rarely. It keeps
an exact integer mirror of the ledger (BTC balance, quantities, pending
orders) so sizing and exits use the same numbers the grader will compute.
It only enters an asset on a confirmed, efficient uptrend, sizes by
conviction, and exits fast on trend break, stop-loss or trailing stop.

Measured on the kit's practice window (288 steps, 2026-12-01 to 2026-12-04)
with the exact local simulator in tools/: score 1,026,563,359,328 pBTC
(1.026563 BTC), final 1.044874 BTC, worst drawdown 1.7524%, 6 trades, two
runs byte-identical. Sub-window scores and the experiments behind these
parameters are logged honestly in tools/RESULTS.md; the final window is
different data, so these numbers are evidence of behaviour, not a promise.
"""

import json
import sys

STEP_MS = 15 * 60_000
QTY = 10 ** 12
START = 10 ** 12
ASSETS = ("ETH", "SOL", "RAY")

# --- strategy parameters (v2: tuned on the practice window, see
# tools/RESULTS.md for the experiment log) ---
EMA_FAST = 12
EMA_SLOW = 48
GAP_IN = 0.0015        # EMA fast/slow gap required to enter
MOM_LONG = 48          # long momentum lookback (steps)
MOM_LONG_MIN = 0.004   # required 12h momentum to enter
MOM_SHORT = 16         # short momentum lookback (steps)
ER_WIN = 32            # efficiency-ratio window
ER_MIN = 0.30          # required trend efficiency to enter
GAP_OUT = -0.0005      # exit when EMA gap falls below this
MOM_SHORT_OUT = -0.006  # exit when 4h momentum falls below this (v1 used
                       # -0.004, which exited winning trades on shallow
                       # pullbacks; -0.006/-0.008 scored identically, so
                       # -0.006 sits on a plateau, not a spike)
STOP_LOSS = 0.035      # hard stop below entry price
TRAIL = 0.045          # trailing stop below peak since entry
TRAIL_ARM = 0.02       # trailing stop arms after this gain
MAX_HOLD = 120         # time stop (steps) if trend has gone flat
COOLDOWN = 8           # steps to wait after an exit before re-entering
BASE_PCT = 30
MAX_PCT = 70
MAX_EXPOSURE = 95      # percent of E that may be invested in total


def after_fee(x):
    return x * 9970 // 10000


def value(qty, price):
    return qty * price // QTY


class AssetState:
    __slots__ = ("closes", "ema_f", "ema_s", "entry", "peak", "entry_step",
                 "last_exit_step", "added")

    def __init__(self):
        self.closes = []
        self.ema_f = None
        self.ema_s = None
        self.entry = 0        # fill price (pBTC) of the open position, 0 = flat
        self.peak = 0         # highest close since entry
        self.entry_step = -1
        self.last_exit_step = -10 ** 9
        self.added = False    # whether the add-on buy already fired


class Bot:
    def __init__(self):
        self.btc = START
        self.qty = {a: 0 for a in ASSETS}
        self.latest = {}
        self.pending = []  # (asset, side, amount, decided_t); buy amount=spend, sell amount=qty
        self.state = {a: AssetState() for a in ASSETS}
        self.step = -1
        self.cur_t = None

    # -- ledger mirror -------------------------------------------------
    def equity(self):
        e = self.btc
        for a in ASSETS:
            q = self.qty[a]
            if q > 0 and a in self.latest:
                e += value(q, self.latest[a])
        return e

    def _fill_pending_for(self, asset, t, open_):
        """Fill (or drop) this asset's pending order at this candle's open,
        exactly as the engine does when the candle is the next step's."""
        keep = []
        for (a, side, amount, dt) in self.pending:
            if a != asset:
                keep.append((a, side, amount, dt))
                continue
            if t != dt + STEP_MS:
                continue  # no candle at the next step: order was rejected
            st = self.state[asset]
            if side == "buy":
                q = after_fee(amount) * QTY // open_
                if q > 0:
                    self.btc -= amount
                    self.qty[asset] += q
                    st.entry = open_
                    st.peak = open_
                    st.entry_step = self.step
                    st.added = False
            else:
                gross = value(amount, open_)
                self.btc += after_fee(gross)
                self.qty[asset] -= amount
                if self.qty[asset] <= 0:
                    self.qty[asset] = 0
                    st.entry = 0
                    st.peak = 0
                    st.last_exit_step = self.step
            # filled orders are trades; nothing else to record locally
        self.pending = keep

    def _has_pending(self, asset):
        return any(p[0] == asset for p in self.pending)

    # -- signals ---------------------------------------------------------
    def _signals(self, st):
        closes = st.closes
        n = len(closes)
        gap = st.ema_f / st.ema_s - 1.0
        mom_long = closes[-1] / closes[-1 - MOM_LONG] - 1.0 if n > MOM_LONG else 0.0
        mom_short = closes[-1] / closes[-1 - MOM_SHORT] - 1.0 if n > MOM_SHORT else 0.0
        er = 0.0
        if n > ER_WIN:
            path = 0
            for i in range(n - ER_WIN, n):
                path += abs(closes[i] - closes[i - 1])
            if path > 0:
                er = abs(closes[-1] - closes[-1 - ER_WIN]) / path
        return gap, mom_long, mom_short, er

    # -- main decision ---------------------------------------------------
    def decide(self, asset, t, open_, close):
        if self.cur_t is None or t != self.cur_t:
            self.cur_t = t
            self.step += 1
        self._fill_pending_for(asset, t, open_)
        self.latest[asset] = close
        st = self.state[asset]
        st.closes.append(close)
        if st.ema_f is None:
            st.ema_f = float(close)
            st.ema_s = float(close)
        else:
            kf = 2.0 / (EMA_FAST + 1)
            ks = 2.0 / (EMA_SLOW + 1)
            st.ema_f += (close - st.ema_f) * kf
            st.ema_s += (close - st.ema_s) * ks
        if self.qty[asset] > 0 and close > st.peak:
            st.peak = close
        if self._has_pending(asset):
            return {"action": "hold"}

        gap, mom_long, mom_short, er = self._signals(st)
        e = self.equity()

        if self.qty[asset] > 0:
            # --- exits: first trigger wins ---
            exit_now = (
                gap < GAP_OUT
                or mom_short < MOM_SHORT_OUT
                or (st.entry > 0 and close <= st.entry * (1.0 - STOP_LOSS))
                or (st.peak > st.entry * (1.0 + TRAIL_ARM)
                    and close <= st.peak * (1.0 - TRAIL))
                or (self.step - st.entry_step >= MAX_HOLD and mom_long < 0.002)
            )
            if exit_now:
                # pct=100 asks to sell 100% of equity value; the engine
                # caps that at the quantity actually held, and so does
                # the mirror in _fill_pending_for.
                q = e * QTY // close
                if q > 0:
                    sell_qty = self.qty[asset] if q >= self.qty[asset] else q
                    self.pending.append((asset, "sell", sell_qty, t))
                    return {"action": "sell", "pct": 100}
            # --- add-on: press a confirmed winner once. A position that is
            # still trending efficiently 4h after entry and is in profit gets
            # one extra 25% buy; this raised the practice score and lowered
            # its drawdown (see tools/RESULTS.md). ---
            if (not st.added and st.entry > 0
                    and self.step - st.entry_step >= 16
                    and gap > GAP_IN and mom_short > 0.002
                    and close > st.entry * 1.01):
                pct = 25
                invested = e - self.btc
                room = MAX_EXPOSURE * e // 100 - invested
                if room * 100 // e >= 20:
                    spend = e * pct // 100
                    waiting = sum(p[2] for p in self.pending if p[1] == "buy")
                    if 0 < spend <= self.btc - waiting:
                        st.added = True
                        self.pending.append((asset, "buy", spend, t))
                        return {"action": "buy", "pct": pct}
            return {"action": "hold"}

        # --- entries (flat, cooled down, enough history) ---
        if len(st.closes) <= MOM_LONG:
            return {"action": "hold"}
        if self.step - st.last_exit_step < COOLDOWN:
            return {"action": "hold"}
        if gap > GAP_IN and mom_long > MOM_LONG_MIN and mom_short > 0.0 and er > ER_MIN:
            strength = min(mom_long, 0.03) / 0.03
            pct = BASE_PCT + int((MAX_PCT - BASE_PCT) * strength)
            invested = e - self.btc
            room = MAX_EXPOSURE * e // 100 - invested
            max_pct = room * 100 // e if e > 0 else 0
            if max_pct < 20:
                return {"action": "hold"}
            pct = min(pct, max_pct)
            spend = e * pct // 100
            waiting = sum(p[2] for p in self.pending if p[1] == "buy")
            if spend <= 0 or spend > self.btc - waiting:
                return {"action": "hold"}
            self.pending.append((asset, "buy", spend, t))
            return {"action": "buy", "pct": pct}
        return {"action": "hold"}


def main():
    bot = Bot()
    out = sys.stdout
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        decision = {"action": "hold"}
        try:
            c = json.loads(line)
            asset = c["asset"]
            if asset in ASSETS:
                decision = bot.decide(
                    asset, int(c["t"]), int(c["open"]), int(c["close"]))
        except Exception:
            decision = {"action": "hold"}
        out.write(json.dumps(decision, separators=(",", ":")) + "\n")
        out.flush()


main()
