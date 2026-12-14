"""新闻面：拉几个免费源，按币种匹配，喂给 AI 一段「最近出什么事了」。"""
import json
import re
import sqlite3
import time
import urllib.request

DB = "cm.db"
UA = "Mozilla/5.0 (Linux; Android 14) cm/0.1"

SOURCES = [
    ("CoinTelegraph", "https://cointelegraph.com/rss"),
    ("Decrypt", "https://decrypt.co/feed"),
    ("PANews", "https://www.panewslab.com/rss"),
]

# 币种别名（用于匹配标题）
ALIAS = {
    "BTC": ["btc", "bitcoin", "比特币", "大饼"],
    "ETH": ["eth", "ethereum", "以太坊", "以太"],
    "SOL": ["sol", "solana", "索拉纳"],
    "BNB": ["bnb", "binance coin", "币安币"],
    "XRP": ["xrp", "ripple", "瑞波"],
    "DOGE": ["doge", "dogecoin", "狗狗币"],
    "PEPE": ["pepe", "佩佩"],
    "WIF": ["wif", "dogwifhat"],
    "SHIB": ["shib", "shiba"],
    "BONK": ["bonk"],
    "ADA": ["ada", "cardano"],
    "AVAX": ["avax", "avalanche"],
    "LINK": ["link", "chainlink"],
    "UNI": ["uni", "uniswap"],
    "DOT": ["dot", "polkadot"],
    "LTC": ["ltc", "litecoin"],
    "TRX": ["trx", "tron", "波场"],
    "SUI": ["sui"],
    "APT": ["apt", "aptos"],
    "ARB": ["arb", "arbitrum"],
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS news (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  source  TEXT,
  title   TEXT,
  link    TEXT,
  ts      INTEGER,
  fetched INTEGER,
  UNIQUE(link)
);
CREATE INDEX IF NOT EXISTS idx_news_ts ON news(ts);
"""


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _parse_rss(xml, source):
    out = []
    for m in re.finditer(r"<item>(.*?)</item>", xml, re.S):
        it = m.group(1)
        t = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", it, re.S)
        l = re.search(r"<link>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</link>", it, re.S)
        d = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
        if not t:
            continue
        title = re.sub(r"<[^>]+>", "", t.group(1)).strip()
        link = (l.group(1).strip() if l else "")[:300]
        ts = 0
        if d:
            try:
                ts = int(time.mktime(time.strptime(d.group(1)[:25].strip(),
                                                   "%a, %d %b %Y %H:%M:%S"))) * 1000
            except Exception:  # noqa: BLE001
                ts = int(time.time() * 1000)
        out.append({"source": source, "title": title, "link": link,
                    "ts": ts or int(time.time() * 1000)})
    return out


def fetch_all():
    with sqlite3.connect(DB, timeout=20) as c:
        c.executescript(SCHEMA)
    got = 0
    for name, url in SOURCES:
        try:
            xml = _get(url)
            items = _parse_rss(xml, name)
        except Exception as e:  # noqa: BLE001
            print("  [news]", name, "失败", str(e)[:50])
            continue
        with sqlite3.connect(DB, timeout=20) as c:
            for it in items[:60]:
                try:
                    c.execute("INSERT OR IGNORE INTO news(source,title,link,ts,fetched)"
                              " VALUES(?,?,?,?,?)",
                              (it["source"], it["title"], it["link"], it["ts"],
                               int(time.time() * 1000)))
                    got += 1
                except Exception:  # noqa: BLE001
                    pass
        print("  [news]", name, len(items), "条")
    return got


def match(symbol, hours=24, limit=6):
    """找和这个币相关的新闻"""
    sym = symbol.upper().replace("1000", "", 1)
    keys = ALIAS.get(sym, [sym.lower()])
    since = int((time.time() - hours * 3600) * 1000)
    with sqlite3.connect(DB, timeout=15) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute("SELECT * FROM news WHERE ts>=? ORDER BY ts DESC LIMIT 400",
                         (since,)).fetchall()
    hits = []
    for r in rows:
        low = r["title"].lower()
        for k in keys:
            if len(k) <= 3:
                pat = r"\b" + re.escape(k) + r"\b"
                if re.search(pat, low):
                    hits.append(dict(r))
                    break
            elif k in low:
                hits.append(dict(r))
                break
    return hits[:limit]


def market_news(hours=6, limit=8):
    """大盘新闻（没匹配到具体币时用）"""
    since = int((time.time() - hours * 3600) * 1000)
    with sqlite3.connect(DB, timeout=15) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute("SELECT * FROM news WHERE ts>=? ORDER BY ts DESC LIMIT ?",
                         (since, limit)).fetchall()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    n = fetch_all()
    print("入库", n)
    for s in ("BTC", "SOL", "PEPE"):
        m = match(s)
        print("\n%s 相关 %d 条:" % (s, len(m)))
        for x in m[:3]:
            print("   ", x["title"][:70])
