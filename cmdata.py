"""数据层：OKX 主力 + 币安 vision 备源 + DexScreener 链上。

所有接口均无需 key。返回统一 dict，供 cmind 计算指标。
"""
import json
import os
import time
import urllib.request
import urllib.error
import urllib.parse

UA = "Mozilla/5.0 (Linux; Android 14) cm-lite/0.1"
OKX = "https://www.okx.com/api/v5"
BIN = "https://data-api.binance.vision"
DEX = "https://api.dexscreener.com"


def _get(url, timeout=25, retries=4):
    """带退避重试：限流(429)和 5xx 会等一下再试。"""
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(1.8 * (i + 1))
                continue
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    raise last


def _okx(path, gap=0.12):
    time.sleep(gap)
    d = _get(OKX + path)
    if d.get("code") != "0":
        raise RuntimeError("okx %s -> %s" % (path, d.get("msg") or d))
    return d.get("data") or []


def swap(sym):
    return "%s-USDT-SWAP" % sym.upper()


def spot(sym):
    return "%s-USDT" % sym.upper()


def candles(sym, bar="1H", limit=300, market="swap"):
    """K线，正序返回。OKX 原始字段 [ts,o,h,l,c,vol,volCcy,volCcyQuote,confirm]"""
    inst = swap(sym) if market == "swap" else spot(sym)
    rows = _okx("/market/candles?instId=%s&bar=%s&limit=%d" % (inst, bar, limit))
    out = []
    for r in reversed(rows):
        out.append({
            "t": int(r[0]),
            "o": float(r[1]), "h": float(r[2]),
            "l": float(r[3]), "c": float(r[4]),
            "v": float(r[5]),
        })
    return out


def ticker(sym, market="swap"):
    inst = swap(sym) if market == "swap" else spot(sym)
    d = _okx("/market/ticker?instId=%s" % inst)[0]
    return {
        "last": float(d["last"]),
        "open24h": float(d["open24h"]),
        "high24h": float(d["high24h"]),
        "low24h": float(d["low24h"]),
        "vol24h": float(d["vol24h"]),
        "ts": int(d["ts"]),
    }


def funding(sym):
    d = _okx("/public/funding-rate?instId=%s" % swap(sym))[0]
    hist = _okx("/public/funding-rate-history?instId=%s&limit=21" % swap(sym))
    return {
        "current": float(d["fundingRate"]),
        "next": int(d.get("nextFundingTime") or 0),
        "history": [float(x["fundingRate"]) for x in hist],
    }


def open_interest(sym):
    cur = _okx("/public/open-interest?instType=SWAP&instId=%s" % swap(sym))[0]
    hist = _okx("/rubik/stat/contracts/open-interest-volume?ccy=%s&period=1H" % sym.upper())
    return {
        "oi": float(cur["oi"]),
        "oi_ccy": float(cur.get("oiCcy") or 0),
        "ts": int(cur["ts"]),
        "history": [(int(x[0]), float(x[1])) for x in reversed(hist[-48:])],
    }


def long_short(sym):
    rows = _okx("/rubik/stat/contracts/long-short-account-ratio?ccy=%s&period=1H" % sym.upper())
    vals = [(int(r[0]), float(r[1])) for r in reversed(rows[-72:])]
    return vals


def taker(sym):
    rows = _okx("/rubik/stat/taker-volume?ccy=%s&instType=CONTRACTS&period=1H" % sym.upper())
    out = []
    for r in reversed(rows[-48:]):
        out.append((int(r[0]), float(r[1]), float(r[2])))  # ts, sell, buy
    return out


def dex_search(q, limit=5):
    d = _get("%s/latest/dex/search?q=%s" % (DEX, urllib.parse.quote(q)))
    pairs = (d.get("pairs") or [])[:limit]
    out = []
    for p in pairs:
        out.append({
            "name": p.get("baseToken", {}).get("symbol"),
            "chain": p.get("chainId"),
            "dex": p.get("dexId"),
            "price": _f(p.get("priceUsd")),
            "liq": _f((p.get("liquidity") or {}).get("usd")),
            "fdv": _f(p.get("fdv")),
            "mcap": _f(p.get("marketCap")),
            "vol24": _f((p.get("volume") or {}).get("h24")),
            "chg24": _f((p.get("priceChange") or {}).get("h24")),
            "chg1": _f((p.get("priceChange") or {}).get("h1")),
            "buys": (p.get("txns") or {}).get("h24", {}).get("buys"),
            "sells": (p.get("txns") or {}).get("h24", {}).get("sells"),
            "url": p.get("url"),
        })
    return out




def top_trader(sym):
    """大户（top trader）多空账户比 —— 这就是常说的聪明钱口径"""
    rows = _okx("/rubik/stat/contracts/long-short-account-ratio-contract-top-trader"
                "?instId=%s&period=1H" % swap(sym))
    return [(int(r[0]), float(r[1])) for r in reversed(rows)]


def top_position(sym):
    """大户持仓量多空比"""
    rows = _okx("/rubik/stat/contracts/long-short-account-ratio-contract"
                "?instId=%s&period=1H" % swap(sym))
    return [(int(r[0]), float(r[1])) for r in reversed(rows)]


