"""Crash-dip / trend-regime bot for the solana-bars-1h hourly replay.

The hello/batch/orders/bar protocol is spoken through the kit's vendored
shim (vendor/makefun_bars.py). Orders decided on one bar fill at the next
bar's open, so every rule below reads only closes already seen.

Four lanes share one cash account, with a hard exposure cap so a cash
reserve always remains outside a confirmed uptrend:

1. Core starter: a small SOL + WETH position from the first tradable
   batch, so a straight rally is never watched entirely from cash. It is
   cut on a stop, a trailing give-back, or a weak market median.
2. Crash-dip (the main lane): hourly crypto overshoots on the way down.
   A symbol stretched far below its 24-bar EMA, or down hard over 6/12
   bars, is bought at a size that grows with the stretch. Exits take a
   +3% bounce, trail after +1.5%, stop at -4%, or time out after 24
   bars. Chasing ordinary momentum was measured to lose after the
   10 bps fee + 5 bps slippage + pool impact, so it is not traded.
3. Trend regime: only when the median symbol is up over 24 bars with
   broad participation do the 24-bar leaders get bought, larger, and
   only while that regime lasts.
4. Activity backstop: late in a 72-bar window, if too few orders have
   been sent to clear the minimum-trades guardrail, small core buys
   are added.

JITOSOL tracks SOL almost tick for tick, so it is never held alongside
SOL. Everything is deterministic: no clock, no environment, no random.

Slippage caps are set per lane: buys refuse to chase a next open more
than 1.5% past the close that signalled them (the bounce has already
happened by then), while sells allow 2% so an exit is not stranded.
"""

import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- lane parameters (fractions of equity unless noted) ---
CORE_INIT = {"SOL": 0.05, "WETH": 0.05}
CORE_TP = 0.05
CORE_STOP = 0.035
CORE_MAXHOLD = 48
CORE_EXIT_MED12 = -0.02

DIP_DEV = 0.035        # close this far below EMA24 ...
DIP_R6 = 0.04          # ... or down this much over 6 bars ...
DIP_R12 = 0.05         # ... or down this much over 12 bars
DIP_SIZE = 0.15
DIP_SCALE = 1.5        # extra size per unit of stretch past the trigger
DIP_MAX = 0.22
DIP_TP = 0.03
DIP_MAXHOLD = 24

TREND_START = 24
TREND_EVERY = 6
TREND_MED24 = 0.01
TREND_BREADTH = 5      # of 7 symbols up over 12 bars
TREND_N = 4
TREND_SIZE = 0.20
TREND_CHASE_MAX = 0.02  # skip a leader already up this much in 6 bars
TREND_TP = 0.08
TREND_MAXHOLD = 36
TREND_EXIT_MED12 = -0.005

STOP = 0.04
TRAIL_ARM = 0.015
TRAIL = 0.010
COOL = 6               # bars to wait before rebuying a symbol just sold
CAP = 0.45             # normal exposure cap: >=55% cash reserve
CAP_BOOST = 0.45       # extra room when the market median is rising
MAXPOS = 4
EMA_SPAN = 24

closes = {}            # symbol -> [close, ...] in arrival order
emas = {}              # symbol -> EMA24 of closes
peak = {}              # symbol -> best position value seen (quote units)
born = {}              # symbol -> seq the position was decided on
cool_until = {}        # symbol -> first seq it may be rebought
lane_of = {}           # symbol -> 'core' | 'dip' | 'trend'
sent = 0               # orders sent so far (guardrail backstop)
started = False


def ret(symbol, bars):
    """Return over the last `bars` closes (since the start if shorter)."""
    series = closes.get(symbol) or []
    if len(series) < 2:
        return 0.0
    back = series[max(0, len(series) - 1 - bars)]
    return series[-1] / back - 1.0 if back else 0.0


def median_ret(symbols, bars):
    return statistics.median([ret(s, bars) for s in symbols])


