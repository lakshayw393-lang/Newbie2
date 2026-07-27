"""
strategy_docs.py
================
Written rules for each strategy (rendered in the "Strategy Notes" tab) plus a
loader for any transcripts you drop into the ./transcripts/ folder.

Anything you save as .txt or .md inside ./transcripts/ shows up automatically
in the Notes tab — no code changes needed.
"""

from pathlib import Path

TRANSCRIPT_DIR = Path(__file__).parent / "transcripts"


# ─── THE THREE CODED STRATEGIES ───────────────────────────────────────────────
STRATEGY_RULES = {
    "Kumo Pullback": r"""
### Kumo Pullback — state machine, long only

Colour key: **Tenkan-sen (9) = blue line**, **Kijun-sen (26) = red line**,
`senkou_max` = the top of the Kumo at that bar.

| # | Step | Mechanical rule |
|---|------|-----------------|
| 1 | **Breakout — arms the setup** | `close > senkou_max` while the *previous* bar was at or below it |
| 2 | **Regime** | `tenkan > kijun` must hold at the breakout bar **and** still hold at entry |
| 3 | **Pullback trigger** | On a **later** bar: `low <= tenkan` **and** `close > tenkan` **and** `close > senkou_max`. That is "wick into the blue line, close back above it." **Enter at that bar's close.** |
| 4 | **Stop** | Exit on any bar where `close < kijun` |
| 5 | **Target 1** | +5% from entry (configurable) → scale out half |
| 6 | **Runner** | Exit on `tenkan < kijun` (bear TK cross), with the Kijun-close stop still live underneath |

**State machine details as coded**

* The setup stays *armed* until one of three things happens: the trigger fires,
  the regime breaks (`tenkan < kijun`), or `max_wait` bars pass without a
  trigger. All three are visible in the screener.
* A fresh breakout **re-arms** the setup, so a failed first attempt does not
  permanently disqualify the name.
* The trigger can never fire on the breakout bar itself — step 3 says *a later
  bar*, which is what makes this a pullback entry rather than a breakout entry.
* Exit precedence inside one bar: target fill (intrabar `high >= target`) →
  Kijun-close stop → bear TK cross. The TK-cross exit is applied to whatever
  size is still open, not only to the runner, since a bear cross invalidates the
  whole premise.
""",

    "TK Cross Below Cloud": r"""
### TK Cross Below Cloud — long only

| Condition | Mechanical rule |
|-----------|-----------------|
| Price above both lines | `close > tenkan` **and** `close > kijun` |
| Fresh bullish cross | blue crossed above red within the last `cross_lb` bars |
| Blue rising | `tenkan > tenkan[-slope_lb]` |
| Location | price **below or inside** the cloud → `close < senkou_max` |
| Exit | trail until a bar **closes below the red line** (`close < kijun`) |

**Why the location filter matters.** Taking the cross while price is still under
the Kumo is the early-reversal version of the trade: you are buying the
transition, not the confirmed trend, so the risk unit is small and the runway to
the far side of the cloud is the reward. The trade-off is a lower hit rate —
size accordingly.

Entries fire on the **first** bar where every condition is true; the strategy
will not re-enter until the previous trade has closed.
""",

    "Chikou Break": r"""
### Chikou Break — long only *(mechanised from the Ichimoku video)*

The video's central claim: a Tenkan/Kijun cross tells you momentum shifted, not
that the trend turned. Inside a downtrend it is very often just a pullback. The
**Chikou span** — today's close plotted 26 bars back — is the confirmation: while
it is buried in old price action there is overhead supply above; when it clears
those candles, the move has open space.

| # | Step | Mechanical rule as coded |
|---|------|--------------------------|
| 1 | Prior downtrend | at the cross bar, `close < senkou_min` (price under the cloud) |
| 2 | Heads-up, **not** an entry | Tenkan/Kijun **gold cross below the kumo** (`tenkan < senkou_min` at the cross), within `chikou_cross_lb` bars |
| 3 | Wait | nothing is bought on the cross itself |
| 4 | **Entry** | the Chikou clears the old candles: `close > max(high[i-26-clear+1 .. i-26])`, and it was *not* already clear on the previous bar |
| 5 | Stop | below the Kijun **or** the swing low, whichever is lower, minus a small buffer |
| 6 | Ride it | exit when a bar closes below the Kijun — "ride the trend as long as the Kijun is respected" |

**Deliberate deviations.** The video's target is "next resistance, or the far
side of the Kumo on a higher timeframe" — too discretionary to backtest, so the
Kijun close does all the work on the exit side. The video's qualitative filters
("avoid when the Chikou is stuck sideways", "no momentum, no trade") are
approximated by the fresh-break requirement in step 4 and, if you want it, the
optional ADX gate in the sidebar. Shorts are the exact mirror in the video; this
dashboard is long-only.
""",

    "Buildup Breakout": r"""
### Buildup Breakout (BWAB) — long only *(mechanised from the price-action video)*

The video's "breakout with a buildup": a long range, then a tight consolidation
pressed right against resistance. The buildup is the tell — buyers keep paying up
*at* resistance instead of backing away, so there is demand willing to chase.

| # | Step | Mechanical rule as coded |
|---|------|--------------------------|
| 1 | Prior range | over the `range_bars` before the buildup, height `(high-low)/high <= range_max_pct` |
| 2 | Tight buildup at resistance | over the last `buildup_bars`, height `(high-low)/low <= buildup_tight` **and** the buildup high sits within 2% of the range resistance |
| 3 | The 20MA has caught up | `sma20 >= buildup low` — the video's tip that the MA should touch the lows of the buildup before you expect the break |
| 4 | Volatility contracted | average bar range across the buildup < average bar range across the range (contraction precedes expansion) |
| 5 | **Entry** | `close > buildup high` while the previous bar closed at/below it |
| 6 | Stop | **1×ATR(20) below the buildup low** — never smack under the level, which is exactly where stops get hunted |
| 7 | Exits | scale out half at `partial_rr` × risk (default 2R), then trail the remainder on a close below the 20 or 50 MA |

**Which techniques this encodes.** #2 breakout-with-buildup, #6 first pullback
(the MA catching up to the lows), #7 don't trade far from value (the buildup *is*
the value area), #8 stop placement away from the obvious level, #10 volatility
contraction leading to expansion. The discretionary ones — false break, retest,
break of structure, the multi-plan combo — stay in the notes rather than the
code, since they need a human read of context.
""",

    "TK Stack Below Cloud": r"""
### TK Stack Below Cloud — long only

| Condition | Mechanical rule |
|-----------|-----------------|
| Price above both lines | `close > tenkan` **and** `close > kijun` |
| Bullish stack | `tenkan > kijun` |
| Both lines rising | `tenkan > tenkan[-slope_lb]` **and** `kijun > kijun[-slope_lb]` |
| Location | price **entirely below** the cloud → `close < senkou_min` |
| Exit | trail until a bar **closes below the red line** (`close < kijun`) |

This is the stricter sibling of the TK Cross setup. It drops the "cross must be
recent" requirement — the cross may have happened long ago — but demands that
*both* Ichimoku lines are already turning up while price is still under the
whole cloud. It fires much less often, which is the point.

The exit rule was not specified separately, so it mirrors strategy 2: a close
below the Kijun ends the trade.
""",
}


