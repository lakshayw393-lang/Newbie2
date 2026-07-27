"""
Ichimoku Strategy Suite — LIVE DASHBOARD
========================================
Run locally:

    python -m streamlit run ichimoku_dashboard.py

Three long-only strategies, each with its own screener + backtest tab:

  1. Kumo Pullback        — cloud breakout arms the setup, wick-into-Tenkan
                            triggers the entry, Kijun close is the stop.
  2. TK Cross Below Cloud — fresh blue-over-red cross with price above both
                            lines but still below/inside the Kumo.
  3. TK Stack Below Cloud — both lines stacked and rising, price still entirely
                            below the Kumo.

Full written rules live in `strategy_docs.py` and render in the Notes tab.
"""

import time
import traceback
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

import ichimoku_engine as eng
from strategy_docs import (STRATEGY_RULES, SOURCE_NOTES,
                           SOURCE_FOR_STRATEGY, load_transcripts)

# yfinance's screener is optional — older versions don't ship it
try:
    from yfinance import screen, EquityQuery
    HAS_SCREENER = True
except Exception:                                    # pragma: no cover
    HAS_SCREENER = False

# ─── PAGE ─────────────────────────────────────────────────────────────────────
st.set_page_config(page_title="Ichimoku Strategy Suite", page_icon="☁️",
                   layout="wide")
st.markdown("""
<style>
  .block-container {padding-top: 1.2rem;}
  [data-testid="stMetric"] {
      background: rgba(28, 33, 48, 0.55);
      border: 1px solid rgba(120, 140, 190, 0.25);
      border-radius: 10px; padding: 10px 14px;
  }
</style>
""", unsafe_allow_html=True)

# ─── STREAMLIT VERSION COMPAT ────────────────────────────────────────────────
# `use_container_width` is deprecated in newer Streamlit; `width=` does not
# exist in older ones. These wrappers work on both.
def df_show(data, **kw):
    try:
        return st.dataframe(data, width="stretch", **kw)
    except TypeError:
        return st.dataframe(data, use_container_width=True, **kw)


def chart_show(fig, **kw):
    try:
        return st.plotly_chart(fig, width="stretch", **kw)
    except TypeError:
        return st.plotly_chart(fig, use_container_width=True, **kw)


def button_full(label, **kw):
    try:
        return st.sidebar.button(label, width="stretch", **kw)
    except TypeError:
        return st.sidebar.button(label, use_container_width=True, **kw)


TIMEFRAMES = {
    "15 min": ("15m", 59,   None),
    "1 Hour": ("1h",  729,  None),
    "4 Hour": ("1h",  729,  "4h"),
    "1 Day":  ("1d",  3650, None),
}

STRAT_TABS = {
    "Kumo Pullback":        ("🎯", "📊"),
    "TK Cross Below Cloud": ("🔀", "📈"),
    "TK Stack Below Cloud": ("🧱", "📉"),
    "Chikou Break":         ("👻", "📐"),
    "Buildup Breakout":     ("🧨", "📦"),
}

