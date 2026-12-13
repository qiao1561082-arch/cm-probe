"""币安数据层。币安是第一大所，数据更权威。

能不能用取决于出口 IP 所在地区——币安对美国、新加坡等地返回 451。
"""
import json
import urllib.error
import urllib.request

FAPI = "https://fapi.binance.com"

# 币安对小价格币用 1000 前缀（PEPE -> 1000PEPE）
_MULT = {"PEPE": "1000PEPE", "SHIB": "1000SHIB", "FLOKI": "1000FLOKI",
         "BONK": "1000BONK", "LUNC": "1000LUNC", "XEC": "1000XEC",
         "SATS": "1000SATS", "RATS": "1000RATS"}
_SYM_CACHE = {}


def resolve(sym):
    """把用户输入的币名换成币安实际合约符号"""
    u = str(sym).upper()
    if u in _SYM_CACHE:
        return _SYM_CACHE[u]
    for cand in (u, _MULT.get(u), "1000" + u):
        if not cand:
            continue
        try:
            _get("%s/fapi/v1/ticker/24hr?symbol=%sUSDT" % (FAPI, cand),
                 timeout=10, retries=1)
            _SYM_CACHE[u] = cand
            return cand
        except Exception:  # noqa: BLE001
            continue
    _SYM_CACHE[u] = u
    return u
UA = "Mozilla/5.0 (Linux; Android 14) cm/0.1"


def _get(url, timeout=20, retries=3):
    import time
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 451:
                raise
            if e.code == 418:          # 币安临时封禁，冷却后重试
                time.sleep(20 * (i + 1)); continue
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(2.0 * (i + 1)); continue
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    raise last


def reachable():
    """返回 (能否用, 说明)"""
    try:
        _get(FAPI + "/fapi/v1/ping", timeout=8, retries=2)
        return True, "ok"
    except urllib.error.HTTPError as e:
        if e.code == 451:
            return False, "当前出口 IP 的地区被币安限制（451）"
        return False, "HTTP %s" % e.code
    except Exception as e:  # noqa: BLE001
        return False, "连不上：%s" % str(e)[:60]


def klines(sym, interval="1h", limit=300):
    rows = _get("%s/fapi/v1/klines?symbol=%sUSDT&interval=%s&limit=%d"
                % (FAPI, resolve(sym), interval, min(limit, 1500)))
    return [{"t": int(r[0]), "o": float(r[1]), "h": float(r[2]),
             "l": float(r[3]), "c": float(r[4]), "v": float(r[5])} for r in rows]


def ticker(sym):
    d = _get("%s/fapi/v1/ticker/24hr?symbol=%sUSDT" % (FAPI, resolve(sym)))
    return {"last": float(d["lastPrice"]), "open24h": float(d["openPrice"]),
            "high24h": float(d["highPrice"]), "low24h": float(d["lowPrice"]),
            "vol24h": float(d["volume"]), "ts": int(d["closeTime"])}


def funding(sym):
    d = _get("%s/fapi/v1/premiumIndex?symbol=%sUSDT" % (FAPI, resolve(sym)))
    hist = _get("%s/fapi/v1/fundingRate?symbol=%sUSDT&limit=21" % (FAPI, resolve(sym)))
    return {"current": float(d["lastFundingRate"]),
            "next": int(d.get("nextFundingTime") or 0),
            "history": [float(x["fundingRate"]) for x in hist]}


def open_interest(sym):
    d = _get("%s/fapi/v1/openInterest?symbol=%sUSDT" % (FAPI, resolve(sym)))
    hist = []
    try:
        rows = _get("%s/futures/data/openInterestHist?symbol=%sUSDT&period=1h&limit=48"
                    % (FAPI, resolve(sym)))
        hist = [(int(r["timestamp"]), float(r["sumOpenInterest"])) for r in rows]
    except Exception:  # noqa: BLE001
        pass
    return {"oi": float(d["openInterest"]), "oi_ccy": 0,
            "ts": int(d["time"]), "history": hist}


def top_ratio(sym, kind="topLongShortPositionRatio", period="1h", limit=100):
    rows = _get("%s/futures/data/%s?symbol=%sUSDT&period=%s&limit=%d"
                % (FAPI, kind, resolve(sym), period, limit))
    return [(int(r["timestamp"]), float(r["longShortRatio"])) for r in rows]


def taker(sym, period="1h", limit=48):
    rows = _get("%s/futures/data/takerlongshortRatio?symbol=%sUSDT&period=%s&limit=%d"
                % (FAPI, resolve(sym), period, limit))
    out = []
    for r in rows:
        b, s = float(r["buyVol"]), float(r["sellVol"])
        out.append((int(r["timestamp"]), s, b))
    return out


def full_snapshot(sym):
    snap = {"symbol": resolve(sym), "gaps": [], "source": "binance",
            "market": "swap", "market_label": "币安永续"}
    import time
    snap["fetched_at"] = int(time.time() * 1000)
    steps = [
        ("ticker", lambda: ticker(sym)),
        ("c1h", lambda: klines(sym, "1h", 500)),
        ("c4h", lambda: klines(sym, "4h", 300)),
        ("c1d", lambda: klines(sym, "1d", 500)),
        ("funding", lambda: funding(sym)),
        ("oi", lambda: open_interest(sym)),
        ("ls", lambda: top_ratio(sym, "globalLongShortAccountRatio", limit=72)),
        ("top", lambda: top_ratio(sym, "topLongShortAccountRatio", limit=100)),
        ("toppos", lambda: top_ratio(sym, "topLongShortPositionRatio", limit=100)),
        ("taker", lambda: taker(sym)),
    ]
    for k, fn in steps:
        try:
            snap[k] = fn()
        except Exception as e:  # noqa: BLE001
            if getattr(e, "code", None) == 451:
                raise
            snap["gaps"].append("%s 失败：%s" % (k, str(e)[:60]))
    return snap
