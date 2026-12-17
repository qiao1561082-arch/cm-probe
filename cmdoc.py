"""把指标装配成 answer-document（严格对齐逆向出的协议），并渲染离线研报。"""
import time

import cmind as I

import os as _os
import time as _time
_os.environ["TZ"] = "Asia/Shanghai"
try:
    _time.tzset()
except Exception:
    pass


VER = "answer-document-v1"

# 参数来自 20 币 × 62 天 × 30 组合的扫描（cmscan.py）
# 做空最优 SL0.8 / TP3.0，期望 +0.436R（397 笔）
# 做多全负，-0.61R 起，当前市况不支持
SL_ATR = 0.8          # 做空用
TP_ATR = 3.0
LONG_SL_ATR = 0.8     # 做多单独一套：1H 回测里做多全负，这是最好那组
LONG_TP_ATR = 1.5
PARAM_NOTE = "止损 %.1f×ATR / 止盈 %.1f×ATR（20币62天回测最优，期望+0.44R）" % (SL_ATR, TP_ATR)
PARAM_NOTE_LONG = "做多历史期望为负（-0.61R），此计划仅供参考"


def _fmt_num(v, unit=""):
    if v is None:
        return "-"
    if abs(v) >= 1000:
        s = "{:,.2f}".format(v)
    elif abs(v) >= 1:
        s = "{:.2f}".format(v)
    else:
        s = "{:.6f}".format(v)
    return s + unit


def build_plan(snap, stance, levels, atr_v, adj=None):
    adj = adj or {}
    conflict_scale = round(adj.get("positionScale", 1.0), 2)
    c1h = snap["c1h"]
    price = c1h[-1]["c"]
    inst = snap["symbol"] + "USDT"
    sup = [l["price"] for l in levels if l["kind"] == "support"]
    res = [l["price"] for l in levels if l["kind"] == "resistance"]
    sup = sorted(sup, reverse=True)
    res = sorted(res)

    if stance == "中性" or atr_v is None:
        return []

    if stance == "偏多":
        entry_high = price
        entry_low = max(sup[0], price - 1.0 * atr_v) if sup else price - 1.0 * atr_v
        min_w = 0.35 * atr_v
        if entry_high - entry_low < min_w:
            entry_low = entry_high - min_w
        stop = entry_low - LONG_SL_ATR * atr_v * adj.get("stopTighten", 1.0)
        mid = (entry_low + entry_high) / 2
        tp = entry_high + LONG_TP_ATR * atr_v
        for r in res:
            if r - mid >= 1.8 * atr_v:
                tp = r
                break
        direction = "long"
    else:
        entry_low = price
        entry_high = min(res[0], price + 1.0 * atr_v) if res else price + 1.0 * atr_v
        min_w = 0.35 * atr_v
        if entry_high - entry_low < min_w:
            entry_high = entry_low + min_w
        stop = entry_high + SL_ATR * atr_v * adj.get("stopTighten", 1.0)
        mid = (entry_low + entry_high) / 2
        tp = entry_low - TP_ATR * atr_v
        for r in sup:
            if mid - r >= 1.8 * atr_v:
                tp = r
                break
        direction = "short"

    mid2 = (entry_low + entry_high) / 2
    tp = mid2 + (tp - mid2) * adj.get("targetScale", 1.0)
    risk = abs(mid2 - stop)
    reward = abs(tp - mid2)
    rr = reward / risk if risk else 0

    flag = None
    if rr < 1.2:
        flag = "盈亏比 %.2f 偏低，仅作结构参考，不建议执行" % rr
    return [{
        "instrumentId": inst,
        "direction": direction,
        "interval": "1H",
        "flag": flag,
        "entryLow": round(entry_low, 4),
        "entryHigh": round(entry_high, 4),
        "stopLossPrice": round(stop, 4),
        "takeProfitPrice": round(tp, 4),
        "riskReward": round(rr, 2),
        "stopDistPct": round(abs(mid2 - stop) / mid2 * 100, 2),
        "leverageLoss": {str(k): round(abs(mid2 - stop) / mid2 * 100 * k, 1)
                         for k in (5, 10, 20)},
        "paramNote": PARAM_NOTE_LONG if direction == "long" else PARAM_NOTE,
        "positionScale": conflict_scale,
        "withdrawn": None,
    }]