# ─── SOURCE MATERIAL — MY SUMMARIES, NOT THE RAW TRANSCRIPTS ──────────────────
SOURCE_NOTES = {
    "Ichimoku — Chikou Span breakout after a TK cross": r"""
**Source:** *Japanese Ichimoku Trader Kei* — Chikou-span breakout after a
Tenkan/Kijun cross. Summarised in my own words.

**The core claim.** A Tenkan/Kijun cross on its own tells you momentum has
shifted, not that the trend has turned — inside a larger downtrend it is very
often just a pullback or short-term noise, which is why traders who enter on the
cross alone get trapped. The Chikou span (close plotted 26 bars back) is used as
the confirmation: while it is buried inside old price action, the market still
has overhead supply to chew through. When it breaks clear of the past candles,
that resistance is cleared and the move has open space.

**Long sequence as taught**
1. Establish that the prior trend was *down*: price under the Kijun, bearish
   Kumo, Chikou below the candles.
2. Wait for a Tenkan/Kijun gold cross **below** the Kumo. This is a heads-up,
   not an entry — the cloud is still bearish and structure is unbroken.
3. Wait for the Chikou span to break **above** the past candles. This is the
   timing trigger.
4. Enter on that breakout candle. Stop below the Kijun or the nearest swing low.
   Target: the next resistance, or the far side of the Kumo on a higher
   timeframe.

Shorts are the exact mirror: death cross above the Kumo, then a Chikou break
*below* past price.

**Filters and warnings**
* Works best after a long, extended prior trend, when the cross happens near or
  outside the Kumo, and when the Chikou break is clean rather than stalling
  halfway inside old candles.
* Avoid it entirely when the Chikou is stuck sideways in old price, or when
  there was no clear trend before the cross. No momentum, no trade.
* The Kijun is treated as the equilibrium line — once it is lost, the setup is
  weak. Ride the trend as long as the Kijun is respected.
* Higher-timeframe alignment (weekly cross, daily Chikou break) is a stronger
  signal than either alone.
* Quality over quantity: the setup is not supposed to appear every day.

**How this relates to the coded strategies.** The three strategies in this app
keep the structural logic — cross as heads-up, a second event as the timing
trigger, Kijun as both stop and trail — but use price-versus-Tenkan and
price-versus-Kumo as the trigger instead of the Chikou span, which makes them
unambiguous to backtest.
""",

    "Price action — 11 techniques": r"""
**Source:** *Rayner Teo* — 11 price-action strategies and techniques.
Summarised in my own words.

1. **False break (reversal).** Strong momentum into support, price takes out the
   prior lows, then within one to three candles reverses hard and closes back
   above support. You are trading against the breakout crowd whose stops sit
   just beyond the level. Mirror for shorts at resistance.
2. **Breakout with a buildup ("BWAB").** Range market (roughly 80+ bars), then a
   tight consolidation of ~10 bars pressed right up against resistance. The
   buildup is the tell that buyers keep paying up *at* resistance. Buy-stop above
   the buildup high.
3. **Pre-breakout.** Combine the first two: find the buildup on the higher
   timeframe, then drop to a timeframe 4–6× lower and take a false-break entry
   inside it. Gets you in before the actual break, with a much tighter stop.
4. **Break of structure.** Wait for price to reach an area of value on the
   higher timeframe (support/resistance, trendline, channel, moving average),
   then drop down and enter when the lower timeframe prints its first higher
   high *and* higher low. Never trade the structure break blind — it has to be
   leaning on higher-timeframe value.
5. **Retest.** Don't chase. Wait for price to come back to the broken level
   (old resistance as new support, or the reverse) and take a rejection there.
   The stop sits behind the level, so the market has to work to reach it.
6. **First pullback.** For when the retest never comes. Wait for a shallow
   pullback with small-range candles, let the 20-period MA catch up to the lows
   of the pullback, then buy the break of the pullback high. The MA gives you a
   logical stop reference that did not exist while price was extended.
7. **Don't trade far from an area of value.** If price is stretched away from
   the 50 MA, the trendline or the channel, skip it — there is no sane stop
   placement and a snapback is the higher-probability next move.
8. **Don't put stops right at the level.** Stops sitting immediately below
   support or above resistance are exactly where liquidity is hunted. Use a
   volatility buffer — the video uses 1× ATR(20) beyond the swing.
9. **Avoid shorting higher lows into resistance.** A staircase of higher lows
   pressing into resistance is strength, not exhaustion — it usually breaks. The
   mirror: a series of lower highs into support is weakness, so don't buy it.
10. **Volatility contraction leads to expansion.** Enter while volatility is
    compressed — that is where the stop is tight and the reward-to-risk is
    favourable. The quiet period before a big move is the market storing energy.
11. **The ultimate combo.** Don't be a one-trick pony. Map several plans in
    advance for the same chart: breakout-with-buildup, retest, first pullback,
    lower-timeframe false break — then trade whichever one the market actually
    gives you.

**Where this shows up in the code.** Techniques 2, 5, 6 and 10 are essentially
the Kumo Pullback strategy in Ichimoku clothing: the cloud break is the breakout,
the wick into the Tenkan is the pullback/retest, the Tenkan is the moving average
that has to "catch up," and the Kijun is the structural stop. Technique 7 is why
the pullback entry exists at all instead of chasing the breakout bar.
""",
}


def load_transcripts() -> list[tuple[str, str]]:
    """Return [(filename, text)] for every .txt/.md file in ./transcripts/."""
    out = []
    if not TRANSCRIPT_DIR.exists():
        return out
    for path in sorted(TRANSCRIPT_DIR.iterdir()):
        if path.suffix.lower() in {".txt", ".md", ".vtt", ".srt"}:
            try:
                out.append((path.name, path.read_text(encoding="utf-8", errors="replace")))
            except Exception:
                continue
    return out


# Which source write-up belongs with which coded strategy (used by the screener
# tabs to show the method inline).
SOURCE_FOR_STRATEGY = {
    "Chikou Break": "Ichimoku — Chikou Span breakout after a TK cross",
    "Buildup Breakout": "Price action — 11 techniques",
}