# ─── FALLBACK UNIVERSE (used when the Yahoo screener is unavailable) ─────────
FALLBACK_UNIVERSE = [
    ("NVDA","NASDAQ",3400),("MSFT","NASDAQ",3300),("AAPL","NASDAQ",3200),
    ("GOOGL","NASDAQ",2300),("AMZN","NASDAQ",2200),("META","NASDAQ",1500),
    ("AVGO","NASDAQ",1100),("TSLA","NASDAQ",1000),("BRK-B","NYSE",990),
    ("LLY","NYSE",800),("WMT","NYSE",780),("JPM","NYSE",700),("V","NYSE",620),
    ("XOM","NYSE",520),("ORCL","NYSE",510),("MA","NYSE",500),("UNH","NYSE",480),
    ("COST","NASDAQ",420),("PG","NYSE",400),("HD","NYSE",390),("NFLX","NASDAQ",380),
    ("JNJ","NYSE",370),("ABBV","NYSE",340),("BAC","NYSE",330),("CRM","NYSE",290),
    ("KO","NYSE",290),("TMUS","NASDAQ",280),("CVX","NYSE",270),("AMD","NASDAQ",260),
    ("MRK","NYSE",250),("CSCO","NASDAQ",250),("ADBE","NASDAQ",240),("PEP","NASDAQ",230),
    ("ACN","NYSE",230),("LIN","NASDAQ",220),("MCD","NYSE",220),("TMO","NYSE",210),
    ("WFC","NYSE",210),("GE","NYSE",200),("ABT","NYSE",200),("IBM","NYSE",200),
    ("QCOM","NASDAQ",190),("PM","NYSE",190),("AXP","NYSE",190),("CAT","NYSE",180),
    ("INTU","NASDAQ",180),("DIS","NYSE",180),("MS","NYSE",180),("NOW","NYSE",180),
    ("ISRG","NASDAQ",180),("VZ","NYSE",170),("GS","NYSE",170),("TXN","NASDAQ",170),
    ("BKNG","NASDAQ",160),("AMGN","NASDAQ",160),("RTX","NYSE",160),("T","NYSE",160),
    ("PLTR","NASDAQ",150),("SPGI","NYSE",150),("UBER","NYSE",150),("CMCSA","NASDAQ",150),
    ("NEE","NYSE",150),("PFE","NYSE",150),("UNP","NYSE",140),("LOW","NYSE",140),
    ("BLK","NYSE",140),("HON","NASDAQ",140),("PGR","NYSE",140),("AMAT","NASDAQ",140),
    ("ETN","NYSE",130),("TJX","NYSE",130),("BSX","NYSE",130),("SYK","NYSE",130),
    ("COP","NYSE",130),("BX","NYSE",130),("PANW","NASDAQ",130),("DHR","NYSE",130),
    ("ADP","NASDAQ",120),("FI","NYSE",120),("VRTX","NASDAQ",120),("MU","NASDAQ",120),
    ("BMY","NYSE",110),("GILD","NASDAQ",110),("SBUX","NASDAQ",110),("LRCX","NASDAQ",110),
    ("MDT","NYSE",110),("ADI","NASDAQ",110),("MMC","NYSE",110),("PLD","NYSE",100),
    ("INTC","NASDAQ",100),("KLAC","NASDAQ",100),("ANET","NYSE",100),("UPS","NYSE",100),
    ("SO","NYSE",100),("CB","NYSE",100),("ELV","NYSE",95),("DE","NYSE",95),
    ("AMT","NYSE",95),("REGN","NASDAQ",95),("ICE","NYSE",90),("SHW","NYSE",90),
    ("MO","NYSE",90),("APH","NYSE",90),("CI","NYSE",90),("DUK","NYSE",90),
    ("WM","NYSE",85),("SCHW","NYSE",85),("ZTS","NYSE",85),("CME","NASDAQ",85),
    ("AON","NYSE",80),("GEV","NYSE",80),("CL","NYSE",80),("SNPS","NASDAQ",80),
    ("CDNS","NASDAQ",80),("EQIX","NASDAQ",80),("MCK","NYSE",80),("PH","NYSE",80),
    ("CVS","NYSE",80),("ITW","NYSE",75),("TGT","NYSE",75),("MSI","NYSE",75),
    ("CRWD","NASDAQ",75),("CEG","NASDAQ",75),("PNC","NYSE",75),("USB","NYSE",70),
    ("EOG","NYSE",70),("APD","NYSE",70),("FDX","NYSE",70),("CSX","NASDAQ",70),
    ("BDX","NYSE",70),("WELL","NYSE",70),("MMM","NYSE",70),("ORLY","NASDAQ",70),
    ("AJG","NYSE",65),("TDG","NYSE",65),("MAR","NASDAQ",65),("GD","NYSE",65),
    ("EMR","NYSE",65),("NOC","NYSE",65),("ABNB","NASDAQ",65),("COF","NYSE",60),
    ("NSC","NYSE",60),("ECL","NYSE",60),("ROP","NASDAQ",60),("SLB","NYSE",60),
    ("HLT","NYSE",60),("ADSK","NASDAQ",60),("MELI","NASDAQ",60),("PYPL","NASDAQ",60),
    ("AZO","NYSE",60),("WMB","NYSE",60),("TFC","NYSE",55),("PSA","NYSE",55),
    ("CARR","NYSE",55),("SPG","NYSE",55),("OKE","NYSE",55),("SRE","NYSE",55),
    ("DLR","NYSE",55),("AEP","NASDAQ",55),("GM","NYSE",55),("KMI","NYSE",55),
    ("JCI","NYSE",55),("TRV","NYSE",55),("FTNT","NASDAQ",55),("BK","NYSE",55),
    ("URI","NYSE",50),("AFL","NYSE",50),("CPRT","NASDAQ",50),("ALL","NYSE",50),
    ("MET","NYSE",50),("PCAR","NASDAQ",50),("NXPI","NASDAQ",50),("O","NYSE",50),
    ("AMP","NYSE",50),("DASH","NASDAQ",50),("MRVL","NASDAQ",50),
    ("RY.TO","TSX",180),("SHOP.TO","TSX",130),("TD.TO","TSX",110),
    ("ENB.TO","TSX",90),("BN.TO","TSX",80),("BMO.TO","TSX",75),
    ("CP.TO","TSX",75),("CNR.TO","TSX",75),("BNS.TO","TSX",65),
    ("CNQ.TO","TSX",60),("TRI.TO","TSX",60),("CM.TO","TSX",50),
    ("SU.TO","TSX",50),("ATD.TO","TSX",50),("CSU.TO","TSX",50),
    ("TRP.TO","TSX",45),("MFC.TO","TSX",45),("WCN.TO","TSX",45),
    ("NTR.TO","TSX",35),("FNV.TO","TSX",30),("SLF.TO","TSX",30),
    ("T.TO","TSX",30),("AEM.TO","TSX",30),("WPM.TO","TSX",25),
]


