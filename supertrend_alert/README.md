# Supertrend swing alert

A daily check of the INDmoney "Swing trading" watchlist for daily Supertrend (10,3) flips, meant for trades held 1–2 weeks.

- **BUY shortlist:** the Supertrend turns green today, ADX(14) is at least 20 and +DI is above −DI.
- **EXIT:** the Supertrend turns red today, and the green run it ends began with a signal that met the BUY rules. Red flips on other stocks are ignored.

A scheduled task runs it at 3:20 PM IST on weekdays and emails the result. It reads the watchlist fresh from INDmoney on each run, so stocks you add are included; if INDmoney can't be reached it uses `watchlist_fallback.txt`, a snapshot from 18 Dec 2026. On market holidays it reports that there was no session and stops. Each run fetches `st_alert.py` from the `claude/bharat-dynamics-analysis-4xjn2r` branch, so changes pushed there change the scheduled run.

Signals at 3:20 PM are based on the day's candle before the 3:30 close, so a flip can still reverse by the close.

## Data

Daily candles and the market-wide flip scans come from Chartink's website endpoints, which are not a documented public API and could change or be blocked. Supertrend and ADX are computed in `st_alert.py` with TradingView's formulas; on a 24-stock sample they matched Chartink's own values.

## Run it by hand

```
python3 -I st_alert.py watchlist.txt            # today's signals
python3 -I st_alert.py watchlist.txt --json out.json
python3 -I st_alert.py watchlist.txt --today 2026-12-19   # reports a day with no session
```

`watchlist.txt` holds NSE symbols separated by spaces or newlines.
