"""
ichimoku_engine.py
==================
Pure pandas/numpy engine for the three long-only Ichimoku strategies used by
`ichimoku_dashboard.py`.  No Streamlit imports here, so this module can be
imported, unit-tested and reused from a notebook or a cron job.

Colour convention used throughout (TradingView default):
    Tenkan-sen (9)  = BLUE line
    Kijun-sen  (26) = RED line
    Kumo top        = max(Senkou A, Senkou B)  == "senkou_max"
    Kumo bottom     = min(Senkou A, Senkou B)  == "senkou_min"

STRATEGY 1 — "Kumo Pullback"  (state machine, long only)
    1. Breakout : close > senkou_max while the previous bar closed at/below it
                  -> ARMS the setup.
    2. Regime   : tenkan > kijun must hold at the breakout bar AND at entry.
    3. Trigger  : on a LATER bar  low <= tenkan  AND  close > tenkan
                  AND close > senkou_max.  ("wick into the blue line, close
                  back above it")  -> enter at that bar's close.
    4. Stop     : exit on any bar whose close < kijun.
    5. Target 1 : +TP_PCT (default 5%) from entry -> scale out half.
    6. Runner   : exit on a bear TK cross (tenkan < kijun), with the
                  kijun-close stop still live underneath.

STRATEGY 2 — "TK Cross Below Cloud"
    close > tenkan AND close > kijun
    AND a bullish tenkan/kijun cross happened within `cross_lb` bars
    AND tenkan sloping up
    AND price below OR inside the cloud (close < senkou_max)
    Exit: trail until a bar closes below the kijun (red line).

STRATEGY 3 — "TK Stack Below Cloud"
    close > tenkan AND close > kijun AND tenkan > kijun
    AND tenkan sloping up AND kijun sloping up
    AND price strictly BELOW the cloud (close < senkou_min)
    Exit: trail until a bar closes below the kijun (red line).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# ─── PORTFOLIO / SIM CONSTANTS ────────────────────────────────────────────────
INITIAL_CAPITAL  = 100_000
POSITION_SIZE    = 5_000
MAX_POSITIONS    = 20
PARTIAL_FRACTION = 0.50      # fraction scaled out at target 1 (strategy 1)
MIN_BARS         = 140       # need 52+26 bars before any signal is even possible

DEFAULT_PARAMS = {
    "tenkan_p":  9,
    "kijun_p":   26,
    "senkou_p":  52,
    "shift":     26,
    "slope_lb":  3,     # bars used to measure "sloping upwards"
    "cross_lb":  3,     # how recent the TK gold cross must be (strategy 2)
    "max_wait":  30,    # max bars to wait for the pullback after a breakout
    "tp_pct":    0.05,  # target 1 = +5%
    "adx_min":   0.0,   # 0 = ADX filter OFF
    "adx_period": 14,
    # ── strategy 4: Chikou Break (Ichimoku video) ──
    "chikou_cross_lb": 12,   # how recent the below-kumo gold cross must be
    "chikou_clear":    3,    # bars of old price the Chikou must clear
    "swing_lb":        10,   # swing lookback for the hard stop
    "stop_buffer":     0.005,
    # ── strategy 5: Buildup Breakout (price-action video) ──
    "range_bars":    80,     # length of the prior range
    "range_max_pct": 0.35,   # range height as a fraction of resistance
    "buildup_bars":  10,     # length of the tight consolidation at resistance
    "buildup_tight": 0.06,   # buildup height as a fraction of its low
    "atr_period":    20,
    "atr_mult":      1.0,    # stop = buildup low - 1 x ATR
    "partial_rr":    2.0,    # scale out half at 2R
    "trail_ma":      20,     # ride the trend with this MA (20 or 50)
}


# ─── INDICATORS ───────────────────────────────────────────────────────────────
def ichimoku(df: pd.DataFrame, tenkan_p=9, kijun_p=26, senkou_p=52, shift=26):
    """Standard Ichimoku lines.  Returns tenkan, kijun, senkou_max, senkou_min."""
    hi, lo = df["High"], df["Low"]
    tenkan = (hi.rolling(tenkan_p).max() + lo.rolling(tenkan_p).min()) / 2
    kijun  = (hi.rolling(kijun_p).max()  + lo.rolling(kijun_p).min())  / 2
    sen_a  = ((tenkan + kijun) / 2).shift(shift)
    sen_b  = ((hi.rolling(senkou_p).max() + lo.rolling(senkou_p).min()) / 2).shift(shift)
    return pd.DataFrame(
        {
            "tenkan": tenkan,
            "kijun": kijun,
            "senkou_a": sen_a,
            "senkou_b": sen_b,
            "senkou_max": np.maximum(sen_a, sen_b),   # cloud TOP
            "senkou_min": np.minimum(sen_a, sen_b),   # cloud BOTTOM
        },
        index=df.index,
    )


def adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    hi, lo, cl = df["High"], df["Low"], df["Close"]
    up_move, down_move = hi.diff(), -lo.diff()
    plus_dm  = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    prev_cl = cl.shift(1)
    tr = pd.concat([(hi - lo), (hi - prev_cl).abs(), (lo - prev_cl).abs()],
                   axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / period, adjust=False).mean()
    p = pd.Series(plus_dm,  index=df.index).ewm(alpha=1 / period, adjust=False).mean()
    m = pd.Series(minus_dm, index=df.index).ewm(alpha=1 / period, adjust=False).mean()
    plus_di  = 100 * (p / atr.replace(0, np.nan))
    minus_di = 100 * (m / atr.replace(0, np.nan))
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / period, adjust=False).mean()


def atr(df: pd.DataFrame, period: int = 20) -> pd.Series:
    """Simple-average True Range (the flavour used in the price-action video)."""
    hi, lo, prev_cl = df["High"], df["Low"], df["Close"].shift(1)
    tr = pd.concat([(hi - lo), (hi - prev_cl).abs(), (lo - prev_cl).abs()],
                   axis=1).max(axis=1)
    return tr.rolling(period).mean()


def build_arrays(df: pd.DataFrame, params: dict | None = None) -> dict:
    """Everything the strategies need, as flat numpy arrays."""
    p = {**DEFAULT_PARAMS, **(params or {})}
    df = df.sort_index()
    ichi = ichimoku(df, p["tenkan_p"], p["kijun_p"], p["senkou_p"], p["shift"])
    return {
        "sma20": df["Close"].rolling(20).mean().to_numpy(dtype=float),
        "sma50": df["Close"].rolling(50).mean().to_numpy(dtype=float),
        "atr": atr(df, p["atr_period"]).to_numpy(dtype=float),
        "df": df,
        "dates": df.index,
        "n": len(df),
        "o": df["Open"].to_numpy(dtype=float),
        "h": df["High"].to_numpy(dtype=float),
        "l": df["Low"].to_numpy(dtype=float),
        "c": df["Close"].to_numpy(dtype=float),
        "tenkan": ichi["tenkan"].to_numpy(dtype=float),
        "kijun": ichi["kijun"].to_numpy(dtype=float),
        "senkou_a": ichi["senkou_a"].to_numpy(dtype=float),
        "senkou_b": ichi["senkou_b"].to_numpy(dtype=float),
        "senkou_max": ichi["senkou_max"].to_numpy(dtype=float),
        "senkou_min": ichi["senkou_min"].to_numpy(dtype=float),
        "adx": adx(df, p["adx_period"]).to_numpy(dtype=float),
    }


def _nan(*vals) -> bool:
    return any(v is None or (isinstance(v, float) and np.isnan(v)) for v in vals)


def _start_bar(p: dict, strat: str | None = None) -> int:
    base = p["senkou_p"] + p["shift"] + max(p["slope_lb"], p["cross_lb"], 5) + 1
    if strat == "Chikou Break":
        base += p["shift"] + p["chikou_clear"] + p["swing_lb"]
    elif strat == "Buildup Breakout":
        base = max(base, p["range_bars"] + p["buildup_bars"] + 55)
    return base


def _adx_ok(A, i, p) -> bool:
    if p["adx_min"] <= 0:
        return True
    v = A["adx"][i]
    return bool(not np.isnan(v) and v >= p["adx_min"])


# ══════════════════════════════════════════════════════════════════════════════
# STRATEGY 1 — KUMO PULLBACK (state machine)
# ══════════════════════════════════════════════════════════════════════════════
def pullback_state(A: dict, params: dict) -> dict:
    """Walk the bars once and return:
        armed[i]     -> a live (un-triggered) breakout exists entering bar i
        arm_idx[i]   -> index of the breakout bar that armed it (-1 if none)
        breakout[i]  -> bar i is itself a valid arming breakout
        entries      -> list of dicts {entry_idx, arm_idx}
    """
    p = {**DEFAULT_PARAMS, **(params or {})}
    n = A["n"]
    c, l = A["c"], A["l"]
    t, k, smax = A["tenkan"], A["kijun"], A["senkou_max"]

    armed_arr = np.zeros(n, dtype=bool)
    arm_idx_arr = np.full(n, -1, dtype=int)
    breakout_arr = np.zeros(n, dtype=bool)
    entries: list[dict] = []

    armed, arm_bar = False, -1
    for i in range(max(1, _start_bar(p)), n):
        if _nan(c[i], c[i - 1], smax[i], smax[i - 1], t[i], k[i], l[i]):
            continue

        # ── state entering this bar (before the trigger check) ──
        armed_arr[i] = armed
        arm_idx_arr[i] = arm_bar if armed else -1

        # ── 3. pullback trigger (must be a LATER bar than the breakout) ──
        if armed and i > arm_bar:
            if t[i] < k[i]:                       # 2. regime broke -> disarm
                armed, arm_bar = False, -1
                armed_arr[i] = False
                arm_idx_arr[i] = -1
            elif (i - arm_bar) > p["max_wait"]:   # stale setup -> disarm
                armed, arm_bar = False, -1
                armed_arr[i] = False
                arm_idx_arr[i] = -1
            elif (l[i] <= t[i] and c[i] > t[i] and c[i] > smax[i]
                  and _adx_ok(A, i, p)):
                entries.append({"entry_idx": i, "arm_idx": arm_bar,
                                "bars_waited": i - arm_bar})
                armed, arm_bar = False, -1

        # ── 1. breakout arms (or re-arms) the setup ──
        if c[i] > smax[i] and c[i - 1] <= smax[i - 1] and t[i] > k[i]:
            breakout_arr[i] = True
            armed, arm_bar = True, i

    return {"armed": armed_arr, "arm_idx": arm_idx_arr,
            "breakout": breakout_arr, "entries": entries}


def signals_pullback(A: dict, params: dict) -> list[dict]:
    return pullback_state(A, params)["entries"]


def conds_pullback(A: dict, i: int, params: dict, state: dict | None = None):
    """Ordered (label, bool) list describing bar i for the screener."""
    p = {**DEFAULT_PARAMS, **(params or {})}
    if state is None:
        state = pullback_state(A, p)
    c, l = A["c"][i], A["l"][i]
    t, k, smax = A["tenkan"][i], A["kijun"][i], A["senkou_max"][i]
    if _nan(c, l, t, k, smax):
        return None
    armed = bool(state["armed"][i])
    aidx = int(state["arm_idx"][i])
    ago = (i - aidx) if aidx >= 0 else None
    rows = [
        (f"Kumo breakout armed{'' if ago is None else f' ({ago} bars ago)'}", armed),
        ("Tenkan > Kijun (regime)", bool(t > k)),
        ("Close > cloud top", bool(c > smax)),
        ("Wick tagged Tenkan (low ≤ T)", bool(l <= t)),
        ("Close back above Tenkan", bool(c > t)),
    ]
    if p["adx_min"] > 0:
        rows.append((f"ADX ≥ {p['adx_min']:g}", _adx_ok(A, i, p)))
    return rows


# ══════════════════════════════════════════════════════════════════════════════
# STRATEGY 2 — TK CROSS BELOW / INSIDE CLOUD
# ══════════════════════════════════════════════════════════════════════════════
def gold_cross_flags(A: dict) -> np.ndarray:
    t, k, n = A["tenkan"], A["kijun"], A["n"]
    out = np.zeros(n, dtype=bool)
    for j in range(1, n):
        if _nan(t[j], k[j], t[j - 1], k[j - 1]):
            continue
        out[j] = bool(t[j] > k[j] and t[j - 1] <= k[j - 1])
    return out


def conds_tk_cross(A, i, params, state=None):
    p = {**DEFAULT_PARAMS, **(params or {})}
    if state is None:
        state = {"cross": gold_cross_flags(A)}
    lb = p["slope_lb"]
    c = A["c"][i]
    t, k, smax = A["tenkan"][i], A["kijun"][i], A["senkou_max"][i]
    tp_ = A["tenkan"][i - lb]
    if _nan(c, t, k, smax, tp_):
        return None
    j0 = max(1, i - p["cross_lb"] + 1)
    recent_cross = bool(state["cross"][j0:i + 1].any())
    rows = [
        ("Close > Tenkan (blue)", bool(c > t)),
        ("Close > Kijun (red)", bool(c > k)),
        (f"Blue crossed above red (≤{p['cross_lb']} bars)", recent_cross),
        ("Tenkan sloping up", bool(t > tp_)),
        ("Price below / inside cloud", bool(c < smax)),
    ]
    if p["adx_min"] > 0:
        rows.append((f"ADX ≥ {p['adx_min']:g}", _adx_ok(A, i, p)))
    return rows


# ══════════════════════════════════════════════════════════════════════════════
# STRATEGY 3 — TK STACK STRICTLY BELOW CLOUD
# ══════════════════════════════════════════════════════════════════════════════
def conds_tk_stack(A, i, params, state=None):
    p = {**DEFAULT_PARAMS, **(params or {})}
    lb = p["slope_lb"]
    c = A["c"][i]
    t, k, smin = A["tenkan"][i], A["kijun"][i], A["senkou_min"][i]
    tp_, kp_ = A["tenkan"][i - lb], A["kijun"][i - lb]
    if _nan(c, t, k, smin, tp_, kp_):
        return None
    rows = [
        ("Close > Tenkan (blue)", bool(c > t)),
        ("Close > Kijun (red)", bool(c > k)),
        ("Tenkan > Kijun", bool(t > k)),
        ("Tenkan sloping up", bool(t > tp_)),
        ("Kijun sloping up", bool(k > kp_)),
        ("Price below cloud", bool(c < smin)),
    ]
    if p["adx_min"] > 0:
        rows.append((f"ADX ≥ {p['adx_min']:g}", _adx_ok(A, i, p)))
    return rows


# ══════════════════════════════════════════════════════════════════════════════
# STRATEGY 4 — CHIKOU BREAK after a below-Kumo TK cross
# (mechanised from the Ichimoku video — see strategy_docs.SOURCE_NOTES)
#   1. prior downtrend  ->  2. TK gold cross BELOW the kumo (heads-up only)
#   3. WAIT             ->  4. enter when the Chikou span clears the old candles
#   stop below kijun / swing, then ride it while the kijun is respected
# ══════════════════════════════════════════════════════════════════════════════
def below_kumo_cross_state(A: dict, params: dict | None = None) -> dict:
    """Gold crosses that happen with the Tenkan below the cloud bottom, plus
    for every bar the index of the most recent such cross."""
    p = {**DEFAULT_PARAMS, **(params or {})}
    t, k, smin = A["tenkan"], A["kijun"], A["senkou_min"]
    c, n = A["c"], A["n"]
    cross = np.zeros(n, dtype=bool)
    downtrend = np.zeros(n, dtype=bool)
    for j in range(1, n):
        if _nan(t[j], k[j], t[j - 1], k[j - 1], smin[j], c[j]):
            continue
        if t[j] > k[j] and t[j - 1] <= k[j - 1] and t[j] < smin[j]:
            cross[j] = True
            downtrend[j] = bool(c[j] < smin[j])   # price under the cloud = downtrend
    last = np.full(n, -1, dtype=int)
    cur = -1
    for j in range(n):
        if cross[j]:
            cur = j
        last[j] = cur
    return {"cross": cross, "last": last, "downtrend": downtrend}


def _chikou_ref(A, i, p):
    """Highest high of the block of old candles the Chikou span must clear.
    The Chikou is today's close plotted `shift` bars back, so it has to beat
    the highs around that point."""
    end = i - p["shift"]
    start = end - p["chikou_clear"] + 1
    if start < 0:
        return np.nan
    return float(np.nanmax(A["h"][start:end + 1]))


def conds_chikou(A, i, params, state=None):
    p = {**DEFAULT_PARAMS, **(params or {})}
    if state is None:
        state = below_kumo_cross_state(A, p)
    if i < _start_bar(p, "Chikou Break"):
        return None
    c, t, k = A["c"][i], A["tenkan"][i], A["kijun"][i]
    ref, ref_prev = _chikou_ref(A, i, p), _chikou_ref(A, i - 1, p)
    if _nan(c, t, k, ref, ref_prev):
        return None
    ci = int(state["last"][i])
    fresh_cross = ci >= 0 and (i - ci) <= p["chikou_cross_lb"]
    rows = [
        (f"Gold cross below kumo (≤{p['chikou_cross_lb']} bars)", bool(fresh_cross)),
        ("Downtrend before the cross", bool(fresh_cross and state["downtrend"][ci])),
        ("Tenkan > Kijun still", bool(t > k)),
        ("Chikou clears old candles", bool(c > ref)),
        ("Fresh break (not already clear)", bool(A["c"][i - 1] <= ref_prev)),
    ]
    if p["adx_min"] > 0:
        rows.append((f"ADX ≥ {p['adx_min']:g}", _adx_ok(A, i, p)))
    return rows


def signals_chikou(A, params):
    return _signals_from_conds(A, params, conds_chikou,
                               lambda a: below_kumo_cross_state(a, params),
                               strat="Chikou Break")


def stop_chikou(A, i, p):
    """Video rule: stop below the Kijun or the nearest swing — take the wider."""
    lo = float(np.nanmin(A["l"][max(0, i - p["swing_lb"]):i + 1]))
    base = min(A["kijun"][i], lo)
    return base * (1 - p["stop_buffer"])


# ══════════════════════════════════════════════════════════════════════════════
# STRATEGY 5 — BUILDUP BREAKOUT (BWAB)
# (mechanised from the price-action video — techniques 2, 6, 8 and 10)
#   prior range -> tight buildup pressed against resistance -> the 20MA catches
#   up to the buildup lows -> buy the close above the buildup high.
#   Stop = buildup low - 1 x ATR (never right at the level).
#   Exits: scale out at 2R, then trail the 20/50 MA.
# ══════════════════════════════════════════════════════════════════════════════
def _buildup_levels(A, i, p):
    """(buildup low, buildup high, range resistance, range low, atr_bu, atr_rng)"""
    b0, b1 = i - p["buildup_bars"], i - 1            # buildup = bars before break
    r0, r1 = i - p["range_bars"], b0 - 1             # the range that precedes it
    if r0 < 1 or r1 <= r0 or b0 < 1:
        return None
    bu_lo = float(np.nanmin(A["l"][b0:b1 + 1]))
    bu_hi = float(np.nanmax(A["h"][b0:b1 + 1]))
    rng_hi = float(np.nanmax(A["h"][r0:r1 + 1]))
    rng_lo = float(np.nanmin(A["l"][r0:r1 + 1]))
    tr_bu = float(np.nanmean(A["h"][b0:b1 + 1] - A["l"][b0:b1 + 1]))
    tr_rng = float(np.nanmean(A["h"][r0:r1 + 1] - A["l"][r0:r1 + 1]))
    if _nan(bu_lo, bu_hi, rng_hi, rng_lo) or bu_lo <= 0 or rng_hi <= 0:
        return None
    return bu_lo, bu_hi, rng_hi, rng_lo, tr_bu, tr_rng


def conds_buildup(A, i, params, state=None):
    p = {**DEFAULT_PARAMS, **(params or {})}
    if i < _start_bar(p, "Buildup Breakout"):
        return None
    lv = _buildup_levels(A, i, p)
    if lv is None:
        return None
    bu_lo, bu_hi, rng_hi, rng_lo, tr_bu, tr_rng = lv
    c, cp = A["c"][i], A["c"][i - 1]
    ma = A["sma20"][i]
    if _nan(c, cp, ma):
        return None
    rows = [
        (f"Prior range ({p['range_bars']} bars) contained",
         bool((rng_hi - rng_lo) / rng_hi <= p["range_max_pct"])),
        (f"Tight buildup ({p['buildup_bars']} bars) at resistance",
         bool((bu_hi - bu_lo) / bu_lo <= p["buildup_tight"]
              and bu_hi >= rng_hi * 0.98)),
        ("20MA caught up to buildup lows", bool(ma >= bu_lo)),
        ("Volatility contracted vs the range", bool(tr_rng > 0 and tr_bu < tr_rng)),
        ("Close breaks the buildup high", bool(c > bu_hi and cp <= bu_hi)),
    ]
    if p["adx_min"] > 0:
        rows.append((f"ADX ≥ {p['adx_min']:g}", _adx_ok(A, i, p)))
    return rows


def signals_buildup(A, params):
    return _signals_from_conds(A, params, conds_buildup, None,
                               strat="Buildup Breakout")


def stop_buildup(A, i, p):
    lv = _buildup_levels(A, i, p)
    a = A["atr"][i]
    if lv is None or np.isnan(a):
        return np.nan
    return lv[0] - p["atr_mult"] * a          # 1 ATR below the buildup low


def _signals_from_conds(A, params, conds_fn, state_fn=None, strat=None):
    """Fire on the FIRST bar of every run where all conditions are true."""
    p = {**DEFAULT_PARAMS, **(params or {})}
    state = state_fn(A) if state_fn else None
    out, prev_ok = [], False
    for i in range(_start_bar(p, strat), A["n"]):
        cl = conds_fn(A, i, p, state)
        ok = bool(cl) and all(v for _, v in cl)
        if ok and not prev_ok:
            out.append({"entry_idx": i})
        prev_ok = ok
    return out


def signals_tk_cross(A, params):
    return _signals_from_conds(A, params, conds_tk_cross,
                               lambda a: {"cross": gold_cross_flags(a)})


def signals_tk_stack(A, params):
    return _signals_from_conds(A, params, conds_tk_stack)


# ─── REGISTRY ─────────────────────────────────────────────────────────────────
STRATEGIES = {
    "Kumo Pullback": {
        "signals": signals_pullback,
        "conds": conds_pullback,
        "state": pullback_state,
        "style": "pullback",
        "blurb": ("Cloud breakout **arms** the setup → wait for a wick into the "
                  "Tenkan that closes back above it → enter that close. "
                  "Stop = close < Kijun · scale out at target · runner exits on a "
                  "bear TK cross."),
    },
    "TK Cross Below Cloud": {
        "signals": signals_tk_cross,
        "conds": conds_tk_cross,
        "state": lambda A, p=None: {"cross": gold_cross_flags(A)},
        "style": "trail",
        "blurb": ("Price above both lines, fresh blue-over-red cross with the blue "
                  "line rising, price still below **or inside** the cloud. "
                  "Trail until a bar closes below the red line."),
    },
    "TK Stack Below Cloud": {
        "signals": signals_tk_stack,
        "conds": conds_tk_stack,
        "state": lambda A, p=None: None,
        "style": "trail",
        "blurb": ("Price above both lines, blue above red, **both** lines sloping "
                  "up, and price still entirely below the cloud. "
                  "Trail until a bar closes below the red line."),
    },
    "Chikou Break": {
        "signals": signals_chikou,
        "conds": conds_chikou,
        "state": below_kumo_cross_state,
        "style": "chikou",
        "blurb": ("From the Ichimoku video: a gold cross **below** the kumo is only "
                  "a heads-up — you wait, then enter on the candle where the "
                  "**Chikou span clears the old price action**. Stop below the "
                  "Kijun/swing, then ride it as long as the Kijun is respected."),
    },
    "Buildup Breakout": {
        "signals": signals_buildup,
        "conds": conds_buildup,
        "state": lambda A, p=None: None,
        "style": "buildup",
        "blurb": ("From the price-action video (BWAB): a long range, then a tight "
                  "buildup pressed against resistance while the 20MA catches up to "
                  "the buildup lows and volatility contracts → buy the close above "
                  "the buildup high. Stop **1×ATR below the buildup low**, scale at "
                  "2R, trail the MA."),
    },
}


# ─── TRADE SIMULATION ─────────────────────────────────────────────────────────
def _result(legs, idx, dates):
    return {"exit_idx": idx, "exit_date": dates[idx], "legs": legs}


def simulate(e: dict, shares: int) -> dict:
    """Simulate one long trade.  Legs are (price, date, bar_idx, reason, shares)."""
    A = e["A"]
    c, h, k, t, dates, n = A["c"], A["h"], A["kijun"], A["tenkan"], A["dates"], A["n"]
    i0 = e["entry_idx"]
    legs: list[tuple] = []

    if e["style"] == "pullback":
        sh1 = int(shares * PARTIAL_FRACTION)
        rem = shares
        took_tp = sh1 <= 0
        tp = e["tp1"]
        for j in range(i0 + 1, n):
            if _nan(k[j], t[j], c[j]):
                continue
            if not took_tp and h[j] >= tp:            # 5. scale out at target 1
                legs.append((tp, dates[j], j, "tp1", sh1))
                rem -= sh1
                took_tp = True
                if rem <= 0:
                    return _result(legs, j, dates)
            if c[j] < k[j]:                           # 4. kijun-close stop
                legs.append((c[j], dates[j], j, "kijun_stop", rem))
                return _result(legs, j, dates)
            if t[j] < k[j]:                           # 6. bear TK cross
                legs.append((c[j], dates[j], j, "tk_bear_cross", rem))
                return _result(legs, j, dates)
        legs.append((c[n - 1], dates[n - 1], n - 1, "open_end", rem))
        return _result(legs, n - 1, dates)

    if e["style"] == "chikou":
        # hard stop below kijun/swing (intrabar), otherwise ride it while the
        # kijun is respected — "no momentum, no trade" cuts both ways
        stop = e["init_stop"]
        for j in range(i0 + 1, n):
            if A["l"][j] <= stop:
                legs.append((stop, dates[j], j, "swing_stop", shares))
                return _result(legs, j, dates)
            if _nan(k[j], c[j]):
                continue
            if c[j] < k[j]:
                legs.append((c[j], dates[j], j, "kijun_close_exit", shares))
                return _result(legs, j, dates)
        legs.append((c[n - 1], dates[n - 1], n - 1, "open_end", shares))
        return _result(legs, n - 1, dates)

    if e["style"] == "buildup":
        # ATR stop under the buildup, scale at 2R, then trail the MA
        ma = A["sma50"] if e.get("trail_ma") == 50 else A["sma20"]
        stop, tp = e["init_stop"], e["tp1"]
        sh1 = int(shares * PARTIAL_FRACTION)
        rem = shares
        took_tp = sh1 <= 0
        for j in range(i0 + 1, n):
            if A["l"][j] <= stop:
                legs.append((stop, dates[j], j, "atr_stop", rem))
                return _result(legs, j, dates)
            if not took_tp and A["h"][j] >= tp:
                legs.append((tp, dates[j], j, "tp_2R", sh1))
                rem -= sh1
                took_tp = True
                if rem <= 0:
                    return _result(legs, j, dates)
            if took_tp and not _nan(ma[j], c[j]) and c[j] < ma[j]:
                legs.append((c[j], dates[j], j, "ma_trail", rem))
                return _result(legs, j, dates)
        legs.append((c[n - 1], dates[n - 1], n - 1, "open_end", rem))
        return _result(legs, n - 1, dates)

    # "trail" style — single exit on the first close below the kijun
    for j in range(i0 + 1, n):
        if _nan(k[j], c[j]):
            continue
        if c[j] < k[j]:
            legs.append((c[j], dates[j], j, "kijun_close_exit", shares))
            return _result(legs, j, dates)
    legs.append((c[n - 1], dates[n - 1], n - 1, "open_end", shares))
    return _result(legs, n - 1, dates)


# ─── SIGNAL SCAN ──────────────────────────────────────────────────────────────
def find_signals(strat: str, ticker: str, df: pd.DataFrame,
                 params: dict, A: dict | None = None) -> list[dict]:
    """All non-overlapping entries for one ticker / one strategy."""
    p = {**DEFAULT_PARAMS, **(params or {})}
    if df is None or len(df) < MIN_BARS:
        return []
    if A is None:
        A = build_arrays(df, p)
    S = STRATEGIES[strat]
    raw = S["signals"](A, p)

    events, last_exit = [], -1
    for r in raw:
        i = r["entry_idx"]
        if i <= last_exit:          # no pyramiding / overlapping trades
            continue
        entry = float(A["c"][i])
        if not np.isfinite(entry) or entry <= 0:
            continue

        style = S["style"]
        if style == "chikou":
            stop = stop_chikou(A, i, p)
        elif style == "buildup":
            stop = stop_buildup(A, i, p)
        else:
            stop = float(A["kijun"][i])
        if not np.isfinite(stop) or stop >= entry:
            continue                      # no sane stop -> no trade

        if style == "pullback":
            tp1 = entry * (1 + p["tp_pct"])
        elif style == "buildup":
            tp1 = entry + p["partial_rr"] * (entry - stop)
        else:
            tp1 = np.nan

        e = {
            "ticker": ticker,
            "strategy": strat,
            "style": style,
            "entry_idx": i,
            "entry_date": A["dates"][i],
            "entry_price": entry,
            "init_stop": stop,
            "tp1": tp1,
            "trail_ma": p["trail_ma"],
            "arm_idx": r.get("arm_idx", -1),
            "bars_waited": r.get("bars_waited"),
            "A": A,
        }
        sim = simulate(e, 100)
        last_exit = sim["exit_idx"]
        e["_sim_exit_idx"] = last_exit
        events.append(e)
    return events


def latest_conditions(strat: str, df: pd.DataFrame, params: dict,
                      A: dict | None = None):
    """(condition list, close, adx) on the last closed bar — for the screener."""
    p = {**DEFAULT_PARAMS, **(params or {})}
    if df is None or len(df) < MIN_BARS:
        return None
    if A is None:
        A = build_arrays(df, p)
    i = A["n"] - 1
    if i < _start_bar(p, strat):
        return None
    S = STRATEGIES[strat]
    try:
        state = S["state"](A, p)
    except TypeError:
        state = S["state"](A)
    cl = S["conds"](A, i, p, state)
    if cl is None:
        return None
    adx_v = A["adx"][i]
    return cl, float(A["c"][i]), (float(adx_v) if np.isfinite(adx_v) else float("nan"))


# ─── PORTFOLIO BACKTEST ───────────────────────────────────────────────────────
def run_backtest(all_events: list[dict],
                 initial_capital: int = INITIAL_CAPITAL,
                 position_size: int = POSITION_SIZE,
                 max_positions: int = MAX_POSITIONS) -> list[dict]:
    """Sequential cash-constrained portfolio sim (long only)."""
    all_events = sorted(all_events, key=lambda x: x["entry_date"])
    cash, open_pos, closed = initial_capital, [], []

    for e in all_events:
        ed = e["entry_date"]
        still = []
        for pos in open_pos:
            if pos["exit_date"] <= ed:
                cash += pos["_exit_value"]
                closed.append(pos)
            else:
                still.append(pos)
        open_pos = still

        if len(open_pos) >= max_positions or cash < position_size:
            continue
        shares = int(position_size // e["entry_price"])
        if shares <= 0:
            continue
        cost = shares * e["entry_price"]
        cash -= cost

        sim = simulate(e, shares)
        legs = sim["legs"]
        proceeds = sum(px * sh for px, _, _, _, sh in legs)
        pnl = proceeds - cost
        avg_exit = proceeds / shares if shares else 0.0
        hold_hrs = (sim["exit_date"] - ed).total_seconds() / 3600

        open_pos.append({
            "ticker": e["ticker"],
            "strategy": e["strategy"],
            "entry_date": ed,
            "entry_price": round(e["entry_price"], 2),
            "shares": shares,
            "stop_(kijun)": round(e["init_stop"], 2),
            "target": (round(e["tp1"], 2) if np.isfinite(e["tp1"]) else None),
            "exit_date": sim["exit_date"],
            "exit_price": round(avg_exit, 2),
            "exit_reason": "+".join(r for _, _, _, r, _ in legs),
            "bars_held": sim["exit_idx"] - e["entry_idx"],
            "pnl": round(pnl, 2),
            "return_%": round(pnl / cost * 100, 2),
            "hold_hours": round(hold_hrs, 1),
            "_exit_value": cost + pnl,
        })

    closed.extend(open_pos)
    for pos in closed:
        pos.pop("_exit_value", None)
    return closed


def summarize(trades: list[dict], initial_capital: int = INITIAL_CAPITAL) -> dict:
    if not trades:
        return {}
    tdf = pd.DataFrame(trades)
    wins = tdf[tdf["pnl"] > 0]
    losses = tdf[tdf["pnl"] <= 0]
    loss_sum = abs(losses["pnl"].sum())
    eq = tdf.sort_values("exit_date").copy()
    eq["equity"] = initial_capital + eq["pnl"].cumsum()
    eq["peak"] = eq["equity"].cummax()
    eq["dd_pct"] = (eq["equity"] - eq["peak"]) / eq["peak"] * 100
    return {
        "trades": len(tdf),
        "total_pnl": float(tdf["pnl"].sum()),
        "win_rate": float((tdf["pnl"] > 0).mean() * 100),
        "profit_factor": float(wins["pnl"].sum() / loss_sum) if loss_sum else float("inf"),
        "expectancy": float(tdf["pnl"].mean()),
        "max_dd_pct": float(eq["dd_pct"].min()),
        "avg_bars_held": float(tdf["bars_held"].mean()),
        "equity": eq,
    }