# ─── DATA (cached) ────────────────────────────────────────────────────────────
@st.cache_data(ttl=6 * 3600, show_spinner=False)
def fetch_universe(exchanges, min_cap_b, max_tickers):
    rows, source = [], "Yahoo screener"
    if HAS_SCREENER:
        codes = {"NYSE": ["NYQ"], "NASDAQ": ["NMS", "NGM", "NCM"], "TSX": ["TOR"]}
        for ex in exchanges:
            try:
                query = EquityQuery('and', [
                    EquityQuery('is-in', ['exchange'] + codes[ex]),
                    EquityQuery('gt', ['intradaymarketcap', min_cap_b * 1e9]),
                ])
            except Exception:
                break
            offset = 0
            while True:
                try:
                    res = screen(query, offset=offset, size=250,
                                 sortField="intradaymarketcap", sortAsc=False)
                    quotes = res.get("quotes", [])
                    if not quotes:
                        break
                    for q in quotes:
                        if "symbol" in q:
                            rows.append({"ticker": q["symbol"], "exchange": ex,
                                         "mktcap_b": (q.get("marketCap") or 0) / 1e9})
                    if len(quotes) < 250:
                        break
                    offset += 250
                    time.sleep(0.4)
                except Exception:
                    break
    if not rows:
        source = "built-in fallback list (Yahoo screener unavailable)"
        rows = [{"ticker": t, "exchange": ex, "mktcap_b": cap}
                for t, ex, cap in FALLBACK_UNIVERSE
                if ex in exchanges and cap >= min_cap_b]
    if not rows:
        return pd.DataFrame(columns=["ticker", "exchange", "mktcap_b"]), source
    uni = (pd.DataFrame(rows).drop_duplicates("ticker")
             .sort_values("mktcap_b", ascending=False)
             .head(max_tickers).reset_index(drop=True))
    return uni, source


def _normalize(df, resample_rule):
    df = df.copy()
    if getattr(df.index, "tz", None) is not None:
        df.index = df.index.tz_convert("UTC")
    else:
        df.index = df.index.tz_localize("UTC")
    df = df.sort_index()
    keep = [c for c in ["Open", "High", "Low", "Close"] if c in df.columns]
    df = df[keep]
    if resample_rule:
        df = df.resample(resample_rule).agg({
            "Open": "first", "High": "max", "Low": "min", "Close": "last",
        })
    return df.dropna(how="any")


