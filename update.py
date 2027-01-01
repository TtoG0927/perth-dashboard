"""Refresh data.json: ASX 200 and S&P 500 closes, and yesterday's economic news. Each part keeps its old data if its source fails."""
import json, re, html, sys
import datetime as dt
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

PERTH = ZoneInfo("Australia/Perth")
FEEDS = [("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml"),
         ("The Guardian", "https://www.theguardian.com/business/economics/rss"),
         ("The Guardian", "https://www.theguardian.com/uk/business/rss"),
         ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258"),
         ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10001147"),
         ("The Economist", "https://www.economist.com/finance-and-economics/rss.xml"),
         ("NPR", "https://feeds.npr.org/1017/rss.xml"),
         ("Sky News", "https://feeds.skynews.com/feeds/rss/business.xml")]
# headlines about the economy itself rank above company news
ECON = re.compile(r"\b(econom\w*|inflation|interest|rates?|central bank|fed|federal reserve|rba|ecb|bank of england|tariffs?|trade|gdp|recession|growth|jobs|unemployment|wages?|oil|copper|gold|prices?|markets?|stocks?|shares|bonds?|yields?|dollar|yuan|yen|currency|debt|budget|exports?|imports?|housing|mortgages?|opec)\b", re.I)
# questions, features, live pages, video, opinion and sport are not "big news"
SKIP = re.compile(r"\?|\b(how|why|what|watch|video|live|podcast|opinion|quiz|pictures|photos|review|analysis|explained|football|cricket|list of|key events|year in)\b", re.I)
COMMON = set("after says said over with from that this have been will their more than into amid about year years new people first against could world news as is are was were the and for but not his her its who".split())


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
        if len(title) < 15 or SKIP.search(title):
            continue
        items.append({"title": cut(title, 110), "text": cut(body, 130), "source": name, "url": link})
    return items


def cut(t, n):
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0].rstrip(",;:. ") + "…"


def pairs(title):
    return {w[:6] for w in re.findall(r"[a-z]{3,}", title.lower()) if w not in COMMON}


def weight(item):
    """World-economy words in the headline count double those in the summary; UK-local stories and surveys drop."""
    words = lambda t: len({w.lower() for w in ECON.findall(t)})
    local = re.search(r"\b(UK|Britain|British|London|England|Scotland|Wales|Burnham|thinktank|survey|readers|households|HMRC)\b", item["title"])
    return 2 * words(item["title"]) + words(item["text"]) - (4 if local else 0)


def pick(items, n=2):
    """Most widely reported first: score a story by how many outlets carry a similar headline, one item per story."""
    sets = [pairs(i["title"]) for i in items]
    alike = lambda a, b: len(sets[a] & sets[b]) >= 2
    score = [len({items[b]["source"] for b in range(len(items)) if alike(a, b)}) for a in range(len(items))]
    chosen = []
    for a in sorted(range(len(items)), key=lambda a: (-weight(items[a]) - 2 * (score[a] - 1), a)):
        if not any(len(sets[a] & sets[b]) >= 1 for b in chosen):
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
            for n in new:
                print("  -", n["title"])
        except Exception as e:
            print("feed failed:", name, e, file=sys.stderr)
    if not got:
        raise ValueError("no headlines dated " + day.isoformat())
    return {"date": day.isoformat(), "topic": "economy", "items": pick(got)}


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
    if data["news"]["date"] != yesterday or data["news"].get("topic") != "economy" or len(data["news"]["items"]) < 2:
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
