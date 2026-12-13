"""计划跟踪：上一次给的计划，现在怎么样了。"""
import json
import time

import cmdb

SRC = {"pending": "未触发", "active": "持仓中", "stopped": "止损触发",
       "target": "目标达成", "expired": "已过期", "flipped": "结构翻转作废"}


def prev_report(symbol):
    with cmdb.conn() as c:
        r = c.execute(
            "SELECT * FROM report WHERE symbol=? ORDER BY ts DESC LIMIT 1 OFFSET 1",
            (symbol.upper(),)).fetchone()
    if not r:
        r2 = cmdb.get_report(symbol)
        if r2 and r2.get("plans"):
            return r2
        return None
    d = dict(r)
    try:
        d["doc"] = json.loads(d.get("payload") or "{}")
    except Exception:  # noqa: BLE001
        d["doc"] = {}
    return d


def judge(plan, price, now_ts, issued_ts):
    """返回 (状态, 说明, 盈亏百分比或None)"""
    if not plan:
        return None
    d = plan.get("direction")
    lo = plan.get("entryLow")
    hi = plan.get("entryHigh")
    stop = plan.get("stopLossPrice")
    tp = plan.get("takeProfitPrice")
    mid = ((lo + hi) / 2) if (lo is not None and hi is not None) else None
    hours = (now_ts - issued_ts) / 3600000.0

    if d == "long":
        if price <= stop:
            return "stopped", "价格跌破止损 %.4f" % stop, (stop - mid) / mid * 100 if mid else None
        if price >= tp:
            return "target", "价格触及目标 %.4f" % tp, (tp - mid) / mid * 100 if mid else None
        if lo <= price <= hi:
            return "active", "价格在入场区间内", (price - mid) / mid * 100 if mid else None
        if price < lo:
            return "pending", "价格在入场区间下方，未触发", None
        if hours > 48:
            return "expired", "超过 48 小时没进区间，作废", None
        return "pending", "价格在区间上方，等回踩", None
    else:
        if price >= stop:
            return "stopped", "价格突破止损 %.4f" % stop, (mid - stop) / mid * 100 if mid else None
        if price <= tp:
            return "target", "价格触及目标 %.4f" % tp, (mid - tp) / mid * 100 if mid else None
        if lo <= price <= hi:
            return "active", "价格在入场区间内", (mid - price) / mid * 100 if mid else None
        if price > hi:
            return "pending", "价格在入场区间上方，未触发", None
        if hours > 48:
            return "expired", "超过 48 小时没进区间，作废", None
        return "pending", "价格在区间下方，等反抽", None


def attach_last(symbol, doc):
    """把上一份计划的现状塞进新报告"""
    try:
        prev = prev_report(symbol)
        if not prev:
            doc["lastPlan"] = None
            return doc
        raw = prev.get("doc") or prev.get("payload")
        doc_prev = raw if isinstance(raw, dict) else json.loads(raw)
        plans = doc_prev.get("plans") or []
        if not plans:
            doc["lastPlan"] = None
            return doc
        p = plans[0]
        price = float((doc.get("cards") or [{}])[0].get("latestPrice") or 0)
        now_ts = int(time.time() * 1000)
        st, why, pnl = judge(p, price, now_ts, prev.get("ts") or now_ts)
        if not st:
            doc["lastPlan"] = None
            return doc
        doc["lastPlan"] = {
            "issuedAt": prev.get("ts"),
            "direction": p.get("direction"),
            "entryLow": p.get("entryLow"),
            "entryHigh": p.get("entryHigh"),
            "stopLossPrice": p.get("stopLossPrice"),
            "takeProfitPrice": p.get("takeProfitPrice"),
            "status": st,
            "statusLabel": SRC.get(st, st),
            "reason": why,
            "pnlPct": round(pnl, 2) if pnl is not None else None,
            "ageHours": round((now_ts - (prev.get("ts") or now_ts)) / 3600000.0, 1),
        }
    except Exception as e:  # noqa: BLE001
        doc["lastPlan"] = {"status": "error", "reason": str(e)[:60]}
    return doc