@st.cache_data(ttl=300, show_spinner=False)
def fetch_prices(tickers, interval, days, resample_rule):
    price_map = {}
    batch_size = 25 if interval != "1d" else 50
    tickers = list(tickers)
    batches = [tickers[i:i + batch_size] for i in range(0, len(tickers), batch_size)]
    prog = st.progress(0.0, text="Downloading price data ...")
    for bi, batch in enumerate(batches):
        try:
            raw = yf.download(batch, period=f"{days}d", interval=interval,
                              auto_adjust=True, progress=False, threads=True)
            if raw is not None and not raw.empty:
                if isinstance(raw.columns, pd.MultiIndex):
                    lvl = 1 if raw.columns.names[0] in ("Price", None) else 0
                    for tk in raw.columns.get_level_values(lvl).unique():
                        try:
                            sub = raw.xs(tk, axis=1, level=lvl).dropna(how="all")
                            if len(sub):
                                price_map[tk] = _normalize(sub, resample_rule)
                        except Exception:
                            pass
                elif len(batch) == 1:
                    price_map[batch[0]] = _normalize(raw, resample_rule)
        except Exception:
            pass
        prog.progress((bi + 1) / len(batches),
                      text=f"Downloading price data ... batch {bi + 1}/{len(batches)}")
        time.sleep(0.2)
    prog.empty()
    return {t: d for t, d in price_map.items()
            if d is not None and len(d) >= eng.MIN_BARS}


# ─── SIDEBAR ──────────────────────────────────────────────────────────────────
st.sidebar.title("☁️ Ichimoku Suite")
st.sidebar.caption("Kumo Pullback · TK Cross · TK Stack — long only")

tf_label = st.sidebar.selectbox("Timeframe", list(TIMEFRAMES.keys()), index=3)
interval, max_days, resample_rule = TIMEFRAMES[tf_label]

today = datetime.now(timezone.utc).date()
earliest = today - timedelta(days=max_days)
picked = st.sidebar.date_input(
    "Date range", value=(earliest, today),
    min_value=earliest, max_value=today,
    help=f"Yahoo caps {tf_label} history at {max_days} days back.")
if isinstance(picked, (tuple, list)) and len(picked) == 2:
    date_from, date_to = picked
else:
    date_from, date_to = earliest, today

min_cap = st.sidebar.slider("Min market cap ($B)", 1, 200, 5)
exchanges = st.sidebar.multiselect("Exchanges", ["NYSE", "NASDAQ", "TSX"],
                                   default=["NYSE", "NASDAQ", "TSX"])
max_tickers = st.sidebar.slider("Universe size (top-N by cap)", 25, 1000, 100,
                                step=25, help="Smaller = faster.")

st.sidebar.divider()
st.sidebar.markdown("**Strategy parameters**")
tp_pct = st.sidebar.slider("Target 1 (% above entry) — Kumo Pullback",
                           1.0, 20.0, 5.0, 0.5) / 100
max_wait = st.sidebar.slider("Max bars to wait for the pullback", 5, 100, 30,
                             help="Kumo Pullback: how long a breakout stays armed.")
cross_lb = st.sidebar.slider("TK cross recency (bars)", 1, 30, 3,
                             help="TK Cross strategy: how fresh the blue-over-red "
                                  "cross must be.")
slope_lb = st.sidebar.slider("Slope lookback (bars)", 1, 10, 3,
                             help="A line is 'sloping up' if it is above its own "
                                  "value this many bars ago.")
adx_min = st.sidebar.slider("Optional ADX filter (0 = off)", 0, 40, 0,
                            help="Not part of the written rules — leave at 0 to "
                                 "trade them exactly as specified.")

with st.sidebar.expander("👻 Chikou Break settings"):
    chikou_cross_lb = st.slider("Cross recency (bars)", 3, 40, 12,
                                help="How recently the below-kumo gold cross "
                                     "must have happened.")
    chikou_clear = st.slider("Old candles the Chikou must clear", 1, 10, 3)
    swing_lb = st.slider("Swing lookback for the stop (bars)", 3, 30, 10)

with st.sidebar.expander("🧨 Buildup Breakout settings"):
    range_bars = st.slider("Prior range length (bars)", 30, 200, 80, step=5)
    range_max_pct = st.slider("Max range height (%)", 10, 80, 35) / 100
    buildup_bars = st.slider("Buildup length (bars)", 4, 30, 10)
    buildup_tight = st.slider("Max buildup height (%)", 2, 20, 6) / 100
    atr_mult = st.slider("Stop = ATR × ... below buildup low", 0.5, 3.0, 1.0, 0.25)
    partial_rr = st.slider("Scale out at ... R", 1.0, 5.0, 2.0, 0.5)
    trail_ma = st.selectbox("Trail the runner with", [20, 50], index=0)

