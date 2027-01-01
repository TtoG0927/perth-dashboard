"""Refresh data.json: ASX 200 and S&P 500 closes, and yesterday's world headlines. Each part keeps its old data if its source fails."""
import json, re, html, sys
import datetime as dt
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

PERTH = ZoneInfo("Australia/Perth")
FEEDS = [("Google 新聞", "https://news.google.com/rss/headlines/section/topic/WORLD?hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
         ("BBC 中文", "https://feeds.bbci.co.uk/zhongwen/trad/rss.xml")]


def closes(symbol, zone):
    import yfinance as yf
    frame = yf.Ticker(symbol).history(period="2mo", interval="1d", auto_adjust=False)
    now, rows = dt.datetime.now(ZoneInfo(zone)), []
    for stamp, value in frame["Close"].dropna().items():
        day = stamp.date()
        if now >= dt.datetime.combine(day, dt.time(16, 5), ZoneInfo(zone)):  # finished sessions only
            rows.append({"d": day.isoformat(), "c": round(float(value), 2)})
    if len(rows) < 5:
        raise ValueError("too few rows for " + symbol)
    return {"rows": rows[-23:]}


def text(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(value or "")))).strip()


def parse(xml, name, day):
    items = []
    for it in ET.fromstring(xml).iter("item"):
        try:
            when = parsedate_to_datetime(it.findtext("pubDate")).astimezone(PERTH).date()
        except (TypeError, ValueError):
            continue
        link, title = (it.findtext("link") or "").strip(), text(it.findtext("title"))
        if when != day or not title or not link.startswith("https://"):
            continue
        source, body = text(it.findtext("source")) or name, text(it.findtext("description"))
        if title.endswith(" - " + source):
            title = title[:-len(" - " + source)]
        if name.startswith("Google"):
            body = ""  # Google's description only repeats the headlines
        items.append({"title": title[:44], "text": body[:46] + ("…" if len(body) > 46 else ""), "source": source[:30], "url": link})
    return items


def news():
    day, got = dt.datetime.now(PERTH).date() - dt.timedelta(days=1), []
    for name, url in FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                got += [n for n in parse(r.read(), name, day) if n["title"] not in {g["title"] for g in got}]
        except Exception as e:
            print("feed failed:", name, e, file=sys.stderr)
        print("headlines so far:", name, len(got))
        if len(got) >= 5:
            break
    if not got:
        raise ValueError("no headlines dated " + day.isoformat())
    return {"date": day.isoformat(), "items": got[:5]}


def main():
    with open("data.json", encoding="utf-8") as f:
        data = json.load(f)
    jobs = {"asx": lambda: closes("^AXJO", "Australia/Sydney"), "market": lambda: closes("^GSPC", "America/New_York")}
    yesterday = (dt.datetime.now(PERTH).date() - dt.timedelta(days=1)).isoformat()
    if data["news"]["date"] != yesterday or len(data["news"]["items"]) < 5:
        jobs["news"] = news
    else:  # nothing to save, but log whether the feeds still work
        try:
            print("news check:", [n["title"] for n in news()["items"]])
        except Exception as e:
            print("news check failed:", e, file=sys.stderr)
    for key, job in jobs.items():
        try:
            data[key] = job()
            print("updated", key)
        except Exception as e:
            print("kept old", key, "-", e, file=sys.stderr)
    data["at"] = dt.datetime.now(PERTH).isoformat(timespec="minutes")
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
