# ☁️ Ichimoku Strategy Suite

A Streamlit dashboard that screens and backtests **five long-only strategies**
across a market-cap-filtered universe of NYSE / NASDAQ / TSX names — three
Ichimoku setups plus the two methods mechanised from the source videos.

Colour convention throughout: **Tenkan-sen (9) = blue line**, **Kijun-sen (26) = red line**,
`senkou_max` / `senkou_min` = the top and bottom of the Kumo.

---

## The five strategies

### 1 · Kumo Pullback (state machine)

| # | Step | Rule |
|---|------|------|
| 1 | Breakout — **arms** the setup | `close > senkou_max` while the previous bar was at/below it |
| 2 | Regime | `tenkan > kijun` at the breakout bar **and** still at entry |
| 3 | Pullback trigger | on a **later** bar: `low <= tenkan` **and** `close > tenkan` **and** `close > senkou_max` → enter at that close |
| 4 | Stop | exit on any bar where `close < kijun` |
| 5 | Target 1 | +5% from entry (configurable) → scale out half |
| 6 | Runner | exit on `tenkan < kijun`, Kijun-close stop still live underneath |

The setup disarms if the regime breaks or if `max_wait` bars pass without a
trigger; a fresh breakout re-arms it.

### 2 · TK Cross Below Cloud

`close > tenkan` and `close > kijun`, a blue-over-red cross within the last
`cross_lb` bars, blue sloping up, price **below or inside** the cloud
(`close < senkou_max`). Trail until a bar **closes below the red line**.

### 3 · TK Stack Below Cloud

`close > tenkan` and `close > kijun`, `tenkan > kijun`, **both** lines sloping
up, price **entirely below** the cloud (`close < senkou_min`). Same Kijun-close
trail exit.

### 4 · Chikou Break *(from the Ichimoku video)*

A Tenkan/Kijun gold cross **below** the kumo is a heads-up, not an entry. You
wait, and enter only on the candle where the **Chikou span clears the old price
action** (`close > max(high[i-26-clear+1 .. i-26])`, and it wasn't already
clear). Stop below the Kijun or the swing low, whichever is lower; then ride it
until a bar closes below the Kijun.

### 5 · Buildup Breakout / BWAB *(from the price-action video)*

A long contained range → a tight buildup pressed against resistance → the 20MA
catches up to the buildup lows → volatility contracts → buy the close above the
buildup high. Stop **1×ATR(20) below the buildup low** (never right at the
level). Scale out half at 2R, trail the runner on a close below the 20 or 50 MA.

Full rules, the source-video method each one came from, and where I deviated
from the discretionary parts are in the **📖 Notes** tab and inside each
strategy's screener tab.

---

## Tabs

| Tab | What it does |
|-----|--------------|
| 🎯 🔀 🧱 👻 🧨 Screener | Condition-by-condition matrix on the **latest closed bar**, plus a near-setup watchlist (1–2 conditions missing — for Kumo Pullback these are the names already armed and waiting for the wick into the Tenkan) |
| 📊 📈 📉 📐 📦 BT | Cash-constrained portfolio backtest: equity curve, exit-path breakdown, monthly P&L, full trade blotter, CSV export |
| 🕯️ Chart | Candles + Kumo + both lines with ⭐ breakout, ▲ entry and ✕ exit markers for any ticker/strategy |
| 📖 Notes | Written rules for each strategy, summaries of the two source videos, and any transcript files you drop into `transcripts/` |

---

## Run locally

```bash
git clone https://github.com/<you>/ichimoku-suite.git
cd ichimoku-suite
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m streamlit run ichimoku_dashboard.py
```

Opens at <http://localhost:8501>.

## Deploy on Streamlit Community Cloud

1. Push this folder to a GitHub repo (all files at the repo root).
2. Go to <https://share.streamlit.io> → **New app**.
3. Pick the repo/branch, set **Main file path** to `ichimoku_dashboard.py`, deploy.

No secrets or API keys are needed — data comes from Yahoo Finance via `yfinance`.

**First-run tips on Cloud:** start with a universe of 50–100 tickers on the
`1 Day` timeframe. Yahoo throttles aggressive requests; if you see "No price
data downloaded", wait a minute and hit **↻ Force refresh**. Intraday timeframes
are capped by Yahoo at 59 days (15 min) / 729 days (1 h).

---

## Files

```
ichimoku_dashboard.py   Streamlit UI — tabs, sidebar, charts, data fetching
ichimoku_engine.py      Pure pandas/numpy engine: indicators, signals, sim, backtest
strategy_docs.py        Written rules + source-video summaries + transcript loader
test_engine.py          Rule-by-rule assertions on synthetic data (no network)
test_app_smoke.py       Headless Streamlit run with yfinance stubbed out
transcripts/            Drop .txt/.md files here → they appear in the Notes tab
requirements.txt        Dependencies
.streamlit/config.toml  Dark theme + headless server defaults
```

`ichimoku_engine.py` has no Streamlit dependency, so you can import it from a
notebook or a scheduled job:

```python
import yfinance as yf, ichimoku_engine as eng

df = yf.download("AAPL", period="3y", auto_adjust=True)
df.columns = df.columns.droplevel(1)              # flatten yfinance MultiIndex
events = eng.find_signals("Kumo Pullback", "AAPL", df, eng.DEFAULT_PARAMS)
trades = eng.run_backtest(events)
print(eng.summarize(trades))
```

## Tests

```bash
python test_engine.py      # asserts every entry/exit obeys the written rules
python test_app_smoke.py   # renders the whole app headlessly, checks for exceptions
```

---

## Sidebar parameters

| Control | Applies to | Default |
|---------|-----------|---------|
| Timeframe / date range | all | 1 Day |
| Min market cap, exchanges, universe size | all | $5B, all three, 100 |
| Target 1 (%) | Kumo Pullback | 5% |
| Max bars to wait for the pullback | Kumo Pullback | 30 |
| TK cross recency (bars) | TK Cross | 3 |
| Slope lookback (bars) | TK Cross, TK Stack | 3 |
| Optional ADX filter | all (0 = off) | 0 |
| Cross recency / Chikou clear / swing lookback | Chikou Break | 12 / 3 / 10 |
| Range + buildup geometry, ATR stop, scale-out R, trail MA | Buildup Breakout | 80 / 10 bars, 1×ATR, 2R, 20MA |
| Position size, max concurrent positions | backtests | $5,000, 20 |

Leave the ADX filter at 0 to trade the strategies exactly as written.

---

⚠️ Backtests are simulations on adjusted Yahoo data with no slippage, spread,
commission or borrow costs. Educational tool, not investment advice.