st.sidebar.divider()
st.sidebar.markdown("**Portfolio**")
position_size = st.sidebar.number_input("Position size ($)", 500, 100_000, 5_000,
                                        step=500)
max_positions = st.sidebar.slider("Max concurrent positions", 1, 50, 20)

st.sidebar.divider()
auto_refresh = st.sidebar.toggle("🔴 Live auto-refresh", value=False)
refresh_min = st.sidebar.slider("Refresh every (min)", 1, 30, 5,
                                disabled=not auto_refresh)
if button_full("↻ Force refresh (clear cache)"):
    st.cache_data.clear()
    st.rerun()

if auto_refresh:
    try:
        from streamlit_autorefresh import st_autorefresh
        st_autorefresh(interval=refresh_min * 60 * 1000, key="live_refresh")
    except ImportError:
        st.sidebar.info("For auto-refresh: pip install streamlit-autorefresh")

PARAMS = {
    **eng.DEFAULT_PARAMS,
    "tp_pct": tp_pct,
    "max_wait": max_wait,
    "cross_lb": cross_lb,
    "slope_lb": slope_lb,
    "adx_min": float(adx_min),
    "chikou_cross_lb": chikou_cross_lb,
    "chikou_clear": chikou_clear,
    "swing_lb": swing_lb,
    "range_bars": range_bars,
    "range_max_pct": range_max_pct,
    "buildup_bars": buildup_bars,
    "buildup_tight": buildup_tight,
    "atr_mult": atr_mult,
    "partial_rr": partial_rr,
    "trail_ma": trail_ma,
}

# ─── MAIN HEADER ──────────────────────────────────────────────────────────────
st.title("Ichimoku Strategy Suite — Live Dashboard")
st.caption(f"**{tf_label}** · long only · {date_from} → {date_to} · "
           f"cap ≥ ${min_cap}B · target {tp_pct*100:.1f}% · "
           f"updated {datetime.now().strftime('%H:%M:%S')}")

if not exchanges:
    st.info("Select at least one exchange in the sidebar.")
    st.stop()

try:
    with st.spinner("Building universe ..."):
        universe, uni_source = fetch_universe(tuple(sorted(exchanges)),
                                              min_cap, max_tickers)
    if universe.empty:
        st.error("No tickers matched. Lower the market-cap filter or add exchanges.")
        st.stop()
    st.caption(f"Universe: **{len(universe)}** tickers · source: {uni_source}")

    days_needed = min((today - date_from).days + 1, max_days)
    price_map = fetch_prices(tuple(universe["ticker"]), interval,
                             days_needed, resample_rule)
    if not price_map:
        st.error("No price data downloaded — Yahoo may be throttling. "
                 "Press '↻ Force refresh' in a minute, or reduce Universe size.")
        st.stop()
    st.caption(f"Price data loaded for **{len(price_map)}** tickers.")
except Exception:
    st.error("Something failed while fetching data:")
    st.code(traceback.format_exc())
    st.stop()

cap_lookup = universe.set_index("ticker")["mktcap_b"].to_dict()

# ─── ONE SCAN PER STRATEGY, SHARED BY ALL TABS IN THIS RUN ───────────────────
_ARRAYS: dict = {}
_SCANS: dict = {}


def arrays_for(ticker):
    if ticker not in _ARRAYS:
        _ARRAYS[ticker] = eng.build_arrays(price_map[ticker], PARAMS)
    return _ARRAYS[ticker]


def scan(strat):
    """Return {'events': [...], 'screen': [(ticker, conds, close, adx)]} once."""
    if strat in _SCANS:
        return _SCANS[strat]
    events, screen_rows = [], []
    prog = st.progress(0.0, text=f"Scanning {strat} ...")
    items = list(price_map.items())
    for n, (tk, df) in enumerate(items):
        try:
            A = arrays_for(tk)
            events.extend(eng.find_signals(strat, tk, df, PARAMS, A))
            res = eng.latest_conditions(strat, df, PARAMS, A)
            if res is not None:
                screen_rows.append((tk, *res))
        except Exception:
            pass
        if n % 10 == 0:
            prog.progress((n + 1) / len(items), text=f"Scanning {strat} ... {n+1}/{len(items)}")
    prog.empty()
    _SCANS[strat] = {"events": events, "screen": screen_rows}
    return _SCANS[strat]


