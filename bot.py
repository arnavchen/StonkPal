import os
import time
import finnhub
import pandas as pd
import numpy as np
from dotenv import load_dotenv
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

# -----------------------------
# Load Environment Variables
# -----------------------------
load_dotenv()

FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY")
EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")
EMAIL_TO = os.getenv("EMAIL_TO")

SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL", 60))
PCT_MOVE_5MIN = float(os.getenv("PCT_MOVE_5MIN", 3.0))
REL_VOL_THRESHOLD = float(os.getenv("REL_VOL_THRESHOLD", 1.8))
RSI_UPPER = float(os.getenv("RSI_UPPER", 85))
BREAKOUT_LOOKBACK = int(os.getenv("BREAKOUT_LOOKBACK", 20))
VWAP_CONFIRM = os.getenv("VWAP_CONFIRM", "True") == "True"
MIN_PRICE = float(os.getenv("MIN_PRICE", 1.0))

# -----------------------------
# Initialize Finnhub
# -----------------------------
finnhub_client = finnhub.Client(api_key=FINNHUB_API_KEY)

# -----------------------------
# Load Watchlist
# -----------------------------
WATCHLIST_FILE = "watchlist.txt"
symbols = [s.strip().upper() for s in open(WATCHLIST_FILE).readlines()]

# -----------------------------
# Email Function
# -----------------------------
def send_email(subject, body):
    msg = MIMEMultipart()
    msg['From'] = EMAIL_ADDRESS
    msg['To'] = EMAIL_TO
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'plain'))

    try:
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
        server.send_message(msg)
        server.quit()
        print(f"Email sent: {subject}")
    except Exception as e:
        print("Email failed:", e)

# -----------------------------
# Utility Functions
# -----------------------------
def compute_rsi(prices, period=14):
    if len(prices) < period:
        return None
    deltas = np.diff(prices)
    seed = deltas[:period]
    up = seed[seed >= 0].sum() / period
    down = -seed[seed < 0].sum() / period
    if down == 0:
        return 100
    rs = up / down
    rsi = 100 - 100 / (1 + rs)
    for delta in deltas[period:]:
        gain = max(delta,0)
        loss = -min(delta,0)
        up = (up * (period -1) + gain) / period
        down = (down * (period -1) + loss) / period
        rs = up / down if down != 0 else 0
        rsi = 100 - 100 / (1 + rs) if down != 0 else 100
    return rsi

def fetch_candles(symbol):
    now = int(time.time())
    past = now - 3600*24  # 24 hours
    data = finnhub_client.stock_candles(symbol, '1', past, now)
    if data['s'] != 'ok':
        return None
    df = pd.DataFrame(data)
    return df

def compute_vwap(df):
    typical_price = (df['h'] + df['l'] + df['c']) / 3
    vwap = (typical_price * df['v']).cumsum() / df['v'].cumsum()
    return vwap.iloc[-1]

# -----------------------------
# Cooldown dictionary to avoid duplicate alerts
# -----------------------------
cooldown = {}

# -----------------------------
# Main Loop
# -----------------------------
print(f"Finnhub Momentum Bot Running. Watching {len(symbols)} symbols...\n")

while True:
    for s in symbols:
        try:
            q = finnhub_client.quote(s)
            price = q['c']
            prev_close = q['pc']

            df = fetch_candles(s)
            if df is None or df.empty:
                continue

            # Latest candle volume
            latest_volume = df['v'].iloc[-1]

            # Relative volume
            vol_avg = df['v'].rolling(window=20, min_periods=5).mean().iloc[-1]
            rel_vol = latest_volume / (vol_avg + 1e-9)

            if price < MIN_PRICE:
                continue

            move_pct = ((price - prev_close)/prev_close)*100

            df = fetch_candles(s)
            if df is None or df.empty:
                continue

            # Volume check
            vol_avg = df['v'].rolling(window=20, min_periods=5).mean().iloc[-1]
            rel_vol = volume / (vol_avg + 1e-9)

            # RSI
            rsi = compute_rsi(df['c'].values)

            # VWAP
            vwap = compute_vwap(df)

            # Breakout
            breakout = False
            if len(df) > BREAKOUT_LOOKBACK:
                recent_high = df['h'].iloc[-BREAKOUT_LOOKBACK:-1].max()
                breakout = price > recent_high

            # Compose alert conditions
            price_spike = move_pct >= PCT_MOVE_5MIN
            vol_spike = rel_vol >= REL_VOL_THRESHOLD
            vwap_ok = price > vwap if VWAP_CONFIRM else True
            rsi_ok = rsi < RSI_UPPER if rsi is not None else True

            alert_condition = (price_spike or breakout) and vol_spike and vwap_ok and rsi_ok

            # Check cooldown
            now_time = time.time()
            last_alert = cooldown.get(s, 0)
            if alert_condition and now_time - last_alert > SCAN_INTERVAL*3:  # 3 intervals cooldown
                body = (f"📈 {s} ALERT\n"
                        f"Price: {price:.2f} | Move: {move_pct:.2f}% | RSI: {rsi:.1f}\n"
                        f"RelVol: {rel_vol:.2f} | Breakout: {breakout} | VWAP: {vwap:.2f}")
                send_email(f"Momentum Alert: {s}", body)
                cooldown[s] = now_time

            if rsi:
                if rsi < 25 and now_time - last_alert > SCAN_INTERVAL*3:
                    send_email(f"📈 {s} Oversold Alert", f"{s} RSI={rsi:.1f} potential bounce")
                    cooldown[s] = now_time
                if rsi > 75 and now_time - last_alert > SCAN_INTERVAL*3:
                    send_email(f"🔻 {s} Overbought Alert", f"{s} RSI={rsi:.1f} caution of pullback")
                    cooldown[s] = now_time

        except Exception as e:
            print(f"Error with {s}: {e}")

    time.sleep(SCAN_INTERVAL)
