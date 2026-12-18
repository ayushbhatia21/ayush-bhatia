#!/usr/bin/env python3
"""Daily Supertrend swing alert for a stock watchlist, using Chartink data.

BUY shortlist: the daily Supertrend(10,3) turns green today, ADX(14) >= 20 and +DI > -DI.
EXIT: the Supertrend turns red today and the green run it ends began with a signal that
met the BUY rules.

Chartink's screener finds today's flips market-wide; the ADX filter and the start of each
green run are computed here from daily candles, using TradingView's Supertrend and DMI formulas.

Usage: python3 -I st_alert.py WATCHLIST_FILE [--today YYYY-MM-DD] [--json OUT_FILE]
WATCHLIST_FILE holds NSE symbols separated by spaces or newlines.
"""
import datetime
import http.cookiejar
import json
import re
import sys
import time
import urllib.parse
import urllib.request

BASE = "https://chartink.com"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
ST_LEN, ST_MULT = 10, 3.0
ADX_LEN, ADX_MIN = 14, 20.0
NO_TRADE = 1e300  # Chartink marks sessions without trades with 1.7e308


class Chartink:
    def __init__(self):
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        page = self._open(urllib.request.Request(BASE + "/screener/boss-scanner-for-btst",
                                                 headers={"User-Agent": UA})).decode()
        match = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
        if not match:
            raise RuntimeError("Chartink page has no CSRF token; the site layout may have changed")
        self.token = match.group(1)

    def _open(self, req):
        for attempt in range(3):
            try:
                return self.opener.open(req, timeout=60).read()
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(5)

    def _post(self, path, data, referer):
        req = urllib.request.Request(BASE + path, data=urllib.parse.urlencode(data).encode(), headers={
            "User-Agent": UA, "X-CSRF-TOKEN": self.token, "X-Requested-With": "XMLHttpRequest",
            "Referer": referer})
        result = json.loads(self._open(req))
        time.sleep(1)
        return result

    def scan(self, clause):
        result = self._post("/screener/process", {"scan_clause": clause},
                            BASE + "/screener/boss-scanner-for-btst")
        if result.get("scan_error"):
            raise RuntimeError("Chartink scan error: " + result["scan_error"])
        return result["data"]

    def candles(self, symbol, size=300):
        """Daily candles oldest first, as (date, open, high, low, close, volume), plus last update time."""
        query = (f"select open as 'Open', high as 'High', low as 'Low', close as 'Close', "
                 f"volume as 'Volume' where symbol='{symbol}'")
        result = self._post("/widget/process", {
            "query": query, "use_live": 1, "limit": 1, "size": size, "widget_id": -1,
            "end_time": -1, "timeframe": "day", "symbol": symbol}, f"{BASE}/stocks-new?symbol={symbol}")
        meta = result["metaData"][0]
        cols = {k: v for d in result["groupData"][0]["results"] for k, v in d.items()}
        bars = []
        for i, t in enumerate(meta["tradeTimes"]):
            o, h, l, c = (cols[k][i] for k in ("open", "high", "low", "close"))
            if max(o, h, l, c) < NO_TRADE:
                bars.append((datetime.datetime.fromtimestamp(t / 1000, IST).date(), o, h, l, c, cols["volume"][i]))
        updated = meta.get("lastUpdateTime")
        return bars, (datetime.datetime.fromtimestamp(updated / 1000, IST) if updated else None)


def rma(values, n):
    """Wilder's moving average (TradingView ta.rma), skipping leading None values."""
    out = [None] * len(values)
    start = next((i for i, v in enumerate(values) if v is not None), len(values))
    if len(values) - start < n:
        return out
    out[start + n - 1] = sum(values[start:start + n]) / n
    for i in range(start + n, len(values)):
        out[i] = (out[i - 1] * (n - 1) + values[i]) / n
    return out


def true_range(h, l, c):
    return [None] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]


