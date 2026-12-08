# Local test results — BTC Ledger bot

All numbers come from `tools/simulate.py`, an exact Python port of the
kit harness's ledger (integer arithmetic matched to
`sim/btc-ledger/ledger.ts` `btcQuotedCandle` / `LedgerEngine` / `scoreOf`
in the kit's `harness/harness-src.tar.gz`). The kit's own `grade-local`
needs docker, which is not installed on this machine, so it was not run;
the simulator was validated against the kit's baselines instead.

## Simulator validation

| Bot | Score (pBTC) | Final (pBTC) | Worst DD | Trades |
|---|---|---|---|---|
| hold baseline (kit `baselines/hold`, simulated with `--hold`) | 1,000,000,000,000 | 1,000,000,000,000 | 0.0000% | 0 |
| momentum-python baseline (kit `baselines/momentum-python/main.py`) | 620,892,344,722 | 787,967,223,127 | 21.2032% | 440 |
| buy-and-hold check (30% into each asset on its first candle, never sell) | 1,049,588,782,700 | 1,073,512,942,340 | 2.2285% | 3 |

The hold baseline reproduces the rules' stated score of exactly
1,000,000,000,000 pBTC with 0 trades, and the buy-and-hold check matches
the assets' BTC-quoted moves over the window (ETH +9.5%, SOL +7.1%,
RAY +9.9% close-to-close), which validates the BTC quoting and the ledger
math. The momentum baseline whipsaws: it buys after up candles and sells
after down candles at the next open, so in this choppy-then-rally window
433 up vs 431 down candles produce 440 filled trades and a 21% bleed —
a useful warning about trade frequency at a 0.3% fee, and the reason the
submitted bot trades rarely. (Public practice scores for real entries
cluster around 0.999–1.209 ×10¹² pBTC; the naive baseline is far below
that cluster.)

Determinism: the submitted bot was run twice over the full window with
`--twice`; decisions were identical on all 864 lines.

## Final bot (v2) — practice window and sub-windows

Each sub-window is replayed standalone from the 1 BTC start with a fresh
bot process (so early steps of a sub-window are EMA warm-up; the bot needs
>48 candles before it can enter).

| Window | Score (pBTC) | Score (BTC) | Final (BTC) | Worst DD | Trades |
|---|---|---|---|---|---|
| Full 288 steps | 1,026,563,359,328 | 1.026563 | 1.044874 | 1.7524% | 6 |
| Steps 0–144 (first half) | 990,549,522,695 | 0.990550 | 0.998157 | 0.7621% | 2 |
| Steps 144–288 (second half) | 1,029,262,771,165 | 1.029263 | 1.046803 | 1.6756% | 4 |
| Steps 0–72 (Q1) | 1,000,000,000,000 | 1.000000 | 1.000000 | 0.0000% | 0 |
| Steps 72–144 (Q2) | 990,549,522,695 | 0.990550 | 0.998157 | 0.7621% | 2 |
| Steps 144–216 (Q3) | 1,000,000,000,000 | 1.000000 | 1.000000 | 0.0000% | 0 |
| Steps 216–288 (Q4) | 982,877,543,617 | 0.982878 | 1.001579 | 1.8671% | 2 |

Reading: over the full window the bot made one small losing round trip in
the choppy first half and caught the broad fourth-quarter rally (in
context, with EMAs already warm). Standalone quarters are harsher: a
fresh bot cannot trade Q1/Q3 at all (warm-up plus no qualifying trend)
and enters Q4 late. The final window is a single 288-step run, so the
full-window row is the representative one.

## Experiment log (full practice window, honest record)

| Variant | Score (BTC) | Final (BTC) | Worst DD | Trades | Decision |
|---|---|---|---|---|---|
| v1: EMA-gap + momentum + efficiency entries, exits incl. 4 h momentum < −0.4% | 1.017130 | 1.036505 | 1.8692% | 8 | baseline |
| Looser entries (gap 0.10%, ER 0.22, 12 h mom +0.2%) | 0.972224 | 1.013730 | 4.0943% | 14 | rejected — chop trades wreck drawdown |
| Looser entries + bigger sizing (40–85%) | 0.957787 | 1.006203 | 4.8118% | 14 | rejected |
| Bigger sizing alone (40–85%) | 1.011870 | 1.034450 | 2.1827% | 4 | rejected |
| Slower EMAs (16/64, 16 h momentum) | 1.017256 | 1.036571 | 1.8633% | 8 | no gain, rejected |
| 4 h momentum exit −0.6% (alone) | 1.025198 | 1.044727 | 1.8692% | 6 | **kept** |
| 4 h momentum exit −0.8% | 1.025198 | 1.044727 | 1.8692% | 6 | same as −0.6% → plateau |
| 4 h momentum exit −1.2% | 1.021721 | 1.042996 | 2.0397% | 6 | worse, rejected |
| + add-on buy (25% once, confirmed winners) | 1.026563 | 1.044874 | 1.7524% | 6 | **kept — v2** |
| Add-on at 30% | 1.026479 | 1.044923 | 1.7650% | 6 | no gain over 25%, rejected |
| Add-on + sizing 35–78% | 1.025405 | 1.046066 | 1.9751% | 5 | higher final, worse DD/score, rejected |
| Efficiency threshold 0.26 (on v2) | 1.027457 | 1.047908 | 1.9515% | 6 | **rejected as overfitting**: second half improved to 1.036790 but the first half fell 0.990550 → 0.981744 (an extra losing trade); 0.24 was worse still (1.022924) |
| 12 h momentum lookback → 32 steps (on v2) | 1.022554 | 1.044280 | 2.0804% | 6 | rejected |
| Trailing stop 3.5% / stop-loss 4.5% / cooldown 4 / no time stop (on v2) | 1.026563 | 1.044874 | 1.7524% | 6 | inert on this window — left at v1 values |

## Reproduce

```sh
KIT=/tmp/makefun-kits-big/btc/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-kit
python3 tools/simulate.py --hold                                   # validation: exactly 1,000,000,000,000
python3 tools/simulate.py --bot $KIT/baselines/momentum-python/main.py
python3 tools/simulate.py --bot main.py --twice                    # final bot + determinism check
python3 tools/simulate.py --bot main.py --start 144 --end 288      # a sub-window
```

(The simulator's default kit path is the local download used to build
this entry; it is a test tool only — `main.py` itself reads nothing but
stdin.)