# ─── TAB RENDERERS ────────────────────────────────────────────────────────────
def render_screener(strat):
    st.subheader(f"{strat} — latest {tf_label} bar")
    st.caption(eng.STRATEGIES[strat]["blurb"])

    src = SOURCE_FOR_STRATEGY.get(strat)
    with st.expander("📖 The rules — and the method they came from"):
        st.markdown(STRATEGY_RULES.get(strat, ""))
        if src and src in SOURCE_NOTES:
            st.divider()
            st.markdown(SOURCE_NOTES[src])

    data = scan(strat)["screen"]
    rows, near_rows = [], []
    for tk, cl, close_px, adx_val in data:
        passed = sum(1 for _, v in cl if v)
        total = len(cl)
        row = {
            "Ticker": tk,
            "Cap $B": round(cap_lookup.get(tk, 0), 1),
            "Close": round(close_px, 2),
            "ADX": (round(adx_val, 1) if np.isfinite(adx_val) else None),
            **{lbl: ("✅" if v else "—") for lbl, v in cl},
            "Passed": f"{passed}/{total}",
        }
        near_min = total - 2 if total >= 5 else total - 1
        if passed == total:
            rows.append(row)
        elif passed >= near_min:
            near_rows.append(row)

    c1, c2, c3 = st.columns(3)
    c1.metric("🔥 Full signals now", len(rows))
    c2.metric("👀 Near-setups (1–2 missing)", len(near_rows))
    c3.metric("Tickers evaluated", len(data))

    if rows:
        st.success("Every entry condition met on the last closed bar:")
        df_show(pd.DataFrame(rows), hide_index=True)
    else:
        st.info("No ticker meets all conditions on the latest bar right now. "
                "Check the near-setups below — for Kumo Pullback these are the "
                "names that are armed and waiting for the wick into the Tenkan.")

    with st.expander(f"Near-setups — watchlist ({len(near_rows)})"):
        if near_rows:
            df_show(pd.DataFrame(near_rows).sort_values("Passed", ascending=False),
                    hide_index=True)
        else:
            st.write("Nothing close right now.")