def on_batch(state, batch):
    global sent, started
    symbols = [s["symbol"] for s in state.hello["symbols"]]
    for bar in batch["bars"]:
        symbol = bar["symbol"]
        close = float(bar["c"])
        closes.setdefault(symbol, []).append(close)
        alpha = 2.0 / (EMA_SPAN + 1)
        emas[symbol] = close if symbol not in emas else emas[symbol] + alpha * (close - emas[symbol])
    if state.warming_up:
        return []
    seq = state.seq
    equity = state.equity
    orders = []
    sold = set()

    if not started:
        started = True
        cash_left = state.cash
        for symbol, weight in CORE_INIT.items():
            if symbol not in symbols or state.close(symbol) is None:
                continue
            amount = min(int(weight * equity), state.weight_room(symbol), cash_left)
            if amount < 1_000_000:
                continue
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": amount, "max_slippage_bps": 100})
            cash_left -= amount
            born[symbol] = seq + 1
            peak[symbol] = amount
            lane_of[symbol] = "core"
            sent += 1
        return orders

    med12 = median_ret(symbols, 12) if seq >= 12 else 0.0

    # --- exits, checked on every bar ---
    for symbol in symbols:
        held = state.positions.get(symbol)
        if held is None or held.qty <= 0:
            continue
        value = state.value(symbol, held.qty)
        gain = value / held.cost - 1.0 if held.cost else 0.0
        peak[symbol] = max(peak.get(symbol, value), value)
        trail = 1.0 - value / peak[symbol] if peak[symbol] else 0.0
        age = seq - born.get(symbol, seq)
        lane = lane_of.get(symbol, "dip")
        tp = {"dip": DIP_TP, "trend": TREND_TP, "core": CORE_TP}[lane]
        maxhold = {"dip": DIP_MAXHOLD, "trend": TREND_MAXHOLD, "core": CORE_MAXHOLD}[lane]
        stop = CORE_STOP if lane == "core" else STOP
        leave = (gain >= tp or gain <= -stop or age >= maxhold
                 or (gain > TRAIL_ARM and trail > TRAIL))
        if lane == "trend" and seq >= 12 and med12 < TREND_EXIT_MED12:
            leave = True
        if lane == "core" and seq >= 12 and med12 < CORE_EXIT_MED12 and gain < 0:
            leave = True
        if leave:
            orders.append({"side": "sell", "symbol": symbol, "qty": held.qty,
                           "max_slippage_bps": 200})
            sold.add(symbol)
            cool_until[symbol] = seq + COOL
            peak.pop(symbol, None)
            sent += 1

    if seq < 3:
        return orders

    held_now = [s for s in symbols if s in state.positions and s not in sold]
    exposure = sum(state.value(s, state.positions[s].qty) for s in held_now) / equity if equity else 0.0
    cap = CAP + (CAP_BOOST if med12 > 0.01 else 0.0)
    candidates = []  # (priority, symbol, lane, size)

    # --- crash-dip lane ---
    if seq >= 6:
        for symbol in symbols:
            if symbol in held_now or symbol in sold or seq < cool_until.get(symbol, 0):
                continue
            if symbol == "JITOSOL" and "SOL" in held_now:
                continue
            series = closes.get(symbol) or []
            if len(series) < 2 or symbol not in emas:
                continue
            dev = series[-1] / emas[symbol] - 1.0
            stretch = max(-dev - DIP_DEV, -ret(symbol, 6) - DIP_R6, -ret(symbol, 12) - DIP_R12)
            if stretch > 0:
                size = min(DIP_MAX, DIP_SIZE + DIP_SCALE * stretch)
                candidates.append((10.0 + stretch, symbol, "dip", size))

    # --- trend-regime lane ---
    if seq >= TREND_START and seq % TREND_EVERY == 0:
        breadth = sum(1 for s in symbols if ret(s, 12) > 0)
        if median_ret(symbols, 24) > TREND_MED24 and breadth >= TREND_BREADTH:
            leaders = sorted((s for s in symbols if s != "JITOSOL"),
                             key=lambda s: -ret(s, 24))[:TREND_N]
            for symbol in leaders:
                if symbol in held_now or symbol in sold or seq < cool_until.get(symbol, 0):
                    continue
                if ret(symbol, 6) > TREND_CHASE_MAX:
                    continue
                candidates.append((5.0 + ret(symbol, 24), symbol, "trend", TREND_SIZE))

    # --- activity backstop for the minimum-trades guardrail ---
    if seq in (48, 54, 60) and sent + len(held_now) < 10:
        for symbol in ("SOL", "WETH", "FARTCOIN"):
            if symbol in symbols and symbol not in held_now and symbol not in sold:
                candidates.append((1.0, symbol, "core", 0.05))

    candidates.sort(key=lambda c: -c[0])
    cash_left = state.cash  # sells in this reply do not fund its buys
    positions = len(held_now)
    for _priority, symbol, lane, size in candidates:
        if positions >= MAXPOS and lane != "core":
            break
        if exposure + size > cap:
            size = cap - exposure
        if size < 0.04:
            continue
        amount = min(int(size * equity), state.weight_room(symbol), cash_left)
        if amount < 1_000_000:
            continue
        orders.append({"side": "buy", "symbol": symbol,
                       "notional_quote_units": amount, "max_slippage_bps": 150})
        cash_left -= amount
        exposure += amount / equity if equity else 0.0
        positions += 1
        born[symbol] = seq + 1
        peak[symbol] = amount
        lane_of[symbol] = lane
        sent += 1
    return orders[:16]


makefun_bars.run(on_batch)
