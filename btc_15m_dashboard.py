"""BTC/USD 15-minute directional dashboard (experimental; no live trading).
Refreshes market data and screen every 15 seconds, generates a signal per completed
15-minute candle, and records outcomes to CSV when the next candle closes.
"""
import csv, json, time, urllib.request, os
from datetime import datetime, time as clock_time, timedelta
from zoneinfo import ZoneInfo

PRODUCT = "BTC-USD"
GRANULARITY = 900
REFRESH_SECONDS = 15
EASTERN = ZoneInfo("America/New_York")
SESSION_START = clock_time(14, 15)  # 2:15 PM Eastern; today's start gate
LOG_FILE = "btc_15m_predictions.csv"
INITIAL_REFERENCE = 59780.64  # informational only; not used for later cycles


def fetch_candles():
    url = f"https://api.exchange.coinbase.com/products/{PRODUCT}/candles?granularity={GRANULARITY}"
    req = urllib.request.Request(url, headers={"User-Agent": "BTC-15m-Dashboard/1.0"})
    with urllib.request.urlopen(req, timeout=15) as response:
        raw = json.loads(response.read().decode())
    now = int(time.time())
    rows = sorted(raw, key=lambda r: r[0])
    rows = [r for r in rows if int(r[0]) + GRANULARITY <= now]
    return [{"time": int(r[0]), "low": float(r[1]), "high": float(r[2]),
             "open": float(r[3]), "close": float(r[4]), "volume": float(r[5])} for r in rows]


def ema(values, period):
    alpha = 2 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(alpha * v + (1-alpha) * out[-1])
    return out


def rsi(values, period=14):
    if len(values) < period + 1: return None
    changes = [values[i]-values[i-1] for i in range(1, len(values))]
    gains, losses = [max(x, 0) for x in changes], [max(-x, 0) for x in changes]
    ag, al = sum(gains[:period])/period, sum(losses[:period])/period
    for i in range(period, len(changes)):
        ag, al = (ag*(period-1)+gains[i])/period, (al*(period-1)+losses[i])/period
    return 100.0 if al == 0 else 100 - 100/(1+ag/al)


def predict(candles):
    closes = [c["close"] for c in candles]
    if len(closes) < 30: raise ValueError("Need at least 30 completed candles")
    e9, e21, rv = ema(closes, 9), ema(closes, 21), rsi(closes, 14)
    price, score, features = closes[-1], 0, []
    trend = 1 if e9[-1] > e21[-1] else -1
    score += 2*trend; features.append("EMA trend bullish" if trend > 0 else "EMA trend bearish")
    above = 1 if price > e9[-1] else -1
    score += above; features.append("price above EMA9" if above > 0 else "price below EMA9")
    if 52 <= rv <= 68: score += 1; features.append("RSI bullish zone")
    elif 32 <= rv <= 48: score -= 1; features.append("RSI bearish zone")
    elif rv > 72: score -= 1; features.append("RSI overextended high")
    elif rv < 28: score += 1; features.append("RSI overextended low")
    change = closes[-1]-closes[-2]
    if change > 0: score += 1; features.append("last candle green")
    elif change < 0: score -= 1; features.append("last candle red")
    direction = "UP" if score >= 3 else "DOWN" if score <= -3 else "NO EDGE"
    return {"price": price, "ema9": e9[-1], "ema21": e21[-1], "rsi": rv,
            "score": score, "direction": direction, "features": features}


def init_log():
    try:
        with open(LOG_FILE, "x", newline="") as f:
            csv.writer(f).writerow(["signal_time_et", "price_at_signal", "prediction", "score", "rsi", "ema9", "ema21", "features", "outcome_time_et", "outcome_price", "actual_direction", "correct"])
    except FileExistsError: pass


def append_prediction(row):
    with open(LOG_FILE, "a", newline="") as f: csv.writer(f).writerow(row)


def read_stats():
    try:
        with open(LOG_FILE, newline="") as f: rows = list(csv.DictReader(f))
        scored = [r for r in rows if r.get("correct") in ("True", "False")]
        wins = sum(r["correct"] == "True" for r in scored)
        return len(scored), wins, (wins/len(scored)*100 if scored else None)
    except (FileNotFoundError, csv.Error): return 0, 0, None


