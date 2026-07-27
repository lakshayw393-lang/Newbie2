"""Smoke tests for ichimoku_engine on synthetic data (no network required)."""
import numpy as np
import pandas as pd

import ichimoku_engine as eng


def synth(n=900, seed=0):
    rng = np.random.default_rng(seed)
    # regime-switching random walk so all three setups can appear
    drift = np.concatenate([
        np.full(200, -0.0018), np.full(250, 0.0022),
        np.full(200, -0.0012), np.full(n - 650, 0.0016),
    ])
    ret = drift + rng.normal(0, 0.014, n)
    close = 100 * np.exp(np.cumsum(ret))
    high = close * (1 + np.abs(rng.normal(0, 0.008, n)))
    low = close * (1 - np.abs(rng.normal(0, 0.008, n)))
    open_ = np.concatenate([[close[0]], close[:-1]])
    idx = pd.date_range("2021-01-04", periods=n, freq="B", tz="UTC")
    return pd.DataFrame({"Open": open_, "High": np.maximum(high, np.maximum(open_, close)),
                         "Low": np.minimum(low, np.minimum(open_, close)),
                         "Close": close}, index=idx)


def check_pullback_rules(A, e, p):
    i, a = e["entry_idx"], e["arm_idx"]
    assert i > a >= 0, "entry must come after the arming breakout"
    assert A["c"][a] > A["senkou_max"][a] and A["c"][a - 1] <= A["senkou_max"][a - 1]
    assert A["tenkan"][a] > A["kijun"][a], "regime at breakout"
    assert A["tenkan"][i] > A["kijun"][i], "regime at entry"
    assert A["l"][i] <= A["tenkan"][i], "wick into tenkan"
    assert A["c"][i] > A["tenkan"][i], "close back above tenkan"
    assert A["c"][i] > A["senkou_max"][i], "close above cloud top"
    assert i - a <= p["max_wait"]


