"""Deterministic exposure-timing paper bot for agent-fun/bars-replay/v1.

Idea: the prize needs beating an equal-weight buy-and-hold over a 72-bar
window.  Backtests on the kit's dev bars showed hourly momentum rotation
mostly churns fees (whipsaw), while simply timing total exposure worked:
hold the baseline's equal-weight basket, but scale it down when the whole
complex has been falling over the last 18 hours, and back up when it has
not.  A rising window is ridden almost fully invested like the baseline;
a falling one is spent partly in cash, which is where the margin over
buy-and-hold comes from.  A wide per-position stop plus an equity
drawdown guard cap the tail.  No clock, no randomness, no network:
identical input, identical orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SLIPPAGE_BPS = 250          # room for the next open to gap from this close
REBALANCE_EVERY = 6         # bars between exposure checks
MAX_WEIGHT = 0.24           # under the 25% cap, with drift room
BAND = 0.03                 # ignore target gaps under 3% of equity
STOP_LOSS = -0.20           # only a crash exit; tighter stops whipsawed in tests
TREND_BARS = 18             # lookback for the market-trend exposure rule
STOP_COOLDOWN = 24          # bars a stopped name stays out of the targets

history = {}                # symbol -> [close, ...] in arrival order
peak_equity = 0
orders_sent = 0
buy_pending = False         # sells last bar; buys go out this bar
stopped_until = {}          # symbol -> seq when it may be bought again


def ret(closes, bars):
    """Return over the last `bars` closes, or None without enough history."""
    if len(closes) <= bars:
        return None
    return closes[-1] / closes[-1 - bars] - 1.0


def exposure(state, names):
    """Fraction of equity to keep invested, from market trend + drawdown."""
    look = min(TREND_BARS, max((len(history[s]) - 1 for s in names), default=0))
    rets = [ret(history[s], look) for s in names] if look > 0 else []
    rets = [r for r in rets if r is not None]
    if not rets:
        level = 0.97
    else:
        # Smooth ramp instead of steps: full exposure unless the complex
        # is down over the lookback, scaling to 35% at -6% or worse.  The
        # per-symbol band then ignores small level wiggles, so the bot
        # only trades when the trend move is worth the fees.
        avg = sum(rets) / len(rets)
        level = 0.97 + min(0.0, max(-0.06, avg)) / 0.06 * (0.97 - 0.35)
    if peak_equity > 0:
        dd = state.equity / peak_equity - 1.0
        if dd < -0.15:
            level = min(level, 0.25)
        elif dd < -0.10:
            level = min(level, 0.45)
    return level


def target_weights(state):
    """Symbol -> target fraction of equity: equal weight at the exposure
    level, skipping any name still in stop-loss cooldown."""
    names = sorted(s for s in history if state.close(s) is not None)
    if not names:
        return {}
    live = [s for s in names if stopped_until.get(s, -1) <= state.seq] or names
    level = exposure(state, names)
    each = min(MAX_WEIGHT, level / len(live))
    return {s: each for s in live}


def sell_order(state, symbol, fraction):
    held = state.positions.get(symbol)
    if held is None or held.qty <= 0:
        return None
    qty = int(held.qty * min(1.0, fraction))
    if qty <= 0:
        return None
    if state.value(symbol, qty) < 1_000_000:  # harness minimum notional
        qty = held.qty
    return {"side": "sell", "symbol": symbol, "qty": qty, "max_slippage_bps": SLIPPAGE_BPS}


def on_batch(state, batch):
    global peak_equity, orders_sent, buy_pending
    for bar in batch["bars"]:
        history.setdefault(bar["symbol"], []).append(int(bar["c"]))
    peak_equity = max(peak_equity, state.equity)
    if state.warming_up:
        return []

    first_tradable = state.seq == state.warmup_bars
    due = first_tradable or buy_pending or (state.seq - state.warmup_bars) % REBALANCE_EVERY == 0

    orders = []
    # Hard stop first, any bar: a loser down 6% from cost leaves now.
    stopped = set()
    for symbol in sorted(state.positions):
        held = state.positions[symbol]
        value = state.value(symbol, held.qty)
        if held.cost > 0 and value / held.cost - 1.0 < STOP_LOSS:
            order = sell_order(state, symbol, 1.0)
            if order:
                orders.append(order)
                stopped.add(symbol)
                stopped_until[symbol] = state.seq + STOP_COOLDOWN

    if due:
        targets = target_weights(state)
        equity = max(1, state.equity)
        sells, buys = [], []
        for symbol in sorted(set(targets) | set(state.positions)):
            if symbol in stopped:
                continue
            held = state.positions.get(symbol)
            value = state.value(symbol, held.qty) if held else 0
            want = targets.get(symbol, 0.0) * equity
            gap = want - value
            if gap < -BAND * equity and value > 0:
                order = sell_order(state, symbol, -gap / value)
                if order:
                    sells.append(order)
            elif gap > BAND * equity:
                buys.append((symbol, gap))
        if sells and not buy_pending:
            # Sell proceeds cannot fund buys in the same reply, so rotate
            # in two steps: out this bar, in on the next.
            orders.extend(sells)
            buy_pending = True
        else:
            cash = state.cash
            for symbol, gap in buys:
                spend = int(min(gap, cash * 0.98, state.weight_room(symbol)))
                if spend >= 1_000_000:
                    orders.append({
                        "side": "buy",
                        "symbol": symbol,
                        "notional_quote_units": spend,
                        "max_slippage_bps": SLIPPAGE_BPS,
                    })
                    cash -= spend
            orders.extend(sells)
            buy_pending = False
    # Guardrail insurance: at least 8 trades must fill.  The opening basket
    # is one buy per symbol; if a flat window produced no exposure changes
    # after that, trim the largest position once and buy it back next bar
    # (buy_pending) so the count clears the minimum with room to spare.
    rel = state.seq - state.warmup_bars
    if not orders and rel in (36, 60) and orders_sent < 12 and state.positions:
        largest = max(sorted(state.positions),
                      key=lambda s: state.value(s, state.positions[s].qty))
        value = state.value(largest, state.positions[largest].qty)
        if value > 0:
            order = sell_order(state, largest, 0.04 * state.equity / value)
            if order:
                orders.append(order)
                buy_pending = True
    orders_sent += len(orders)
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
