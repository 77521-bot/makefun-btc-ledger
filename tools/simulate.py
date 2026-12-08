#!/usr/bin/env python3
"""Exact local simulator for the make.fun BTC Ledger bounty.

A faithful Python port of the harness ledger (sim/btc-ledger/ledger.ts and
dataset.ts in the kit's harness-src.tar.gz), written for local testing only:

- Loads the kit dataset's USD candles (usd_scale 12) and quotes them in BTC
  with btcQuotedCandle's exact integer arithmetic:
    open  = floor(asset_usd_open  * 10^12 / btc_usd_open)
    close = floor(asset_usd_close * 10^12 / btc_usd_close)
    high  = max(open, close, floor(asset_usd_high * 10^12 / btc_usd_low))
    low   = min(open, close, floor(asset_usd_low  * 10^12 / btc_usd_high))
    volume sent to the bot is always "0" (the files carry no volume).
- Replays a bot subprocess in lockstep (one decision line per candle line),
  implementing the LedgerEngine semantics with exact integer math:
  fills at the next step's opens in decision order, 0.3% fee, buy/sell
  rejection rules, end-of-window liquidation at latest close with fee, and
  score = floor(F * e_w / peak_w) over the equity curve [start, per-step
  equity..., F].

Usage:
  python3 tools/simulate.py --bot main.py [--start S --end E] [--twice]
  python3 tools/simulate.py --hold [--start S --end E]

--start/--end select a sub-window of steps (end exclusive); the sub-window
is replayed standalone from the 1 BTC start, with a fresh bot process.
--twice runs the bot twice and verifies both runs give identical decisions.
"""
import argparse
import gzip
import json
import subprocess
import sys
from pathlib import Path

PBTC = 10 ** 12
QTY = 10 ** 12
START = PBTC
STEP_MS = 15 * 60_000
UNIVERSE = ["ETH", "SOL", "RAY"]
KIT = Path(
    "/tmp/makefun-kits-big/btc/"
    "u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-kit"
)


def after_fee(x):
    return x * 9970 // 10000


def value(qty, price):
    return qty * price // QTY