def gate_stats(sym, limit=24):
    """Gate 合约统计：大户持仓、爆仓、OI"""
    d = _get("https://api.gateio.ws/api/v4/futures/usdt/contract_stats"
             "?contract=%s_USDT&interval=1h&limit=%d" % (sym.upper(), limit))
    if not d:
        raise RuntimeError("gate empty")
    last = d[-1]
    return {
        "top_lsr_size": float(last.get("top_lsr_size") or 0),
        "top_lsr_account": float(last.get("top_lsr_account") or 0),
        "top_long_size": float(last.get("top_long_size") or 0),
        "top_short_size": float(last.get("top_short_size") or 0),
        "oi_usd": float(last.get("open_interest_usd") or 0),
        "long_liq_usd": float(last.get("long_liq_usd") or 0),
        "short_liq_usd": float(last.get("short_liq_usd") or 0),
        "legal": last.get("last_funding_rate"),
    }


def _f2(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0

def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def probe_market(sym):
    """先看这个币有没有永续，没有就退到现货。"""
    try:
        ticker(sym, "swap")
        return "swap"
    except Exception:  # noqa: BLE001
        pass
    try:
        ticker(sym, "spot")
        return "spot"
    except Exception:  # noqa: BLE001
        return None


# 扫描和采集必须同源，否则同名币在两个所价格不同会串台（踩过这个坑）。
# 云端只能用 OKX，本地保持一致，迁移时行为不变。
PREFER_BINANCE = os.environ.get("CM_SOURCE", "okx").lower() == "binance"


def full_snapshot(sym):
    """拉一个标的的全套数据。默认 OKX（与扫描同源），可用环境变量切回币安。"""
    if PREFER_BINANCE:
        try:
            import cmbinance
            ok, why = cmbinance.reachable()
            if not ok:
                # 临时封禁等一会儿再试一次，别急着换源
                time.sleep(15)
                ok, why = cmbinance.reachable()
            if ok:
                snap = cmbinance.full_snapshot(sym)
                try:
                    snap["gate"] = gate_stats(sym)
                except Exception:  # noqa: BLE001
                    pass
                snap["source_note"] = "币安永续"
                return snap
        except Exception:  # noqa: BLE001
            pass

    snap = {"symbol": sym.upper(), "gaps": [],
            "fetched_at": int(time.time() * 1000), "source": "okx"}
    snap["gaps"].append("币安暂时不可用，本份数据来自 OKX，"
                        "同名币在两个所的价格可能不同，请以币安报价为准")
    mk = probe_market(sym)
    if not mk:
        raise RuntimeError("这个币在交易所既没有永续合约、也没有现货交易对")
    snap["market"] = mk
    snap["market_label"] = "OKX 永续" if mk == "swap" else "OKX 现货"

    steps = [
        ("ticker", lambda: ticker(sym, mk)),
        ("c1h", lambda: candles(sym, "1H", 300, mk)),
        ("c4h", lambda: candles(sym, "4H", 200, mk)),
        ("c1d", lambda: candles(sym, "1D", 200, mk)),
    ]
    if mk == "swap":
        steps += [
            ("funding", lambda: funding(sym)),
            ("oi", lambda: open_interest(sym)),
            ("ls", lambda: long_short(sym)),
            ("taker", lambda: taker(sym)),
            ("top", lambda: top_trader(sym)),
            ("toppos", lambda: top_position(sym)),
            ("gate", lambda: gate_stats(sym)),
        ]
    else:
        snap["gaps"].append("这个币没有永续合约，资金费率、持仓量、大户多空比都没有，只用价格和成交量判断")
    for k, fn in steps:
        try:
            snap[k] = fn()
        except Exception:  # noqa: BLE001
            time.sleep(2.0)
            try:
                snap[k] = fn()          # 网络抖动，二次尝试
            except Exception as e:      # noqa: BLE001
                snap["gaps"].append("%s 获取失败：%s" % (k, str(e)[:70]))
    return snap


def hist_candles(sym, bar="1H", days=365, market="swap", pause=0.12):
    """翻页拉取历史K线，最多往前 days 天。返回正序列表。"""
    inst = swap(sym) if market == "swap" else spot(sym)
    now = int(time.time() * 1000)
    start = now - days * 86400 * 1000
    out = []
    cursor = now
    seen = set()
    for _ in range(200):  # 最多 200 页，够一年 1H
        try:
            rows = _okx("/market/history-candles?instId=%s&bar=%s&limit=300&after=%d"
                        % (inst, bar, cursor))
        except Exception:  # noqa: BLE001
            time.sleep(1.0)
            continue
        if not rows:
            break
        added = 0
        for r in rows:
            ts = int(r[0])
            if ts in seen or ts < start:
                continue
            seen.add(ts)
            out.append({"t": ts, "o": float(r[1]), "h": float(r[2]),
                        "l": float(r[3]), "c": float(r[4]), "v": float(r[5])})
            added += 1
        cursor = min(int(r[0]) for r in rows)
        if cursor <= start or added == 0:
            break
        time.sleep(pause)
    out.sort(key=lambda x: x["t"])
    return out
