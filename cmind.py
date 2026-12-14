"""指标与结构计算。纯数组实现，无第三方依赖。"""


# ---------- 基础 ----------
def ema(vals, n):
    if not vals:
        return []
    k = 2.0 / (n + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def sma(vals, n):
    out, s = [], 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= n:
            s -= vals[i - n]
        out.append(s / min(i + 1, n))
    return out


def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    gains, losses = 0.0, 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def macd(closes, fast=12, slow=26, sig=9):
    if len(closes) < slow + sig:
        return None
    ef, es = ema(closes, fast), ema(closes, slow)
    dif = [a - b for a, b in zip(ef, es)]
    dea = ema(dif, sig)
    hist = [(a - b) * 2 for a, b in zip(dif, dea)]
    return {"dif": dif[-1], "dea": dea[-1], "hist": hist[-1],
            "hist_prev": hist[-2] if len(hist) > 1 else 0.0}


def atr(kl, n=14):
    if len(kl) < n + 1:
        return None
    trs = []
    for i in range(1, len(kl)):
        h, l, pc = kl[i]["h"], kl[i]["l"], kl[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    a = sum(trs[:n]) / n
    for x in trs[n:]:
        a = (a * (n - 1) + x) / n
    return a


def boll(closes, n=20, k=2.0):
    if len(closes) < n:
        return None
    mid = sma(closes, n)[-1]
    win = closes[-n:]
    var = sum((x - mid) ** 2 for x in win) / n
    sd = var ** 0.5
    up, lo = mid + k * sd, mid - k * sd
    pos = (closes[-1] - lo) / (up - lo) if up > lo else 0.5
    return {"mid": mid, "up": up, "lo": lo, "pos": pos}


def swings(kl, wing=3):
    """摆动高低点，返回 [(idx, price, 'H'|'L')]"""
    out = []
    for i in range(wing, len(kl) - wing):
        h, l = kl[i]["h"], kl[i]["l"]
        if all(h >= kl[i + j]["h"] for j in range(-wing, wing + 1) if j):
            out.append((i, h, "H"))
        if all(l <= kl[i + j]["l"] for j in range(-wing, wing + 1) if j):
            out.append((i, l, "L"))
    return out


def pct(a, b):
    return (a - b) / b * 100.0 if b else 0.0


def quantile_rank(vals, v):
    if not vals:
        return 50.0
    less = sum(1 for x in vals if x < v)
    return less / len(vals) * 100.0


# ---------- 结构判定 ----------
def trend_of(closes):
    if len(closes) < 60:
        return "数据不足"
    e20, e50 = ema(closes, 20)[-1], ema(closes, 50)[-1]
    e200 = ema(closes, 200)[-1] if len(closes) >= 200 else None
    price = closes[-1]
    if e200 and price > e20 > e50 > e200:
        return "多头排列"
    if e200 and price < e20 < e50 < e200:
        return "空头排列"
    if price > e50 and e20 > e50:
        return "偏多震荡"
    if price < e50 and e20 < e50:
        return "偏空震荡"
    return "方向不明"


def build_signals(snap):
    c1h = snap["c1h"]
    c4h = snap.get("c4h") or []
    c1d = snap.get("c1d") or []
    closes_h = [k["c"] for k in c1h]
    closes_d = [k["c"] for k in c1d] if c1d else closes_h
    sig = []

    t_h = trend_of(closes_h)
    sig.append({"key": "trend_1h", "label": "1H 趋势", "value": t_h})
    if c4h:
        sig.append({"key": "trend_4h", "label": "4H 趋势", "value": trend_of([k["c"] for k in c4h])})
    if c1d:
        sig.append({"key": "trend_1d", "label": "日线趋势", "value": trend_of(closes_d)})

    # 摆动结构 HH/HL/LH/LL
    sw = swings(c1h, 3)
    hs = [s for s in sw if s[2] == "H"][-3:]
    ls = [s for s in sw if s[2] == "L"][-3:]
    if len(hs) >= 2 and len(ls) >= 2:
        h_up = hs[-1][1] > hs[-2][1]
        l_up = ls[-1][1] > ls[-2][1]
        if h_up and l_up:
            st = "HH+HL 抬升"
        elif not h_up and not l_up:
            st = "LH+LL 下移"
        elif h_up and not l_up:
            st = "高点抬升/低点下移 扩张"
        else:
            st = "高点下移/低点抬升 收敛"
        sig.append({"key": "swing", "label": "摆动结构", "value": st})

    # 突破：最近 20 根区间
    win = c1h[-20:] if len(c1h) >= 20 else c1h
    hi20 = max(k["h"] for k in win)
    lo20 = min(k["l"] for k in win)
    price = closes_h[-1]
    if price >= hi20:
        sig.append({"key": "breakout", "label": "区间突破", "value": "上破 20 根高点"})
    elif price <= lo20:
        sig.append({"key": "breakout", "label": "区间突破", "value": "下破 20 根低点"})
    else:
        pos = (price - lo20) / (hi20 - lo20) * 100 if hi20 > lo20 else 50
        sig.append({"key": "range_pos", "label": "区间位置", "value": "%.0f%%（%s）" % (pos, "上沿" if pos > 70 else "下沿" if pos < 30 else "中部")})

    # 量能
    vols = [k["v"] for k in c1h]
    if len(vols) >= 20:
        ma20 = sum(vols[-20:]) / 20
        ratio = vols[-1] / ma20 if ma20 else 1
        sig.append({"key": "volume", "label": "量比", "value": "%.2fx 20均量（%s）" % (ratio, "放量" if ratio > 1.5 else "缩量" if ratio < 0.6 else "常态")})
    return sig


def build_levels(snap):
    c1h = snap["c1h"]
    price = c1h[-1]["c"]
    a = atr(c1h, 14) or price * 0.01
    sw = swings(c1h, 3)
    above = sorted({round(p, 4) for _, p, k in sw if k == "H" and p > price})[:2]
    below = sorted({round(p, 4) for _, p, k in sw if k == "L" and p < price}, reverse=True)[:2]
    lv = []
    for p in below:
        lv.append({"kind": "support", "price": p, "dist_pct": round(pct(p, price), 2)})
    for p in above:
        lv.append({"kind": "resistance", "price": p, "dist_pct": round(pct(p, price), 2)})
    # 整数关
    import math
    exp = math.floor(math.log10(abs(price))) if price else 0
    step = 10 ** (exp - 1) if exp > 0 else 10 ** (exp - 1)
    round_lv = round(price / step) * step if step else price
    lv.append({"kind": "round", "price": round_lv, "dist_pct": round(pct(round_lv, price), 2)})
    # ATR 带
    lv.append({"kind": "atr_band", "price": round(price - 1.5 * a, 4),
               "label": "1.5ATR 下方", "dist_pct": round(-1.5 * a / price * 100, 2)})
    lv.append({"kind": "atr_band", "price": round(price + 1.5 * a, 4),
               "label": "1.5ATR 上方", "dist_pct": round(1.5 * a / price * 100, 2)})
    return lv, a


def build_positioning(snap):
    out = []
    f = snap.get("funding") or {}
    if f:
        cur = f["current"]
        hs = f.get("history") or []
        q = quantile_rank(hs, cur) if hs else 50
        # 正费率 = 多头付钱给空头 = 多头拥挤；负费率反之
        if cur > 0:
            who = "多头付费"
            crowd = "多头极度拥挤" if q > 85 else ("多头付费，程度加重" if q > 60 else "多头付费，程度轻")
            bias = -1 if q > 85 else 0
        elif cur < 0:
            who = "空头付费"
            crowd = "空头极度拥挤" if q < 15 else ("空头付费，程度加重" if q < 40 else "空头付费，程度轻")
            bias = 1 if q < 15 else 0
        else:
            who = "零费率"
            crowd = "多空都不付费"
            bias = 0
        out.append({"key": "funding", "label": "资金费率", "value": round(cur * 100, 5),
                    "unit": "%", "window": "当期",
                    "note": "%s，近21期分位 %.0f%%（%s）" % (who, q, crowd),
                    "q": q, "bias": bias, "sign": 1 if cur > 0 else (-1 if cur < 0 else 0),
                    "sourceTime": snap["fetched_at"]})

    oi = snap.get("oi") or {}
    if oi and oi.get("history"):
        h = oi["history"]
        first = h[0][1]
        last = h[-1][1]
        chg = pct(last, first)
        out.append({"key": "oi", "label": "持仓量", "value": round(chg, 2), "unit": "%",
                    "window": "%dh" % len(h), "note": "当前 %.0f" % oi["oi"],
                    "sourceTime": snap["fetched_at"]})

    ls = snap.get("ls") or []
    if ls:
        cur = ls[-1][1]
        vals = [v for _, v in ls]
        q = quantile_rank(vals, cur)
        who, crowd = _ratio_state(cur, q)
        out.append({"key": "long_short", "label": "多空账户比", "value": round(cur, 3),
                    "unit": "", "window": "%dh" % len(ls),
                    "note": "%s，分位 %.0f%%（%s）" % (who, q, crowd),
                    "q": q, "bias": _ratio_bias(cur, q),
                    "sourceTime": ls[-1][0]})

    # ---- 大户（聪明钱）口径 ----
    top = snap.get("top") or []
    toppos = snap.get("toppos") or []
    retail = ls[-1][1] if ls else None

    if top:
        cur = top[-1][1]
        vals = [v for _, v in top]
        q = quantile_rank(vals, cur)
        who, crowd = _ratio_state(cur, q)
        out.append({"key": "top_ls_account", "label": "大户多空比(账户)", "value": round(cur, 3),
                    "unit": "", "window": "%dh" % len(top),
                    "note": "大户%s，分位 %.0f%%（%s）" % (who, q, crowd),
                    "q": q, "bias": _ratio_bias(cur, q),
                    "sourceTime": top[-1][0]})

    if toppos:
        cur = toppos[-1][1]
        vals = [v for _, v in toppos]
        q = quantile_rank(vals, cur)
        side = "多头" if cur > 1 else "空头"
        out.append({"key": "top_ls_position", "label": "大户持仓多空比", "value": round(cur, 3),
                    "unit": "", "window": "%dh" % len(toppos),
                    "note": "按持仓金额钱在大户%s，分位 %.0f%%（%s）" % (
                        side, q, "该方向极度集中" if (q > 85 if cur > 1 else q < 15) else "集中度正常"),
                    "q": q, "bias": (1 if cur > 1 else -1),
                    "sourceTime": toppos[-1][0]})

    # 散户 vs 大户背离：账户数看情绪，持仓量看真金白银
    if retail and toppos:
        cur = toppos[-1][1]
        div = retail / cur if cur else 0
        if retail > 1.3 and cur < 1.25:
            txt = "散户偏多 / 大户持仓偏空，典型背离，警惕反向"
        elif retail < 0.8 and cur > 1.25:
            txt = "散户偏空 / 大户持仓偏多，可能是底部特征"
        elif div > 1.5:
            txt = "散户一致做多但仓位分散，大户更谨慎"
        elif div < 0.7:
            txt = "大户比散户更激进做多"
        else:
            txt = "散户与大户方向一致，无明显背离"
        out.append({"key": "divergence", "label": "散户-大户背离", "value": round(div, 2),
                    "unit": "x", "window": "当前", "note": txt})

    g = snap.get("gate") or {}
    if g:
        net_liq = g["short_liq_usd"] - g["long_liq_usd"]
        out.append({"key": "liquidation", "label": "1H 爆仓净额", "value": round(net_liq / 1e4, 1),
                    "unit": "万美元", "window": "1H",
                    "note": "空爆 %.0f万 / 多爆 %.0f万（%s）" % (
                        g["short_liq_usd"] / 1e4, g["long_liq_usd"] / 1e4,
                        "空头被挤" if net_liq > 0 else "多头被挤" if net_liq < 0 else "无爆仓")})

    tk = snap.get("taker") or []
    if tk:
        buy = sum(x[2] for x in tk[-12:])
        sell = sum(x[1] for x in tk[-12:])
        r = buy / sell if sell else 0
        out.append({"key": "taker", "label": "主动买卖比(12h)", "value": round(r, 3),
                    "unit": "", "window": "12h",
                    "note": "买 %.0fM / 卖 %.0fM（%s）" % (buy / 1e6, sell / 1e6,
                                                        "买盘主导" if r > 1.1 else "卖盘主导" if r < 0.9 else "均衡"),
                    "sourceTime": tk[-1][0]})
    return out


def build_momentum(snap):
    c1h = snap["c1h"]
    closes = [k["c"] for k in c1h]
    price = closes[-1]
    out = []

    r = rsi(closes, 14)
    if r is not None:
        out.append({"key": "rsi", "label": "RSI(14)", "value": round(r, 1),
                    "note": "超买" if r > 70 else "超卖" if r < 30 else "中性"})

    m = macd(closes)
    if m:
        h, hp = m["hist"], m["hist_prev"]
        if h > 0 and hp <= 0:
            note = "零轴翻红"
        elif h < 0 and hp >= 0:
            note = "零轴翻绿"
        elif h > 0:
            note = "红柱扩张" if h > hp else "红柱收窄"
        else:
            note = "绿柱收窄" if h > hp else "绿柱扩张"
        out.append({"key": "macd", "label": "MACD 柱", "value": round(h, 2), "note": note})

    a = atr(c1h, 14)
    if a:
        out.append({"key": "atr", "label": "ATR(14)", "value": round(a, 2),
                    "note": "波动率 %.2f%%" % (a / price * 100)})

    b = boll(closes)
    if b:
        out.append({"key": "boll", "label": "布林位置", "value": round(b["pos"] * 100, 1),
                    "unit": "%", "note": "上轨 %.1f / 下轨 %.1f" % (b["up"], b["lo"])})

    t = snap.get("ticker") or {}
    if t:
        out.append({"key": "chg24", "label": "24h 涨跌", "value": round(pct(t["last"], t["open24h"]), 2),
                    "unit": "%", "window": "24h"})
    return out


def stance_of(signals, momentum):
    score = 0
    for s in signals:
        v = s["value"]
        if v in ("多头排列", "HH+HL 抬升", "上破 20 根高点"):
            score += 1
        elif v in ("空头排列", "LH+LL 下移", "下破 20 根低点"):
            score -= 1
    for m in momentum:
        if m["key"] == "rsi":
            if m["value"] > 70:
                score -= 0.5
            elif m["value"] < 30:
                score += 0.5
        if m["key"] == "macd":
            score += 0.5 if m["value"] > 0 else -0.5
    if score >= 1.5:
        return "偏多", score
    if score <= -1.5:
        return "偏空", score
    return "中性", score



def _ratio_state(cur, q):
    """比值>1 多头人多。分位只说明拥挤程度，不说明方向。"""
    if cur > 1.05:
        who = "多头人数占优"
        crowd = "多头拥挤" if q > 85 else ("多头占优但拥挤度低" if q < 20 else "多空偏多")
    elif cur < 0.95:
        who = "空头人数占优"
        crowd = "空头拥挤" if q < 15 else ("空头占优但拥挤度低" if q > 80 else "多空偏空")
    else:
        who = "多空人数接近"
        crowd = "均衡"
    return who, crowd


def _ratio_bias(cur, q):
    """给资金方向打分：拥挤的反向风险要计入"""
    if cur > 1.05:
        if q > 85:
            return -0.5      # 多头太挤，随时被砸
        return 0.3 if q < 20 else 0.0
    if cur < 0.95:
        if q < 15:
            return 0.5       # 空头太挤，容易被挤爆
        return -0.3 if q > 80 else 0.0
    return 0.0

# ---------- 资金流方向 ----------
def build_flow(positioning):
    """把持仓与资金各项折算成一个方向分。+ 偏多 / - 偏空"""
    m = {p["key"]: p for p in positioning}
    score = 0.0
    why = []

    tp = m.get("top_ls_position")
    if tp:
        v = tp["value"]
        if v >= 1.3:
            score += 1.0
            why.append("大户持仓 %.2f 偏多" % v)
        elif v <= 0.77:
            score -= 1.0
            why.append("大户持仓 %.2f 偏空" % v)

    ta = m.get("top_ls_account")
    if ta and ta.get("bias"):
        score += ta["bias"]
        why.append("大户账户比 %.2f（%s）" % (ta["value"], ta["note"]))

    lr = m.get("long_short")
    if lr and lr.get("bias"):
        score += lr["bias"] * 0.6
        why.append("全市场账户比 %.2f（%s）" % (lr["value"], lr["note"]))

    f = m.get("funding")
    if f and f.get("q") is not None:
        q = f["q"]
        sign = f.get("sign", 0)
        if sign > 0:
            if q > 85:
                score -= 0.5
                why.append("多头付费且处高位（多头拥挤，易被砸）")
            elif q < 15:
                why.append("多头付费但处低位（拥挤度已消化）")
        elif sign < 0:
            if q < 15:
                score += 0.5
                why.append("空头付费且处低位（空头拥挤，易被挤）")
            elif q > 85:
                why.append("空头付费但处高位（拥挤度已消化）")
        else:
            why.append("资金费率接近零，多空都不付钱")

    t = m.get("taker")
    if t:
        v = t["value"]
        if v >= 1.1:
            score += 0.3
            why.append("主动买盘占优 %.2f" % v)
        elif v <= 0.9:
            score -= 0.3
            why.append("主动卖盘占优 %.2f" % v)

    li = m.get("liquidation")
    if li:
        v = li["value"]
        if v > 50:
            score += 0.2
            why.append("空头被挤爆 %.0f 万美元" % v)
        elif v < -50:
            score -= 0.2
            why.append("多头被挤爆 %.0f 万美元" % abs(v))

    if score >= 1.0:
        stance = "偏多"
    elif score <= -1.0:
        stance = "偏空"
    else:
        stance = "中性"
    return {"stance": stance, "score": round(score, 2), "why": why}


# ---------- 结构与资金打架 ----------
CONFLICT_TYPE = {
    ("偏空", "偏多"): "structure_bear_flow_bull",
    ("偏多", "偏空"): "structure_bull_flow_bear",
    ("偏空", "中性"): "weak_bear",
    ("偏多", "中性"): "weak_bull",
    ("中性", "偏多"): "flow_only_bull",
    ("中性", "偏空"): "flow_only_bear",
    ("中性", "中性"): "flat",
}


def detect_conflict(structure, flow, positioning, cycle=None):
    m = {p["key"]: p for p in positioning}
    kind = CONFLICT_TYPE.get((structure, flow["stance"]), "weak")

    # 拥挤度：资金费率和账户比都极端时，反向风险高
    fd = m.get("funding") or {}
    fq, fs = fd.get("q"), fd.get("sign", 0)
    crowd = None
    if fq is not None and fs:
        if fs > 0 and fq > 92:
            crowd = "多头极度拥挤"
        elif fs < 0 and fq < 8:
            crowd = "空头极度拥挤"

    res = {
        "cycle": cycle,
        "structure": structure,
        "flow": flow["stance"],
        "flowScore": flow["score"],
        "flowWhy": flow["why"],
        "has": kind in ("structure_bear_flow_bull", "structure_bull_flow_bear"),
        "type": kind,
        "crowd": crowd,
        "positionScale": 1.0,
        "stopTighten": 1.0,
        "targetScale": 1.0,
        "verdict": "",
        "wait": "",
    }

    if kind == "structure_bear_flow_bull":
        res["verdict"] = "结构偏空，但大户在接。这位置不追空。"
        res["wait"] = "等两种确认之一：① 价格站回结构位上方、大户没跑 → 转多；② 价格破前低而大户仍在加 → 大户被套，空头更确定。"
        res["positionScale"] = 0.5
        res["stopTighten"] = 0.7
        res["targetScale"] = 0.8
    elif kind == "structure_bull_flow_bear":
        res["verdict"] = "结构偏多，但资金在撤。这位置不追多。"
        res["wait"] = "等回踩到支撑不破、且大户持仓回升再考虑；若大户持续减仓，结构多也只是诱多。"
        res["positionScale"] = 0.5
        res["stopTighten"] = 0.7
        res["targetScale"] = 0.8
    elif kind == "weak_bear":
        res["verdict"] = "结构偏空，资金未给出反向证据，可顺结构做空，但资金不配合说明空间有限。"
        res["positionScale"] = 0.8
    elif kind == "weak_bull":
        res["verdict"] = "结构偏多，资金未给出反向证据，可顺结构做多，但资金不配合说明空间有限。"
        res["positionScale"] = 0.8
    elif kind == "flow_only_bull":
        res["verdict"] = "结构不明，但资金偏多。适合等结构确认后再动，现在只是观察窗口。"
        res["positionScale"] = 0.4
    elif kind == "flow_only_bear":
        res["verdict"] = "结构不明，但资金偏空。适合等结构确认后再动，现在只是观察窗口。"
        res["positionScale"] = 0.4
    else:
        res["verdict"] = "结构与资金都没给出方向，观望。"

    if cycle and cycle.get("conflict"):
        res["verdict"] += " 但 1H 与 4H 相反，这只是反弹/回调，别当反转做。"
        res["positionScale"] = min(res["positionScale"], 0.4)

    if crowd == "空头极度拥挤":
        res["verdict"] += " 另外空头极度拥挤，一旦反抽容易踩踏。"
    elif crowd == "多头极度拥挤":
        res["verdict"] += " 另外多头极度拥挤，一旦回落容易连环爆。"
    return res


def cycle_alignment(signals):
    """大周期定方向，小周期找入场。
    4H/日线同向 = 顺风；1H 与其相反 = 只是反弹/回调，别当反转做。"""
    m = {x["key"]: x["value"] for x in signals}
    d = m.get("trend_1d", "")
    h4 = m.get("trend_4h", "")
    h1 = m.get("trend_1h", "")

    def dir_of(t):
        if "空头" in t:
            return -1
        if "多头" in t:
            return 1
        if "偏空" in t:
            return -1
        if "偏多" in t:
            return 1
        return 0

    big = dir_of(h4)
    if dir_of(d) == big and big != 0:
        base = "4H 与日线同向" + ("偏空" if big < 0 else "偏多")
        strong = True
    elif big != 0:
        base = "4H" + ("偏空" if big < 0 else "偏多") + "，日线未确认"
        strong = False
    else:
        base = "4H 方向不明"
        strong = False

    small = dir_of(h1)
    if big != 0 and small != 0 and small != big:
        note = "1H 与 4H 相反，属于反弹/回调级别，不能当反转做"
        conflict = True
    elif big != 0 and small == big:
        note = "1H 与 4H 同向，多周期共振"
        conflict = False
    else:
        note = "1H 方向不明，等它表态"
        conflict = False

    return {
        "base": base, "strong": strong, "conflict": conflict,
        "note": note, "big": big, "small": small,
        "text": "%s；%s" % (base, note),
    }