def supertrend(h, l, c, n=ST_LEN, mult=ST_MULT):
    """Supertrend line and direction (True = green) per bar, as TradingView ta.supertrend."""
    tr = true_range(h, l, c)
    tr[0] = h[0] - l[0]
    atr = rma(tr, n)
    line, green = [None] * len(c), [None] * len(c)
    upper = lower = None
    for i in range(len(c)):
        if atr[i] is None:
            continue
        mid = (h[i] + l[i]) / 2
        ub, lb = mid + mult * atr[i], mid - mult * atr[i]
        if upper is None:
            is_green = False
        else:
            lb = lb if (lb > lower or c[i - 1] < lower) else lower
            ub = ub if (ub < upper or c[i - 1] > upper) else upper
            is_green = c[i] > ub if not green[i - 1] else c[i] >= lb
        upper, lower = ub, lb
        green[i] = is_green
        line[i] = lb if is_green else ub
    return line, green


def dmi(h, l, c, n=ADX_LEN):
    """ADX, +DI and -DI per bar, as TradingView ta.dmi."""
    plus_dm, minus_dm = [None], [None]
    for i in range(1, len(c)):
        up, down = h[i] - h[i - 1], l[i - 1] - l[i]
        plus_dm.append(up if up > down and up > 0 else 0)
        minus_dm.append(down if down > up and down > 0 else 0)
    tr, sp, sm = rma(true_range(h, l, c), n), rma(plus_dm, n), rma(minus_dm, n)
    plus = [None if tr[i] in (None, 0) else 100 * sp[i] / tr[i] for i in range(len(c))]
    minus = [None if tr[i] in (None, 0) else 100 * sm[i] / tr[i] for i in range(len(c))]
    dx = [None if plus[i] is None else abs(plus[i] - minus[i]) / ((plus[i] + minus[i]) or 1) for i in range(len(c))]
    adx = [None if v is None else 100 * v for v in rma(dx, n)]
    return adx, plus, minus


def meets_buy_rules(adx, plus, minus, i):
    return adx[i] is not None and adx[i] >= ADX_MIN and plus[i] > minus[i]