def render_backtest(strat):
    st.subheader(f"{strat} — portfolio backtest")
    st.caption(eng.STRATEGIES[strat]["blurb"])

    events = scan(strat)["events"]
    lo = pd.Timestamp(date_from, tz="UTC")
    hi = pd.Timestamp(date_to, tz="UTC") + pd.Timedelta(days=1)
    events = [e for e in events if lo <= e["entry_date"] < hi]

    with st.spinner("Simulating portfolio ..."):
        trades = eng.run_backtest(events, eng.INITIAL_CAPITAL,
                                  int(position_size), int(max_positions))

    if not trades:
        st.warning("No trades in this window with the current settings. Widen the "
                   "date range, loosen the parameters, or grow the universe.")
        return

    tdf = pd.DataFrame(trades).sort_values("entry_date").reset_index(drop=True)
    stats = eng.summarize(trades)
    eq = stats["equity"]

    m = st.columns(6)
    m[0].metric("Total P&L", f"${stats['total_pnl']:,.0f}",
                f"{stats['total_pnl']/eng.INITIAL_CAPITAL*100:+.2f}%")
    m[1].metric("Trades", stats["trades"])
    m[2].metric("Win rate", f"{stats['win_rate']:.1f}%")
    m[3].metric("Profit factor", f"{stats['profit_factor']:.2f}")
    m[4].metric("Expectancy", f"${stats['expectancy']:,.0f}")
    m[5].metric("Max drawdown", f"{stats['max_dd_pct']:.2f}%")

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=eq["exit_date"], y=eq["equity"], mode="lines",
                             name="Equity", line=dict(width=2, color="#2dd4a7")))
    fig.add_hline(y=eng.INITIAL_CAPITAL, line_dash="dot", line_color="gray")
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=30, b=10),
                      title="Equity curve (realized, by exit time)",
                      template="plotly_dark")
    chart_show(fig, key=f"eq_{strat}")

    cA, cB = st.columns([1, 2])
    with cA:
        st.markdown("**Exit breakdown**")
        br = (tdf.groupby("exit_reason")["pnl"].agg(["count", "sum", "mean"])
                 .reset_index())
        br.columns = ["Exit path", "Trades", "P&L $", "Avg $"]
        br["P&L $"] = br["P&L $"].round(0)
        br["Avg $"] = br["Avg $"].round(0)
        df_show(br, hide_index=True)
        st.caption(f"Average hold: {stats['avg_bars_held']:.1f} bars")
    with cB:
        st.markdown("**P&L by month**")
        monthly = (tdf.assign(month=pd.to_datetime(tdf["entry_date"], utc=True)
                              .dt.tz_convert(None).dt.to_period("M").astype(str))
                      .groupby("month")["pnl"].sum().reset_index())
        fig2 = go.Figure(go.Bar(x=monthly["month"], y=monthly["pnl"],
                                marker_color=np.where(monthly["pnl"] >= 0,
                                                      "#2dd4a7", "#f26d6d")))
        fig2.update_layout(height=260, margin=dict(l=10, r=10, t=10, b=10),
                           template="plotly_dark")
        chart_show(fig2, key=f"mo_{strat}")

    st.markdown("**All trades**")
    show = tdf.copy()
    show["entry_date"] = pd.to_datetime(show["entry_date"], utc=True).dt.strftime("%Y-%m-%d %H:%M")
    show["exit_date"] = pd.to_datetime(show["exit_date"], utc=True).dt.strftime("%Y-%m-%d %H:%M")
    df_show(show, hide_index=True, height=420)
    st.download_button("⬇ Download trades CSV", show.to_csv(index=False).encode(),
                       file_name=f"{strat.replace(' ', '_').lower()}_"
                                 f"{tf_label.replace(' ', '')}_trades.csv",
                       mime="text/csv", key=f"dl_{strat}")