def load_series(name):
    path = KIT / "dataset" / "candles" / f"{name}.ndjson.gz"
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def btc_quoted(asset, a, b):
    o = int(a["o"]) * PBTC // int(b["o"])
    c = int(a["c"]) * PBTC // int(b["c"])
    h = max(o, c, int(a["h"]) * PBTC // int(b["l"]))
    lo = min(o, c, int(a["l"]) * PBTC // int(b["h"]))
    return {"asset": asset, "t": a["t"], "o": o, "h": h, "l": lo, "c": c, "v": 0}


def load_steps():
    manifest = json.loads((KIT / "dataset" / "manifest.json").read_text())
    window = manifest["window"]
    start_ms, steps_n = window["start_ms"], window["steps"]
    btc = {c["t"]: c for c in load_series("BTC")}
    series = {a: {c["t"]: c for c in load_series(a)} for a in UNIVERSE}
    steps = []
    for k in range(steps_n):
        t = start_ms + (k + 1) * STEP_MS
        step = []
        if t in btc:
            for a in UNIVERSE:
                if t in series[a]:
                    step.append(btc_quoted(a, series[a][t], btc[t]))
        steps.append(step)
    return steps


def parse_decision(line):
    """Mirror of ledger.ts parseDecision: returns ('hold',) / ('buy', pct) /
    ('sell', pct), or None for anything not well formed."""
    try:
        x = json.loads(line)
    except Exception:
        return None
    if not isinstance(x, dict):
        return None
    keys = sorted(x.keys())
    if x.get("action") == "hold":
        return ("hold",) if keys == ["action"] else None
    if x.get("action") not in ("buy", "sell"):
        return None
    if keys != ["action", "pct"]:
        return None
    pct = x["pct"]
    if isinstance(pct, bool) or not isinstance(pct, (int, float)):
        return None
    if isinstance(pct, float):
        if not pct.is_integer():
            return None
        pct = int(pct)
    if pct < 20 or pct > 100:
        return None
    return (x["action"], pct)


class Engine:
    """Port of LedgerEngine: exact integer semantics."""

    def __init__(self, steps):
        self.steps = steps
        self.btc = START
        self.qty = {a: 0 for a in UNIVERSE}
        self.latest = {}
        self.pending = []  # (asset, side, amount) amount=spend for buy, qty for sell
        self.trades = 0
        self.curve = [START]

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0:
                e += value(q, self.latest[a])
        return e

    def _fill(self, step):
        opens = {cd["asset"]: cd["o"] for cd in step}
        for asset, side, amount in self.pending:
            if asset not in opens:
                continue  # rejected: no_candle
            open_ = opens[asset]
            if side == "buy":
                q = after_fee(amount) * QTY // open_
                if q == 0:
                    continue  # rejected: zero_qty
                self.btc -= amount
                self.qty[asset] += q
            else:
                gross = value(amount, open_)
                self.btc += after_fee(gross)
                self.qty[asset] -= amount
            self.trades += 1
        self.pending = []

    def _decide_one(self, cd, line, is_last):
        d = parse_decision(line)
        if d is None or d[0] == "hold":
            return
        if is_last:
            return  # rejected: after_end
        pct = d[1]
        want = self.equity() * pct // 100
        if d[0] == "buy":
            waiting = sum(amt for _, side, amt in self.pending if side == "buy")
            if want > self.btc - waiting:
                return  # rejected: insufficient_btc
            self.pending.append((cd["asset"], "buy", want))
            return
        selling = sum(
            amt
            for a, side, amt in self.pending
            if side == "sell" and a == cd["asset"]
        )
        left = self.qty[cd["asset"]] - selling
        if left <= 0:
            return  # rejected: no_position
        q = want * QTY // cd["c"]
        if q == 0:
            return  # rejected: zero_qty
        self.pending.append((cd["asset"], "sell", left if q >= left else q))

    def run(self, decide):
        last = len(self.steps) - 1
        for k, step in enumerate(self.steps):
            self._fill(step)
            for cd in step:
                self.latest[cd["asset"]] = cd["c"]
                self._decide_one(cd, decide(k, cd), k == last)
            self.curve.append(self.equity())
        self.pending = []  # leftovers rejected: after_end
        for a in UNIVERSE:
            q = self.qty[a]
            if q == 0:
                continue
            gross = value(q, self.latest[a])
            self.btc += after_fee(gross)
            self.qty[a] = 0
        self.curve.append(self.btc)
        return self


def score_of(curve, trades):
    peak = curve[0]
    num, den = 1, 1
    for e in curve:
        if e > peak:
            peak = e
        if e * den < num * peak:
            num, den = e, peak
    final = curve[-1]
    return {
        "final": final,
        "score": final * num // den,
        "drawdown_ppm": (den - num) * 1_000_000 // den,
        "trades": trades,
    }


def candle_line(cd):
    return (
        f'{{"asset":"{cd["asset"]}","t":{cd["t"]},"open":"{cd["o"]}",'
        f'"high":"{cd["h"]}","low":"{cd["l"]}","close":"{cd["c"]}","volume":"0"}}\n'
    )


def run_bot(bot_cmd, steps):
    """Run the bot subprocess in lockstep; return the list of raw answers."""
    proc = subprocess.Popen(
        bot_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    answers = []
    try:
        for step in steps:
            for cd in step:
                proc.stdin.write(candle_line(cd))
                proc.stdin.flush()
                ans = proc.stdout.readline()
                if ans == "":
                    raise RuntimeError("bot exited before answering every line")
                answers.append(ans.rstrip("\n"))
        proc.stdin.close()
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    err = proc.stderr.read()
    if len(err) > 2000:
        print(f"warning: bot wrote {len(err)} bytes to stderr", file=sys.stderr)
    return answers


def replay(steps, answers):
    it = iter(answers)
    engine = Engine(steps)
    engine.run(lambda k, cd: next(it))
    return score_of(engine.curve, engine.trades)


def report(label, res):
    print(
        f"{label}: score={res['score']} pBTC ({res['score'] / PBTC:.6f} BTC) "
        f"final={res['final']} pBTC ({res['final'] / PBTC:.6f} BTC) "
        f"worst_dd={res['drawdown_ppm'] / 10000:.4f}% trades={res['trades']}"
    )
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bot", help="path to the bot's main.py")
    ap.add_argument("--hold", action="store_true", help="simulate a pure-hold bot")
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=None)
    ap.add_argument("--twice", action="store_true",
                    help="run the bot twice and check identical decisions")
    args = ap.parse_args()
    steps = load_steps()[args.start : args.end]
    label = f"steps[{args.start}:{args.end or 288}]"
    if args.hold:
        n = sum(len(s) for s in steps)
        return report(label + " hold", replay(steps, ['{"action":"hold"}'] * n))
    if not args.bot:
        ap.error("give --bot or --hold")
    cmd = [sys.executable, args.bot]
    answers = run_bot(cmd, steps)
    res = report(label + f" {args.bot}", replay(steps, answers))
    if args.twice:
        answers2 = run_bot(cmd, steps)
        tokens1 = [parse_decision(a) or ("x",) for a in answers]
        tokens2 = [parse_decision(a) or ("x",) for a in answers2]
        same = tokens1 == tokens2
        print(f"determinism: {'IDENTICAL' if same else 'DIFFERENT'} decisions "
              f"over {len(answers)} lines")
        if not same:
            sys.exit(1)
    return res


if __name__ == "__main__":
    main()
