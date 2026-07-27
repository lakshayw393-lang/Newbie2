"""Headless smoke test of the Streamlit app with yfinance stubbed out."""
import numpy as np
import pandas as pd
import yfinance

from test_engine import synth

TICKERS = ["NVDA", "MSFT", "AAPL", "GOOGL", "AMZN", "META", "TSLA", "JPM"]


def fake_download(batch, period=None, interval=None, **kw):
    if isinstance(batch, str):
        batch = [batch]
    batch = [b for b in batch if b in TICKERS]
    if not batch:
        return pd.DataFrame()
    frames = {}
    for s, tk in enumerate(batch):
        frames[tk] = synth(n=800, seed=hash(tk) % 97)
    out = pd.concat(frames, axis=1)
    out.columns = out.columns.swaplevel(0, 1)
    out.columns.names = ["Price", "Ticker"]
    return out.sort_index(axis=1)


yfinance.download = fake_download
if hasattr(yfinance, "screen"):
    yfinance.screen = lambda *a, **k: {"quotes": []}

from streamlit.testing.v1 import AppTest  # noqa: E402

at = AppTest.from_file("ichimoku_dashboard.py", default_timeout=600)
at.run()

if at.exception:
    for ex in at.exception:
        print("EXCEPTION:", ex.value)
    raise SystemExit(1)

print("tabs:", [t.label for t in at.tabs] if hasattr(at, "tabs") else "n/a")
print("metrics found:", len(at.metric))
for m in at.metric[:12]:
    print("  ", m.label, "=", m.value)
print("errors:", [e.value for e in at.error])
print("warnings:", [w.value for w in at.warning])
print("\nAPP SMOKE TEST PASSED")
