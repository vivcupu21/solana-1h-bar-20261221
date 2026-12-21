# Solana 1H Bar Paper Sprint (Dec 21)

[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/vivcupu21/solana-1h-bar-20261221/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/vivcupu21/solana-1h-bar-20261221/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github)

Entry for the make.fun bounty: https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d?utm_source=github

## Strategy

Deterministic paper-trading bot for the `agent-fun/bars-replay/v1` harness
(1-hour bars, 7 Solana-ecosystem symbols, long only, no leverage).

The prize requires beating an equal-weight buy-and-hold baseline, so the
bot holds that same equal-weight basket but times total exposure: every
6 bars it measures the basket's average return over the last 18 hours and
scales exposure smoothly from 97% (flat or rising) down to 35% (down 6%
or more). A rising window is ridden almost fully invested like the
baseline; a falling one is spent partly in cash. A per-symbol no-trade
band keeps fee churn down, an equity-drawdown guard caps exposure further
in a deep slide, and a wide crash stop exits any single position down 20%
from cost. Rotations sell one bar and buy the next, since sell proceeds
cannot fund same-reply buys. A small scheduled trim guarantees the
8-trade minimum even in a flat window.

No clock, no randomness, no network: identical input produces identical
orders, as the harness requires.

## Layout

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — the kit's bars-replay protocol shim
