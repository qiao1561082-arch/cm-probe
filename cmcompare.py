"""多币横向对比：同一时刻，谁的资金最强、谁最弱。"""
import time

import cmdata
import cmind

DEFAULT = ["BTC", "ETH", "SOL", "DOGE", "PEPE", "WIF", "SHIB", "BONK"]


def one(sym):
    """轻量采集：只取对比需要的几项，不跑完整分析"""
    r = {"symbol": sym.upper()}
    try:
        t = cmdata.ticker(sym, "swap")
        r["price"] = t["last"]
        r["chg24"] = (t["last"] / t["open24h"] - 1) * 100 if t["open24h"] else 0
    except Exception:  # noqa: BLE001
        return None

    try:
        kl = cmdata.candles(sym, "1H", 120)
        closes = [x["c"] for x in kl]
        a = cmind.atr(kl, 14)
        r["atr_pct"] = a / closes[-1] * 100 if a else None
        r["chg1h"] = (closes[-1] / closes[-2] - 1) * 100 if len(closes) > 1 else 0
        w = kl[-20:]
        hi, lo = max(x["h"] for x in w), min(x["l"] for x in w)
        r["range_pos"] = (closes[-1] - lo) / (hi - lo) * 100 if hi > lo else 50
        v20 = sum(x["v"] for x in kl[-21:-1]) / 20 if len(kl) > 21 else 0
        r["vol_ratio"] = kl[-1]["v"] / v20 if v20 else None
    except Exception:  # noqa: BLE001
        pass

    try:
        tp = cmdata.top_position(sym)
        if tp:
            r["top_pos"] = tp[-1][1]
            vals = [x[1] for x in tp]
            r["top_pos_q"] = cmind.quantile_rank(vals, tp[-1][1])
    except Exception:  # noqa: BLE001
        pass

    try:
        f = cmdata.funding(sym)
        r["funding"] = f["current"]
    except Exception:  # noqa: BLE001
        pass

    try:
        tk = cmdata.taker(sym)
        if tk:
            b = sum(x[2] for x in tk[-6:])
            s_ = sum(x[1] for x in tk[-6:])
            r["taker"] = b / s_ if s_ else None
    except Exception:  # noqa: BLE001
        pass

    return r


def compare(symbols=None, pause=2.0):
    syms = [s.strip().upper() for s in (symbols or DEFAULT) if s.strip()]
    rows = []
    for i, s in enumerate(syms):
        if i:
            time.sleep(pause)
        try:
            r = one(s)
            if r:
                rows.append(r)
        except Exception:  # noqa: BLE001
            pass
    return rows


def rank(rows):
    """按「资金强势度」打分：大户持仓分位 + 主动买卖 + 费率方向"""
    for r in rows:
        sc = 0.0
        q = r.get("top_pos_q")
        if q is not None:
            sc += (q - 50) / 50 * 2      # 分位越高越偏多
        tk = r.get("taker")
        if tk:
            sc += (tk - 1) * 2
        f = r.get("funding")
        if f is not None:
            sc -= f * 2000 if f > 0 else f * -1000   # 多头付费=拥挤=减分
        r["score"] = round(sc, 2)
    return sorted(rows, key=lambda x: -x.get("score", 0))


def render(rows, title="多币对比"):
    L = ["# " + title, ""]
    L.append("| 币 | 价格 | 24h | 量比 | 大户持仓 | 分位 | 主动买卖 | 费率 | 强度 |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        L.append("| %s | %s | %+.1f%% | %s | %s | %s | %s | %s | %+.2f |" % (
            r["symbol"],
            ("%.6g" % r["price"]) if r.get("price") else "-",
            r.get("chg24") or 0,
            ("%.2f" % r["vol_ratio"]) if r.get("vol_ratio") else "-",
            ("%.2f" % r["top_pos"]) if r.get("top_pos") else "-",
            ("%.0f%%" % r["top_pos_q"]) if r.get("top_pos_q") is not None else "-",
            ("%.2f" % r["taker"]) if r.get("taker") else "-",
            ("%.4f%%" % (r["funding"] * 100)) if r.get("funding") is not None else "-",
            r.get("score", 0)))
    L.append("")
    L.append("强度 = 大户持仓分位 + 主动买卖 - 费率拥挤度。越高说明资金越偏多。")
    return "\n".join(L)


if __name__ == "__main__":
    import sys
    syms = sys.argv[1:] or DEFAULT
    rows = rank(compare(syms))
    print(render(rows))