def render_chart():
    st.subheader("Chart inspector — see the setups on the chart")
    c1, c2, c3 = st.columns([2, 2, 1])
    strat = c1.selectbox("Strategy", list(eng.STRATEGIES.keys()), key="chart_strat")
    tickers = sorted(price_map.keys())
    tk = c2.selectbox("Ticker", tickers, key="chart_tk")
    bars = c3.slider("Bars shown", 120, 1000, 320, step=20)

    try:
        A = arrays_for(tk)
        events = [e for e in eng.find_signals(strat, tk, price_map[tk], PARAMS, A)]
    except Exception:
        st.error("Could not build this chart:")
        st.code(traceback.format_exc())
        return

    df = price_map[tk].tail(bars)
    idx = df.index
    sub = pd.DataFrame({
        "tenkan": A["tenkan"], "kijun": A["kijun"],
        "sen_a": A["senkou_a"], "sen_b": A["senkou_b"],
    }, index=A["dates"]).loc[idx]

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=idx, y=sub["sen_a"], line=dict(width=0),
                             name="Senkou A", showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=idx, y=sub["sen_b"], line=dict(width=0),
                             fill="tonexty", fillcolor="rgba(120,140,190,0.22)",
                             name="Kumo", hoverinfo="skip"))
    fig.add_trace(go.Candlestick(x=idx, open=df["Open"], high=df["High"],
                                 low=df["Low"], close=df["Close"], name=tk,
                                 increasing_line_color="#2dd4a7",
                                 decreasing_line_color="#f26d6d"))
    fig.add_trace(go.Scatter(x=idx, y=sub["tenkan"], name="Tenkan (blue)",
                             line=dict(color="#4da3ff", width=1.4)))
    fig.add_trace(go.Scatter(x=idx, y=sub["kijun"], name="Kijun (red)",
                             line=dict(color="#ff6b6b", width=1.4)))

    lo_date = idx[0]
    shown = 0
    for e in events:
        if e["entry_date"] < lo_date:
            continue
        shown += 1
        sim = eng.simulate(e, 100)
        fig.add_trace(go.Scatter(
            x=[e["entry_date"]], y=[e["entry_price"]], mode="markers",
            marker=dict(symbol="triangle-up", size=13, color="#2dd4a7",
                        line=dict(width=1, color="white")),
            name="Entry", showlegend=False,
            hovertext=f"ENTRY {e['entry_price']:.2f}", hoverinfo="text"))
        px_, dt_, _, reason, _ = sim["legs"][-1]
        fig.add_trace(go.Scatter(
            x=[dt_], y=[px_], mode="markers",
            marker=dict(symbol="x", size=11, color="#ffd166"),
            name="Exit", showlegend=False,
            hovertext=f"EXIT {px_:.2f} ({reason})", hoverinfo="text"))
        if strat == "Kumo Pullback" and e.get("arm_idx", -1) >= 0:
            ai = e["arm_idx"]
            fig.add_trace(go.Scatter(
                x=[A["dates"][ai]], y=[A["c"][ai]], mode="markers",
                marker=dict(symbol="star", size=11, color="#c792ea"),
                name="Breakout", showlegend=False,
                hovertext="KUMO BREAKOUT (armed)", hoverinfo="text"))

    fig.update_layout(height=620, template="plotly_dark",
                      xaxis_rangeslider_visible=False,
                      margin=dict(l=10, r=10, t=40, b=10),
                      title=f"{tk} · {tf_label} · {strat} — {shown} signal(s) in view")
    chart_show(fig, key="chart_main")
    st.caption("⭐ = cloud breakout that armed the setup (Kumo Pullback only) · "
               "▲ = entry · ✕ = final exit")

    if events:
        rows = []
        for e in events:
            sim = eng.simulate(e, 100)
            rows.append({
                "entry_date": pd.Timestamp(e["entry_date"]).strftime("%Y-%m-%d %H:%M"),
                "entry": round(e["entry_price"], 2),
                "stop (kijun)": round(e["init_stop"], 2),
                "target": (round(e["tp1"], 2) if np.isfinite(e["tp1"]) else None),
                "exit_date": pd.Timestamp(sim["exit_date"]).strftime("%Y-%m-%d %H:%M"),
                "exit": round(sim["legs"][-1][0], 2),
                "path": "+".join(l[3] for l in sim["legs"]),
                "return_%": round((sim["legs"][-1][0] / e["entry_price"] - 1) * 100, 2),
            })
        df_show(pd.DataFrame(rows), hide_index=True)


def render_notes():
    st.subheader("Strategy notes & source material")
    st.caption("The coded rules, plus my summaries of the source videos. Drop any "
               "`.txt` / `.md` file into the `transcripts/` folder and it appears "
               "at the bottom of this tab automatically.")

    st.markdown("## 1 · Coded strategy rules")
    for name, md in STRATEGY_RULES.items():
        with st.expander(name, expanded=(name == "Kumo Pullback")):
            st.markdown(md)

    st.markdown("## 2 · Source material — summaries")
    for name, md in SOURCE_NOTES.items():
        with st.expander(name):
            st.markdown(md)

    st.markdown("## 3 · Your transcripts")
    docs = load_transcripts()
    if not docs:
        st.info("No files found in `transcripts/`. Save the raw transcripts there "
                "as `.txt` or `.md` and they will render here.")
        return
    for fname, text in docs:
        with st.expander(f"📄 {fname}  ·  {len(text.split()):,} words"):
            st.text_area(fname, text, height=420, key=f"tr_{fname}",
                         label_visibility="collapsed")
            st.download_button("⬇ Download", text.encode(), file_name=fname,
                               mime="text/plain", key=f"trdl_{fname}")


# ─── TABS ─────────────────────────────────────────────────────────────────────
labels = []
for name, (s_icon, b_icon) in STRAT_TABS.items():
    short = name.replace(" Below Cloud", "").replace(" Breakout", "")
    labels += [f"{s_icon} {short}", f"{b_icon} {short} BT"]
labels += ["🕯️ Chart", "📖 Notes"]

tabs = st.tabs(labels)
for i, strat in enumerate(STRAT_TABS):
    with tabs[i * 2]:
        render_screener(strat)
    with tabs[i * 2 + 1]:
        render_backtest(strat)
with tabs[-2]:
    render_chart()
with tabs[-1]:
    render_notes()