def build_document(snap, ai=True):
    sym = snap["symbol"]
    c1h = snap["c1h"]
    price = c1h[-1]["c"]
    signals = I.build_signals(snap)
    levels, atr_v = I.build_levels(snap)
    positioning = I.build_positioning(snap)
    momentum = I.build_momentum(snap)
    stance, score = I.stance_of(signals, momentum)
    flow = I.build_flow(positioning)
    cycle = I.cycle_alignment(signals)
    conflict = I.detect_conflict(stance, flow, positioning, cycle)
    plans = build_plan(snap, stance, levels, atr_v, conflict)

    t = snap.get("ticker") or {}
    as_of = time.strftime("%Y-%m-%d %H:%M", time.localtime(snap["fetched_at"] / 1000))
    inst = sym + "USDT"

    facts = []
    for p in positioning:
        facts.append({"instrumentId": inst, "metricKey": p["key"], "label": p["label"],
                      "value": p["value"], "unit": p.get("unit", ""),
                      "window": p.get("window", ""), "sourceTime": p.get("sourceTime")})
    for m in momentum:
        facts.append({"instrumentId": inst, "metricKey": m["key"], "label": m["label"],
                      "value": m["value"], "unit": m.get("unit", ""),
                      "window": m.get("window", ""), "sourceTime": snap["fetched_at"]})
    facts.append({"instrumentId": inst, "metricKey": "price", "label": "最新价",
                  "value": _fmt_num(t.get("last")), "unit": "USDT",
                  "window": "实时", "sourceTime": snap["fetched_at"]})

    card = {
        "instrumentId": inst, "symbol": sym, "market": snap.get("market_label") or "永续",
        "interval": "1H", "latestPrice": price, "priceUnit": "USDT",
        "dataAsOf": as_of, "signals": signals, "levels": levels,
        "positioning": positioning, "momentum": momentum,
    }

    sec = _narrative(snap, signals, positioning, momentum, levels, plans, stance, score, atr_v, conflict)
    doc = {
        "version": VER,
        "taskType": "research",
        "stance": stance,
        "summary": sec["summary"],
        "narrative": sec["full"],
        "sections": sec["sections"],
        "instruments": [{"instrumentId": inst, "symbol": sym,
                         "market": snap.get("market_label") or "永续", "latestPrice": price}],
        "cards": [card],
        "facts": facts,
        "plans": plans,
        "chart": {"interval": "1H", "candles": c1h[-120:]},
        "conflict": conflict,
        "cycle": cycle,
        "flow": flow,
        "gaps": snap.get("gaps", []),
        "notes": ["数据为 %s 的研究快照，正文判断以数据为准；本内容不构成投资建议或下单指令。" % as_of],
        "scopeRejected": False,
    }
    if ai:
        try:
            import cmai
            if cmai.available():
                res, err = cmai.narrate(doc)
                if res:
                    doc["narrative"] = res["text"]
                    doc["sections"] = res["sections"]
                    first = res["sections"][0] if res["sections"] else ""
                    doc["summary"] = first.replace("【结论】", "").strip() if first.startswith("【结论】") else (first or doc["summary"])
                    doc["ai"] = {"model": cmai.load().get("model"),
                                 "usage": res.get("usage"), "at": res.get("at")}
                else:
                    doc["ai"] = {"error": err}
        except Exception as e:  # noqa: BLE001
            doc["ai"] = {"error": str(e)[:80]}
    return doc


