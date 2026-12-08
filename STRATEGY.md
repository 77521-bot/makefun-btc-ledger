# Strategy — BTC Ledger bot

## The game it plays

The bot starts with 1 BTC of paper money and trades ETH, SOL and RAY quoted
in BTC over 288 fifteen-minute candles. Every order is a whole percent
(20–100) of total holdings E, fills at the next candle's open of that asset,
and pays a 0.3% fee. The score is

    score = final BTC × (1 − worst drawdown)

so a strategy is punished twice for sloppy trading: every round trip costs
0.6% in fees, and any equity dip on the way permanently discounts the final
balance. The design conclusion: **trade rarely, only on strong evidence,
size moderately, and leave quickly when the evidence breaks.** A pure hold
scores exactly 1.000000 BTC but is not prize-eligible (no filled trade), so
the bot must trade — but as little as the trends allow.

## The ledger mirror

The bot keeps an exact integer mirror of the grader's ledger: its BTC
balance, per-asset quantities (in 10⁻¹² units), latest closes, and pending
orders, applying the same fill arithmetic the harness uses (spend =
floor(E·N/100); buy quantity = floor(floor(spend·9970/10000)·10¹²/open);
sell proceeds floored the same way). Every sizing and exit decision is
therefore made against the same numbers the grader will compute, not an
approximation: the bot never issues an order its mirror says would be
rejected (insufficient BTC after pending buys, no position, zero quantity),
and it knows each position's true fill price for its stop-loss.

## Signals (per asset, from closes only — no look-ahead)

- **Trend gap:** EMA(12) / EMA(48) − 1 over 15-minute closes.
- **Momentum:** close-to-close return over 48 steps (12 h) and 16 steps (4 h).
- **Efficiency ratio (32 steps):** |net move| / Σ|step moves| — distinguishes
  a directed trend from chop that merely drifts.

## Entry

All of these must hold, for an asset the bot is flat on, at least 8 steps
after its last exit, with more than 48 candles of history:

- EMA gap > +0.15%
- 12 h momentum > +0.4%
- 4 h momentum > 0
- efficiency ratio > 0.30

Sizing is conviction-based: 30% of E, rising linearly to 70% as 12 h
momentum grows to +3%, and capped so total invested value stays under 95%
of E (a buy that would leave less than 20% room is skipped).

**Add-on:** a position that is still efficiently trending 16 steps (4 h)
after entry and is more than 1% in profit gets exactly one extra 25% buy.
Pressing confirmed winners — rather than opening new marginal positions —
is what raised the practice score in testing.

## Exits (sell 100%, first trigger wins)

- EMA gap < −0.05% (trend break), or
- 4 h momentum < −0.6% (fast regime exit — loosened from −0.4% in v1, which
  exited winning trades on shallow pullbacks; −0.6% and −0.8% scored
  identically in testing, so the value sits on a plateau, not a spike), or
- hard stop: close ≤ entry × (1 − 3.5%), or
- trailing stop: after the position has gained 2%, close ≤ peak × (1 − 4.5%), or
- time stop: held 120 steps (30 h) with 12 h momentum under +0.2%.

## Practice-window results (local exact simulator, tools/simulate.py)

Full practice window (288 steps, 2026-12-01T00:15Z – 2026-12-04T00:00Z):

- **Score 1,026,563,359,328 pBTC (1.026563 BTC)**
- Final BTC 1,044,874,427,230 pBTC (+4.49%)
- Worst drawdown 1.7524%
- 6 filled trades

Sub-windows (each replayed standalone from 1 BTC): first half 0.990550
(2 trades), second half 1.029263 (4 trades); quarters 1.000000 / 0.990550 /
1.000000 / 0.982878. The bot sat out the choppy first three quarters almost
entirely and made its money in the final quarter's broad rally — which is
the intended behaviour — but the standalone fourth quarter still scores
under 1.0 because a standalone run spends its first 48+ steps warming up
its EMAs mid-rally. Full experiment log: tools/RESULTS.md.

## Robustness choices

- Parameters were only accepted when they improved the full window without
  wrecking the sub-windows; a change that gained on the full window by
  adding a losing trade in the first half (efficiency threshold 0.30 →
  0.26) was rejected as overfitting.
- Fully deterministic: no randomness, no clock, no dict-order dependence;
  two runs over the practice window produce byte-identical decisions.
- Stdlib only, no network; a full 864-line run takes ~0.3 s of wall time
  locally (limit: 300 s), writes nothing to stderr, and answers malformed
  lines with hold so it can never fall out of lockstep.