def main():
    params = dict(eng.DEFAULT_PARAMS)
    all_trades = []
    for seed in range(6):
        df = synth(seed=seed)
        A = eng.build_arrays(df, params)

        # --- strategy 1 ---
        ev = eng.find_signals("Kumo Pullback", f"T{seed}", df, params, A)
        for e in ev:
            check_pullback_rules(A, e, params)
        # no overlapping trades
        idxs = [(e["entry_idx"], e["_sim_exit_idx"]) for e in ev]
        for (a1, x1), (a2, _) in zip(idxs, idxs[1:]):
            assert a2 > x1, "overlapping trades"
        # exits obey the rules
        for e in ev:
            sim = eng.simulate(e, 100)
            price, _, j, reason, sh = sim["legs"][-1]
            if reason == "kijun_stop":
                assert A["c"][j] < A["kijun"][j]
            if reason == "tk_bear_cross":
                assert A["tenkan"][j] < A["kijun"][j]
            if sim["legs"][0][3] == "tp1":
                assert A["h"][sim["legs"][0][2]] >= e["tp1"] - 1e-9
            assert sum(l[4] for l in sim["legs"]) == 100
        all_trades += eng.run_backtest(ev)

        # --- strategy 2 ---
        ev2 = eng.find_signals("TK Cross Below Cloud", f"T{seed}", df, params, A)
        cross = eng.gold_cross_flags(A)
        for e in ev2:
            i = e["entry_idx"]
            assert A["c"][i] > A["tenkan"][i] and A["c"][i] > A["kijun"][i]
            assert A["c"][i] < A["senkou_max"][i], "must be below/inside cloud"
            assert A["tenkan"][i] > A["tenkan"][i - params["slope_lb"]]
            j0 = max(1, i - params["cross_lb"] + 1)
            assert cross[j0:i + 1].any(), "needs a recent gold cross"
            sim = eng.simulate(e, 100)
            j = sim["legs"][-1][2]
            if sim["legs"][-1][3] == "kijun_close_exit":
                assert A["c"][j] < A["kijun"][j]

        # --- strategy 3 ---
        ev3 = eng.find_signals("TK Stack Below Cloud", f"T{seed}", df, params, A)
        for e in ev3:
            i = e["entry_idx"]
            assert A["c"][i] > A["tenkan"][i] > A["kijun"][i]
            assert A["c"][i] < A["senkou_min"][i], "must be strictly below cloud"
            assert A["tenkan"][i] > A["tenkan"][i - params["slope_lb"]]
            assert A["kijun"][i] > A["kijun"][i - params["slope_lb"]]

        # --- strategy 4: Chikou Break ---
        ev4 = eng.find_signals("Chikou Break", f"T{seed}", df, params, A)
        st = eng.below_kumo_cross_state(A, params)
        for e in ev4:
            i = e["entry_idx"]
            ci = int(st["last"][i])
            assert ci >= 0 and (i - ci) <= params["chikou_cross_lb"]
            assert A["tenkan"][ci] < A["senkou_min"][ci], "cross must be below kumo"
            assert A["c"][ci] < A["senkou_min"][ci], "downtrend before the cross"
            assert A["tenkan"][i] > A["kijun"][i]
            ref = eng._chikou_ref(A, i, params)
            assert A["c"][i] > ref, "chikou must clear the old candles"
            assert A["c"][i - 1] <= eng._chikou_ref(A, i - 1, params), "must be fresh"
            assert e["init_stop"] < e["entry_price"]
            sim = eng.simulate(e, 100)
            px, _, j, reason, _ = sim["legs"][-1]
            if reason == "swing_stop":
                assert A["l"][j] <= e["init_stop"]
            if reason == "kijun_close_exit":
                assert A["c"][j] < A["kijun"][j]

        # --- strategy 5: Buildup Breakout ---
        ev5 = eng.find_signals("Buildup Breakout", f"T{seed}", df, params, A)
        for e in ev5:
            i = e["entry_idx"]
            bu_lo, bu_hi, rng_hi, rng_lo, tr_bu, tr_rng = eng._buildup_levels(A, i, params)
            assert A["c"][i] > bu_hi and A["c"][i - 1] <= bu_hi, "must break buildup high"
            assert (bu_hi - bu_lo) / bu_lo <= params["buildup_tight"], "buildup must be tight"
            assert bu_hi >= rng_hi * 0.98, "buildup sits at resistance"
            assert (rng_hi - rng_lo) / rng_hi <= params["range_max_pct"]
            assert A["sma20"][i] >= bu_lo, "20MA must have caught up"
            assert tr_bu < tr_rng, "volatility must have contracted"
            assert abs(e["init_stop"] - (bu_lo - params["atr_mult"] * A["atr"][i])) < 1e-9
            r = e["entry_price"] - e["init_stop"]
            assert abs(e["tp1"] - (e["entry_price"] + params["partial_rr"] * r)) < 1e-9
            sim = eng.simulate(e, 100)
            assert sum(l[4] for l in sim["legs"]) == 100
            px, _, j, reason, _ = sim["legs"][-1]
            if reason == "atr_stop":
                assert A["l"][j] <= e["init_stop"]
            if reason == "ma_trail":
                assert A["c"][j] < A["sma20"][j]

        all_trades += eng.run_backtest(ev4) + eng.run_backtest(ev5)

        print(f"seed {seed}: pullback={len(ev):3d}  tkcross={len(ev2):3d}  "
              f"tkstack={len(ev3):3d}  chikou={len(ev4):3d}  buildup={len(ev5):3d}")

        # screener path
        for s in eng.STRATEGIES:
            res = eng.latest_conditions(s, df, params, A)
            assert res is not None and len(res[0]) >= 5

    stats = eng.summarize(all_trades)
    print("\nportfolio:", {k: (round(v, 2) if isinstance(v, float) else v)
                           for k, v in stats.items() if k != "equity"})

    # ADX gate reduces or keeps signal count
    df = synth(seed=1)
    p2 = {**params, "adx_min": 25}
    A2 = eng.build_arrays(df, p2)
    a = len(eng.find_signals("Kumo Pullback", "X", df, params))
    b = len(eng.find_signals("Kumo Pullback", "X", df, p2, A2))
    print(f"adx gate: {a} -> {b}")
    assert b <= a

    # empty / short frames must not blow up
    assert eng.find_signals("Kumo Pullback", "X", df.head(20), params) == []
    assert eng.latest_conditions("TK Stack Below Cloud", df.head(20), params) is None
    print("\nALL ENGINE TESTS PASSED")


if __name__ == "__main__":
    main()