def _narrative(snap, signals, positioning, momentum, levels, plans, stance, score, atr_v, conflict=None):
    sym = snap["symbol"]
    price = snap["c1h"][-1]["c"]
    parts = []

    sig_map = {s["key"]: s["value"] for s in signals}
    multi = [sig_map.get("trend_1d"), sig_map.get("trend_4h"), sig_map.get("trend_1h")]
    multi = [x for x in multi if x]
    multi_conflict = len(set(multi)) > 1
    tail = "当前%s，%s" % (
        sig_map.get("swing", "结构未明"),
        sig_map.get("range_pos", "区间位置未明"))
    multi_txt = ("多周期不一致（%s），以 1H 结构 + 日线方向定调。" % " / ".join(multi)) if multi_conflict else ""
    if conflict and conflict.get("verdict"):
        summary = "%s 现价 %s。%s%s" % (sym, _fmt_num(price), conflict["verdict"], multi_txt)
    else:
        summary = "%s 现价 %s，信号评分 %.1f，判定%s。%s%s。" % (
            sym, _fmt_num(price), score, stance, multi_txt, tail)
    parts.append(summary)

    if conflict and conflict.get("has"):
        parts.append("【结论】%s%s" % (
            conflict["verdict"],
            ("处理方式：仓位按 %.0f%% 折算，止损收紧到 0.7 倍 ATR，目标收缩 20%%。" % (conflict["positionScale"] * 100))
            if conflict["positionScale"] < 1 else ""))
        if conflict.get("wait"):
            parts.append("【等待确认】" + conflict["wait"])

    s1 = "【结构】" + "；".join("%s：%s" % (s["label"], s["value"]) for s in signals) + "。"
    parts.append(s1)

    if positioning:
        s2 = "【合约与资金】" + "；".join(
            "%s %s%s（%s）" % (p["label"], p["value"], p.get("unit", ""), p.get("note", ""))
            for p in positioning) + "。"
        parts.append(s2)

    if momentum:
        s3 = "【动量与波动】" + "；".join(
            "%s %s%s%s" % (m["label"], m["value"], m.get("unit", ""),
                           "，" + m["note"] if m.get("note") else "")
            for m in momentum) + "。"
        parts.append(s3)

    sup = [l for l in levels if l["kind"] == "support"][:2]
    res = [l for l in levels if l["kind"] == "resistance"][:2]
    lv_txt = []
    if sup:
        lv_txt.append("下方支撑 " + " / ".join(_fmt_num(l["price"]) for l in sup))
    if res:
        lv_txt.append("上方阻力 " + " / ".join(_fmt_num(l["price"]) for l in res))
    if atr_v:
        lv_txt.append("ATR %s（%.2f%%）" % (_fmt_num(atr_v), atr_v / price * 100))
    if lv_txt:
        parts.append("【关键价位】" + "；".join(lv_txt) + "。")

    if plans:
        p = plans[0]
        parts.append("【情景】%s 情景下，%s-%s 区间可视为参考入场区，止损 %s，目标 %s，"
                     "风险收益比 %.2f。价格若先反向击穿止损，该情景自动失效。" % (
                         "多头" if p["direction"] == "long" else "空头",
                         _fmt_num(p["entryLow"]), _fmt_num(p["entryHigh"]),
                         _fmt_num(p["stopLossPrice"]), _fmt_num(p["takeProfitPrice"]),
                         p["riskReward"]))
    else:
        parts.append("【情景】当前多空信号相互抵消，不给方向性计划。等待区间边界被有效突破后再评估。")

    gaps = snap.get("gaps") or []
    if gaps:
        parts.append("【数据缺口】" + "；".join(gaps) + "。")

    full = "\n\n".join(parts)
    return {"summary": summary, "full": full, "sections": parts[1:]}


