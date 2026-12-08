# makefun-btc-ledger

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/77521-bot/makefun-btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/77521-bot/makefun-btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

Entry for make.fun's bounty: BTC Ledger: Trade 3 Assets, Keep the Most BTC ($50 in prizes). A deterministic Python trading bot (stdlib only) that starts with 1 BTC of paper money and trades ETH, SOL and RAY quoted in BTC over 288 fifteen-minute candles, answering one decision line per candle line on stdin/stdout. Because the score is final BTC × (1 − worst drawdown) and every trade pays a 0.3% fee, the bot trades rarely: it keeps an exact integer mirror of the ledger, enters only confirmed, efficient uptrends with conviction-based sizing, presses a confirmed winner once, and exits fast on trend breaks and stops. Full explanation in [STRATEGY.md](STRATEGY.md).

## Run it

```sh
python3 main.py < candles.ndjson > decisions.ndjson
```

The bot reads BTC-quoted candle lines (`{"asset":"ETH","t":…,"open":"…",…}`) until EOF and writes exactly one decision line per input line. To replay it on the bounty kit's practice window with the exact local simulator in this repo:

```sh
python3 tools/simulate.py --bot main.py --twice
```

## Practice score

On the kit's practice window (288 steps, 2026-12-01 – 2026-12-04), scored by the local simulator in `tools/` (an exact port of the harness ledger, validated against the kit's hold and momentum baselines):

- **Score: 1,026,563,359,328 pBTC (1.026563 BTC)** — final BTC 1.044874, worst drawdown 1.7524%, 6 filled trades.

Sub-window results and the full experiment log are in [tools/RESULTS.md](tools/RESULTS.md). Practice scores do not count toward the prizes; the final window is unseen data, so the strategy was kept deliberately simple and its parameters were only accepted when they did not wreck any sub-window.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>
