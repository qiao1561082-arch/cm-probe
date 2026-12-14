"""回测统计：把「这套规则历史上表现如何」算出来，喂给 AI。

用数组预处理，一次算完所有指标，比逐根重算快得多。
"""
import json
import os
import time

import cmbinance

CACHE = "bt_cache.json"
TTL = 3600


def _ema_arr(vals, n):
    k = 2.0 / (n + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def _rsi_arr(closes, n=14):
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    g = l = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        g += max(d, 0); l += max(-d, 0)
    ag, al = g / n, l / n
    out[n] = 100 - 100 / (1 + ag / al) if al else 100.0
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
        out[i] = 100 - 100 / (1 + ag / al) if al else 100.0
    return out


def _atr_arr(kl, n=14):
    out = [None] * len(kl)
    if len(kl) < n + 1:
        return out
    trs = [None]
    for i in range(1, len(kl)):
        h, l, pc = kl[i]["h"], kl[i]["l"], kl[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    a = sum(trs[1:n + 1]) / n
    out[n] = a
    for i in range(n + 1, len(kl)):
        a = (a * (n - 1) + trs[i]) / n
        out[i] = a
    return out


def prep(kl):
    closes = [x["c"] for x in kl]
    return {
        "closes": closes,
        "e20": _ema_arr(closes, 20),
        "e50": _ema_arr(closes, 50),
        "e200": _ema_arr(closes, 200) if len(closes) >= 200 else [None] * len(closes),
        "rsi": _rsi_arr(closes, 14),
        "atr": _atr_arr(kl, 14),
        "vol": [x["v"] for x in kl],
    }


def trend_at(p, i):
    e20, e50, e200 = p["e20"][i], p["e50"][i], p["e200"][i]
    c = p["closes"][i]
    if e200 and c > e20 > e50 > e200:
        return "多头"
    if e200 and c < e20 < e50 < e200:
        return "空头"
    if c > e50 and e20 > e50:
        return "偏多"
    if c < e50 and e20 < e50:
        return "偏空"
    return "不明"


def swing_at(kl, i, wing=3, look=120):
    lo = max(wing, i - look)
    if i - lo < 2 * wing + 4:
        return "不明"
    hs, ls = [], []
    for j in range(lo + wing, i - wing + 1):
        h, l = kl[j]["h"], kl[j]["l"]
        if all(h >= kl[j + k]["h"] for k in range(-wing, wing + 1) if k and j + k < len(kl)):
            hs.append(h)
        if all(l <= kl[j + k]["l"] for k in range(-wing, wing + 1) if k and j + k < len(kl)):
            ls.append(l)
    if len(hs) < 2 or len(ls) < 2:
        return "不明"
    hu, lu = hs[-1] > hs[-2], ls[-1] > ls[-2]
    return "抬升" if (hu and lu) else ("下移" if (not hu and not lu) else "收敛")


def backtest(kl, direction="short", horizon=48, sl=1.0, tp=2.5, min_gap=48):
    """在 K 线上跑一遍，返回统计"""
    p = prep(kl)
    wins = losses = open_ = 0
    bars_sum = 0
    trades = []
    i = 210
    while i < len(kl) - horizon:
        t = trend_at(p, i)
        if direction == "short":
            hit = ("空头" in t)
        else:
            hit = ("多头" in t)
        if not hit:
            i += 1
            continue
        sw = swing_at(kl, i)
        if sw not in ("下移", "收敛") if direction == "short" else sw not in ("抬升", "收敛"):
            i += 1
            continue
        atr = p["atr"][i]
        if not atr:
            i += 1
            continue
        px = p["closes"][i]
        if direction == "short":
            stop, tgt = px + atr * sl, px - atr * tp
        else:
            stop, tgt = px - atr * sl, px + atr * tp
        res, used = None, 0
        for j in range(i + 1, min(i + 1 + horizon, len(kl))):
            used = j - i
            if direction == "short":
                if kl[j]["h"] >= stop:
                    res = "L"; break
                if kl[j]["l"] <= tgt:
                    res = "W"; break
            else:
                if kl[j]["l"] <= stop:
                    res = "L"; break
                if kl[j]["h"] >= tgt:
                    res = "W"; break
        if res == "W":
            wins += 1; bars_sum += used; trades.append("W")
        elif res == "L":
            losses += 1; bars_sum += used; trades.append("L")
        else:
            open_ += 1; trades.append("O")
        i += min_gap
    done = wins + losses
    wr = wins / done * 100 if done else 0
    rr = tp / sl
    ev = (wr / 100) * rr - (1 - wr / 100) if done else 0
    return {
        "方向": "做空" if direction == "short" else "做多",
        "规则": "趋势%s + 摆动%s + ATR止损%.1f倍 / 止盈%.1f倍" % (
            "空头" if direction == "short" else "多头",
            "下移或收敛" if direction == "short" else "抬升或收敛", sl, tp),
        "样本笔数": done,
        "止盈": wins,
        "止损": losses,
        "胜率%": round(wr, 1),
        "盈亏比": rr,
        "期望R": round(ev, 2),
        "平均持仓h": round(bars_sum / done, 1) if done else 0,
        "未了结": open_,
    }


def summary(symbol, fresh=False):
    """带缓存，避免每次查询都重算"""
    cache = {}
    if os.path.exists(CACHE):
        try:
            cache = json.load(open(CACHE, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cache = {}
    key = symbol.upper()
    hit = cache.get(key)
    if hit and not fresh and time.time() - hit.get("at", 0) < TTL:
        return hit.get("data")

    try:
        kl = cmbinance.klines(symbol, "1h", 1500)
    except Exception as e:  # noqa: BLE001
        return {"错误": str(e)[:60]}
    if len(kl) < 400:
        return {"错误": "数据不足 %d 根" % len(kl)}
    data = {
        "K线根数": len(kl),
        "覆盖天数": round((kl[-1]["t"] - kl[0]["t"]) / 86400000, 1),
        "做空规则": backtest(kl, "short"),
        "做多规则": backtest(kl, "long"),
        "说明": "按 1H 逐根扫描，同规则触发后跟踪 48 小时，看先碰止损还是止盈",
    }
    cache[key] = {"at": time.time(), "data": data}
    try:
        json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    except OSError:
        pass
    return data


if __name__ == "__main__":
    import sys
    for s in (sys.argv[1:] or ["QNT"]):
        d = summary(s, fresh=True)
        print(s, json.dumps(d, ensure_ascii=False)[:400])