def draw(result, candle, pending, stats, now):
    os.system("cls" if os.name == "nt" else "clear")
    stamp = datetime.fromtimestamp(candle["time"]+GRANULARITY, EASTERN)
    next_boundary = datetime.fromtimestamp(candle["time"]+2*GRANULARITY, EASTERN)
    remaining = max(0, int((next_boundary-now).total_seconds()))
    mins, secs = divmod(remaining, 60)
    count, wins, accuracy = stats
    print("="*66)
    print(" BTC/USD  |  15-MINUTE DIRECTION DASHBOARD  |  PAPER / SIGNALS ONLY")
    print("="*66)
    print(f"Updated: {now.strftime('%Y-%m-%d %I:%M:%S %p %Z')}")
    print(f"BTC spot (last completed candle): ${result['price']:,.2f}")
    print(f"Reference noted by user: ${INITIAL_REFERENCE:,.2f} (informational only)")
    print("-"*66)
    print(f" SIGNAL: {result['direction']:<10} Score: {result['score']:+d}")
    print(f" Signal cycle begins: {stamp.strftime('%I:%M %p %Z')}")
    print(f" Next 15-minute candle closes in: {mins:02d}:{secs:02d}")
    print("-"*66)
    print(f"EMA 9: ${result['ema9']:,.2f}    EMA 21: ${result['ema21']:,.2f}")
    print(f"RSI 14: {result['rsi']:.1f}")
    print("Factors: " + "; ".join(result['features']))
    print("-"*66)
    if pending:
        print(f"Tracked prediction: {pending['prediction']} from ${pending['price']:,.2f}")
        print("Outcome is evaluated at the next completed candle close.")
    else: print("Tracked prediction: none (NO EDGE or awaiting signal)")
    print(f"Resolved signals: {count} | Correct: {wins} | Accuracy: {accuracy:.1f}%" if accuracy is not None else f"Resolved signals: {count} | Accuracy: not yet available")
    print(f"Log: {LOG_FILE} | Refresh: {REFRESH_SECONDS}s | Ctrl+C to stop")
    print("="*66)
    print("Experimental heuristic only; not a reliable forecast or financial advice.")


def main():
    init_log()
    today = datetime.now(EASTERN).date()
    start_dt = datetime.combine(today, SESSION_START, tzinfo=EASTERN)
    pending, last_processed = None, None
    print("BTC 15m dashboard. Session start gate: 2:15 PM Eastern (today).")
    print("Starting immediately if launched after the gate. Ctrl+C to stop.")
    while True:
        try:
            now = datetime.now(EASTERN)
            if now < start_dt:
                time.sleep(min(REFRESH_SECONDS, max(1, (start_dt-now).total_seconds())))
                continue
            candles = fetch_candles()
            if len(candles) < 30: raise ValueError("Not enough candle history yet")
            latest = candles[-1]
            # Close the previously tracked 15m interval when its candle is complete.
            if pending and latest["time"] >= pending["signal_epoch"]:
                actual = "UP" if latest["close"] > pending["price"] else "DOWN" if latest["close"] < pending["price"] else "FLAT"
                correct = pending["prediction"] == actual if actual in ("UP", "DOWN") else False
                outcome_stamp = datetime.fromtimestamp(latest["time"]+GRANULARITY, EASTERN).strftime("%Y-%m-%d %I:%M %p %Z")
                append_prediction([pending["stamp"], pending["price"], pending["prediction"], pending["score"], pending["rsi"], pending["ema9"], pending["ema21"], pending["features"], outcome_stamp, latest["close"], actual, correct])
                pending = None
            result = predict(candles)
            # Re-evaluate the dashboard on every refresh; only issue new signal once per candle.
            if latest["time"] != last_processed:
                last_processed = latest["time"]
                stamp = datetime.fromtimestamp(latest["time"]+GRANULARITY, EASTERN).strftime("%Y-%m-%d %I:%M %p %Z")
                if result["direction"] in ("UP", "DOWN"):
                    pending = {"signal_epoch": latest["time"]+GRANULARITY, "stamp": stamp,
                               "price": result["price"], "prediction": result["direction"],
                               "score": result["score"], "rsi": result["rsi"], "ema9": result["ema9"],
                               "ema21": result["ema21"], "features": "; ".join(result["features"])}
                else: pending = None
            draw(result, latest, pending, read_stats(), now)
            time.sleep(REFRESH_SECONDS)
        except KeyboardInterrupt:
            print("\nStopped. No real orders were placed."); break
        except Exception as e:
            print(f"Fetch/dashboard error: {e}"); time.sleep(REFRESH_SECONDS)

if __name__ == "__main__": main()