def analyse(ck, symbol):
    bars, _ = ck.candles(symbol)
    dates = [b[0] for b in bars]
    h, l, c, v = ([b[k] for b in bars] for k in (2, 3, 4, 5))
    line, green = supertrend(h, l, c)
    adx, plus, minus = dmi(h, l, c)
    return dict(dates=dates, close=c, volume=v, line=line, green=green, adx=adx, plus=plus, minus=minus)


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    watchlist = set(open(args[0]).read().split())
    today = datetime.datetime.now(IST).date()
    json_out = None
    if "--today" in args:
        today = datetime.date.fromisoformat(args[args.index("--today") + 1])
    if "--json" in args:
        json_out = args[args.index("--json") + 1]

    ck = Chartink()
    nifty, data_time = ck.candles("NIFTY", size=5)
    report = {"date": str(today), "watchlist_size": len(watchlist),
              "data_as_of": data_time.strftime("%Y-%m-%d %H:%M IST") if data_time else None}
    if nifty[-1][0] != today:
        report["market_closed"] = True
        print(f"MARKET_CLOSED: no NSE session on {today:%a %d %b %Y} (last session {nifty[-1][0]:%d %b %Y}).")
    else:
        st = f"supertrend( {ST_LEN} , {ST_MULT:g} )"
        turned_green = ck.scan(f"( {{cash}} ( latest close > latest {st} and 1 day ago close <= 1 day ago {st} ) )")
        turned_red = ck.scan(f"( {{cash}} ( latest close < latest {st} and 1 day ago close >= 1 day ago {st} ) )")
        buys, exits, skipped_buys, skipped_red, notes = [], [], [], 0, []

        for row in turned_green:
            sym = row["nsecode"]
            if sym not in watchlist:
                continue
            a = analyse(ck, sym)
            i = len(a["close"]) - 1
            if a["dates"][i] != today:
                notes.append(f"{sym}: no candle for today")
                continue
            if not a["green"][i]:
                notes.append(f"{sym}: Chartink shows a green flip but the local calculation does not")
            if meets_buy_rules(a["adx"], a["plus"], a["minus"], i):
                avg_vol = sum(a["volume"][i - 20:i]) / 20
                buys.append(dict(symbol=sym, close=a["close"][i], change_pct=row["per_chg"],
                                 adx=round(a["adx"][i], 1), plus_di=round(a["plus"][i], 1),
                                 minus_di=round(a["minus"][i], 1), supertrend_stop=round(a["line"][i], 2),
                                 stop_distance_pct=round(100 * (a["close"][i] - a["line"][i]) / a["close"][i], 1),
                                 volume_vs_20d=round(a["volume"][i] / avg_vol, 2) if avg_vol else None))
            else:
                if a["adx"][i] is None:
                    skipped_buys.append(f"{sym} (too little history for ADX)")
                else:
                    skipped_buys.append(f"{sym} (ADX {a['adx'][i]:.0f}, +DI {a['plus'][i]:.0f} / -DI {a['minus'][i]:.0f})")

        for row in turned_red:
            sym = row["nsecode"]
            if sym not in watchlist:
                continue
            a = analyse(ck, sym)
            i = len(a["close"]) - 1
            if a["dates"][i] != today:
                notes.append(f"{sym}: no candle for today")
                continue
            start = i - 1
            if not a["green"][start]:
                notes.append(f"{sym}: Chartink shows a red flip but the local calculation does not")
                continue
            while start > 0 and a["green"][start - 1]:
                start -= 1
            if start == 0 or a["green"][start - 1] is None:
                notes.append(f"{sym}: green run starts before the available history")
                continue
            if meets_buy_rules(a["adx"], a["plus"], a["minus"], start):
                entry = a["close"][start]
                exits.append(dict(symbol=sym, close=a["close"][i], change_pct=row["per_chg"],
                                  buy_signal_date=str(a["dates"][start]), buy_signal_close=entry,
                                  move_since_signal_pct=round(100 * (a["close"][i] / entry - 1), 1),
                                  green_days=i - start))
            else:
                skipped_red += 1

        report.update(market_closed=False, buys=buys, exits=exits, green_flips_failing_adx=skipped_buys,
                      red_flips_not_from_buy_signal=skipped_red, notes=notes,
                      market_wide_flips={"green": len(turned_green), "red": len(turned_red)})
        print(f"Supertrend({ST_LEN},{ST_MULT:g}) swing alert for {today:%a %d %b %Y}; "
              f"data as of {report['data_as_of']}; watchlist {len(watchlist)} stocks")
        print(f"\nBUY shortlist: turned green, ADX >= {ADX_MIN:g}, +DI > -DI ({len(buys)})")
        for b in buys:
            print(f"  {b['symbol']}: Rs {b['close']} ({b['change_pct']:+}%) | ADX {b['adx']}, +DI {b['plus_di']} / "
                  f"-DI {b['minus_di']} | Supertrend stop Rs {b['supertrend_stop']} ({b['stop_distance_pct']}% below) "
                  f"| volume {b['volume_vs_20d']}x 20-day average")
        print(f"\nEXIT: turned red after a green run that began with a BUY signal ({len(exits)})")
        for e in exits:
            print(f"  {e['symbol']}: Rs {e['close']} ({e['change_pct']:+}%) | BUY signal {e['buy_signal_date']} at "
                  f"Rs {e['buy_signal_close']} | {e['move_since_signal_pct']:+}% since, {e['green_days']} sessions green")
        if skipped_buys:
            print("\nGreen flips that failed the ADX filter:", ", ".join(skipped_buys))
        print(f"Red flips on stocks that never met the BUY rules (ignored): {skipped_red}")
        for n in notes:
            print("Note:", n)
    if json_out:
        json.dump(report, open(json_out, "w"), indent=1)


if __name__ == "__main__":
    main()
