"""给 AI 喂「过程」：把最近的变化轨迹整理成它看得懂的东西。"""
import sqlite3

DB = "cm.db"


def _c():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    return c


def recent_track(symbol, limit=24):
    """取这个币最近的样本轨迹（按时间正序）"""
    sym = symbol.upper()
    with _c() as c:
        rows = c.execute(
            "SELECT * FROM sample WHERE symbol=? ORDER BY ts DESC LIMIT ?",
            (sym, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def active_event(symbol):
    with _c() as c:
        r = c.execute("SELECT * FROM event WHERE symbol=? AND end_at IS NULL "
                      "ORDER BY start_at DESC LIMIT 1", (symbol.upper(),)).fetchone()
    return dict(r) if r else None


def past_events(symbol, limit=3):
    with _c() as c:
        rows = c.execute(
            "SELECT * FROM event WHERE symbol=? AND end_at IS NOT NULL "
            "ORDER BY start_at DESC LIMIT ?", (symbol.upper(), limit)).fetchall()
    return [dict(r) for r in rows]


def peers(limit=6):
    """同期最猛的几个币，用来做横向对照"""
    with _c() as c:
        rows = c.execute(
            "SELECT symbol, phase, COUNT(*) n, "
            "(SELECT price FROM sample s WHERE s.symbol=e.symbol ORDER BY ts DESC LIMIT 1) px, "
            "(SELECT chg_24h FROM sample s WHERE s.symbol=e.symbol ORDER BY ts DESC LIMIT 1) chg "
            "FROM event e WHERE end_at IS NULL GROUP BY symbol "
            "ORDER BY ABS(COALESCE(chg,0)) DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def deltas(track):
    """把轨迹压成「变化量」，比原始数字更能说明问题"""
    if len(track) < 2:
        return None
    a, b = track[0], track[-1]
    out = {}
    for k, name, fmt in [
        ("price", "价格", "%+.2f%%"),
        ("chg_24h", "24h涨跌", "%+.1f%%"),
        ("vol_ratio", "量比", "%+.2f"),
        ("atr_pct", "ATR", "%+.2f%%"),
        ("funding", "资金费率", "%+.5f%%"),
        ("oi", "持仓量", "%+.0f"),
        ("top_pos", "大户持仓比", "%+.2f"),
        ("top_acct", "大户账户比", "%+.2f"),
        ("taker", "主动买卖比", "%+.2f"),
    ]:
        va, vb = a.get(k), b.get(k)
        if va is None or vb is None:
            continue
        if k == "price" and va:
            out[name] = "%+.2f%%" % ((vb / va - 1) * 100)
        elif k == "oi" and va:
            out[name] = "%+.1f%%" % ((vb / va - 1) * 100)
        elif k == "funding":
            out[name] = "%+.5f%% → %+.5f%%" % (va * 100, vb * 100)
        else:
            out[name] = fmt % (vb - va)
    hours = (b["ts"] - a["ts"]) / 3600000.0
    out["跨度"] = "%.1f 小时" % hours
    out["样本数"] = len(track)
    return out


def build(symbol):
    """组装成给 AI 的一段上下文"""
    ctx = {}
    tr = recent_track(symbol)
    if tr:
        ctx["近期轨迹"] = deltas(tr)
        # 顺便给几个关键点的原始值，让它能引用
        pts = []
        step = max(1, len(tr) // 4)
        for r in tr[::step][-4:]:
            pts.append({
                "时间": r["ts"],
                "阶段": r["phase"],
                "价": r["price"],
                "24h": r["chg_24h"],
                "量比": r["vol_ratio"],
                "费率%": round(r["funding"] * 100, 5) if r["funding"] is not None else None,
                "大户持仓": r["top_pos"],
                "买卖比": r["taker"],
            })
        ctx["关键节点"] = pts

    ev = active_event(symbol)
    if ev:
        ctx["当前事件"] = {"触发原因": ev["trigger"], "阶段": ev["phase"],
                          "已跟踪样本": ev["samples"], "启动价": ev["start_price"]}
    past = past_events(symbol)
    if past:
        ctx["历史事件数"] = len(past)

    p = peers()
    if p:
        ctx["同期异动榜"] = [{"币": x["symbol"], "阶段": x["phase"],
                             "24h": x["chg"]} for x in p]
    return ctx
