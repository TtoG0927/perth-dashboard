"""Refresh data.json: ASX 200 and S&P 500 closes, and yesterday's world headlines. Each part keeps its old data if its source fails."""
import json, re, html, sys
import datetime as dt
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

PERTH = ZoneInfo("Australia/Perth")
FEEDS = [("中央社", "https://feeds.feedburner.com/rsscna/intworld"),
         ("RFI", "https://www.rfi.fr/tw/rss"),
         ("Google 新聞", "https://news.google.com/rss/headlines/section/topic/WORLD?hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
         ("Google 新聞", "https://news.google.com/rss/search?q=%E5%9C%8B%E9%9A%9B+when:2d&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"),
         ("BBC 中文", "https://feeds.bbci.co.uk/zhongwen/trad/rss.xml")]
# questions, oddities, photo and video items, opinion and round-ups are not "big news"
SKIP = re.compile(r"[?？]|奇聞|影／|圖／|影音|懶人包|專欄|評論|觀點|社論|星座|網友|回顧|早報|晚報|一次看|為何|如何|什麼")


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
        title = re.split(r"\s*[|｜]\s*", title)[0]
        if len(title) < 8 or SKIP.search(title):
            continue
        if name.startswith("Google"):
            body = ""  # Google's description only repeats the headlines
        items.append({"title": title[:44], "text": body[:46] + ("…" if len(body) > 46 else ""), "source": source[:30], "url": link})
    return items


def pairs(title):
    t = re.sub(r"[\W_]+", "", title)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def pick(items, n=5):
    """Most widely reported first: score a story by how many outlets carry a similar headline, one item per story."""
    sets = [pairs(i["title"]) for i in items]
    alike = lambda a, b: len(sets[a] & sets[b]) >= 3
    score = [len({items[b]["source"] for b in range(len(items)) if alike(a, b)}) for a in range(len(items))]
    chosen = []
    for a in sorted(range(len(items)), key=lambda a: (-score[a], not items[a]["text"], a)):
        if not any(len(sets[a] & sets[b]) >= 2 for b in chosen):
            chosen.append(a)
        if len(chosen) == n:
            break
    return [items[a] for a in chosen]


def news():
    day, got = dt.datetime.now(PERTH).date() - dt.timedelta(days=1), []
    for name, url in FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                new = parse(r.read(), name, day)
            got += new
            print("headlines:", name, len(new))
        except Exception as e:
            print("feed failed:", name, e, file=sys.stderr)
    if not got:
        raise ValueError("no headlines dated " + day.isoformat())
    return {"date": day.isoformat(), "items": pick(got)}


WEATHER = ("https://api.open-meteo.com/v1/forecast?latitude=-31.9523&longitude=115.8613"
           "&current=temperature_2m,apparent_temperature,weather_code"
           "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,uv_index_max"
           "&forecast_days=3&timezone=Australia%2FPerth")


def weather():
    """Raw Open-Meteo answer, the page's fallback when it cannot reach Open-Meteo itself."""
    req = urllib.request.Request(WEATHER, headers={"Origin": "https://ttog0927.github.io", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        print("open-meteo allows pages from:", r.headers.get("Access-Control-Allow-Origin"))
        raw = json.load(r)
    print("now:", raw["current"], raw["daily"])
    return {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "raw": raw}


def main():
    with open("data.json", encoding="utf-8") as f:
        data = json.load(f)
    jobs = {"weather": weather, "asx": lambda: closes("^AXJO", "Australia/Sydney"), "market": lambda: closes("^GSPC", "America/New_York")}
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