# ---------- 渲染 ----------
def render_markdown(doc):
    L = []
    sym = doc["cards"][0]["symbol"]
    L.append("# %s 结构研报 · %s" % (sym, doc["cards"][0]["dataAsOf"]))
    L.append("")
    L.append("> %s" % doc["summary"])
    L.append("")
    L.append("| 项 | 值 |")
    L.append("|---|---|")
    L.append("| 判定 | **%s** |" % doc["stance"])
    L.append("| 最新价 | %s |" % _fmt_num(doc["cards"][0]["latestPrice"]))
    L.append("| 协议版本 | %s |" % doc["version"])
    L.append("")

    cf = doc.get("conflict") or {}
    if cf.get("has"):
        L.append("## 结论")
        L.append("")
        L.append("> **%s**" % cf["verdict"])
        L.append("")
        if cf.get("wait"):
            L.append("**等待确认**：%s" % cf["wait"])
            L.append("")
        L.append("仓位折算 **%.0f%%** ｜ 止损收紧 **0.7x** ｜ 目标收缩 **20%%**" % (cf["positionScale"] * 100))
        L.append("")
        L.append("> 结构判 %s，资金判 %s（%+.2f）" % (cf["structure"], cf["flow"], cf["flowScore"]))
        L.append("")

    c = doc["cards"][0]
    L.append("## 结构信号")
    for s in c["signals"]:
        L.append("- **%s**：%s" % (s["label"], s["value"]))
    L.append("")

    if c["levels"]:
        L.append("## 关键价位")
        L.append("")
        L.append("| 类型 | 价格 | 距现价 |")
        L.append("|---|---|---|")
        for l in c["levels"]:
            L.append("| %s | %s | %+.2f%% |" % (
                {"support": "支撑", "resistance": "阻力", "round": "整数关",
                 "atr_band": l.get("label", "ATR带")}.get(l["kind"], l["kind"]),
                _fmt_num(l["price"]), l["dist_pct"]))
        L.append("")

    if c["positioning"]:
        L.append("## 持仓与资金")
        for p in c["positioning"]:
            L.append("- **%s**：%s%s　%s" % (p["label"], p["value"], p.get("unit", ""), p.get("note", "")))
        L.append("")

    if c["momentum"]:
        L.append("## 动量与波动")
        for m in c["momentum"]:
            L.append("- **%s**：%s%s　%s" % (m["label"], m["value"], m.get("unit", ""), m.get("note", "")))
        L.append("")

    if doc["plans"]:
        L.append("## 条件化参考计划")
        L.append("")
        for p in doc["plans"]:
            L.append("**%s · %s · %s**" % (
                "多" if p["direction"] == "long" else "空", p["interval"], p["instrumentId"]))
            L.append("")
            L.append("| 入场区间 | 止损 | 目标 | 风险收益比 | 建议仓位 |")
            L.append("|---|---|---|---|---|")
            L.append("| %s ~ %s | %s | %s | %.2f | %.0f%% |" % (
                _fmt_num(p["entryLow"]), _fmt_num(p["entryHigh"]),
                _fmt_num(p["stopLossPrice"]), _fmt_num(p["takeProfitPrice"]),
                p["riskReward"], p.get("positionScale", 1) * 100))
            if p.get("stopDistPct"):
                lv = p.get("leverageLoss") or {}
                L.append("")
                L.append("> 止损距离 %.2f%% ｜ 5x 亏保证金 %s%% ｜ 10x 亏 %s%% ｜ 20x 亏 %s%%" % (
                    p["stopDistPct"], lv.get("5", "-"), lv.get("10", "-"), lv.get("20", "-")))
                L.append("")
                L.append("> %s" % p.get("paramNote", ""))
            L.append("")
            if p.get("flag"):
                L.append("> ⚠ %s" % p["flag"])
                L.append("")

    L.append("## 详细分析")
    L.append("")
    L.append(doc["narrative"])
    L.append("")

    if doc["gaps"]:
        L.append("## 数据缺口")
        for g in doc["gaps"]:
            L.append("- %s" % g)
        L.append("")

    L.append("---")
    for n in doc["notes"]:
        L.append("*%s*" % n)
    return "\n".join(L)
