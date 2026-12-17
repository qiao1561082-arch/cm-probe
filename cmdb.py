"""冰箱：SQLite 存储层。

两张表——
  snapshot  原始数据快照（以后改算法可以拿它重算）
  report    当次分析结论（快速查询、画页面用）
"""
import json
import os
import sqlite3
import time

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cm.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshot (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol  TEXT NOT NULL,
  ts      INTEGER NOT NULL,
  payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS report (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol   TEXT NOT NULL,
  ts       INTEGER NOT NULL,
  stance   TEXT,
  price    REAL,
  conflict INTEGER DEFAULT 0,
  verdict  TEXT,
  payload  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snap  ON snapshot(symbol, ts);
CREATE INDEX IF NOT EXISTS idx_rep   ON report(symbol, ts);
"""


def conn():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    return c


def init():
    with conn() as c:
        c.executescript(SCHEMA)


def save(snap, doc, keep_snapshot=True):
    """把一次分析落库。同一币同一分钟内重复跑只留最后一次。
    云端不需要保存原始快照（78KB/份，占大头），传 keep_snapshot=False"""
    ts = int(snap.get("fetched_at") or time.time() * 1000)
    sym = snap["symbol"]
    with conn() as c:
        if keep_snapshot:
            c.execute("DELETE FROM snapshot WHERE symbol=? AND ts/60000=?", (sym, ts // 60000))
            c.execute("INSERT INTO snapshot(symbol, ts, payload) VALUES(?,?,?)",
                      (sym, ts, json.dumps(snap, ensure_ascii=False)))
        cf = doc.get("conflict") or {}
        c.execute(
            "DELETE FROM report WHERE symbol=? AND ts/60000=?", (sym, ts // 60000))
        c.execute(
            "INSERT INTO report(symbol, ts, stance, price, conflict, verdict, payload)"
            " VALUES(?,?,?,?,?,?,?)",
            (sym, ts, doc.get("stance"),
             float((doc.get("cards") or [{}])[0].get("latestPrice") or 0),
             1 if cf.get("has") else 0,
             cf.get("verdict"),
             json.dumps(doc, ensure_ascii=False)))
    return ts


def latest(limit_syms=30):
    """每个币最新一条报告"""
    with conn() as c:
        rows = c.execute("""
            SELECT r.* FROM report r
            JOIN (SELECT symbol, MAX(ts) AS mts FROM report GROUP BY symbol) m
              ON r.symbol=m.symbol AND r.ts=m.mts
            ORDER BY r.ts DESC LIMIT ?""", (limit_syms,)).fetchall()
    return [dict(r) for r in rows]


def history(symbol, limit=60):
    with conn() as c:
        rows = c.execute(
            "SELECT ts, stance, price, conflict FROM report"
            " WHERE symbol=? ORDER BY ts DESC LIMIT ?", (symbol.upper(), limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def get_report(symbol):
    with conn() as c:
        r = c.execute("SELECT * FROM report WHERE symbol=? ORDER BY ts DESC LIMIT 1",
                      (symbol.upper(),)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["doc"] = json.loads(d.pop("payload"))
    return d


def get_snapshot(symbol):
    with conn() as c:
        r = c.execute("SELECT * FROM snapshot WHERE symbol=? ORDER BY ts DESC LIMIT 1",
                      (symbol.upper(),)).fetchone()
    if not r:
        return None
    return json.loads(r["payload"])


def stats():
    with conn() as c:
        n_rep = c.execute("SELECT COUNT(*) FROM report").fetchone()[0]
        n_snap = c.execute("SELECT COUNT(*) FROM snapshot").fetchone()[0]
        n_sym = c.execute("SELECT COUNT(DISTINCT symbol) FROM report").fetchone()[0]
        first = c.execute("SELECT MIN(ts) FROM report").fetchone()[0]
        size = os.path.getsize(DB) if os.path.exists(DB) else 0
    return {"reports": n_rep, "snapshots": n_snap, "symbols": n_sym,
            "since": first, "db_bytes": size}


def prune(keep_reports_per_symbol=5, news_days=14, event_days=30, snapshot_hours=24):
    """清掉过期的数据，控制仓库体积。
    - 每个币只留最近 N 份报告（够算「上一份计划」，不至于堆积）
    - 快照只留最近 24 小时
    - 新闻留 14 天，事件和样本留 30 天
    """
    now = int(time.time() * 1000)
    with conn() as c:
        c.execute("DELETE FROM snapshot WHERE ts < ?",
                  (now - snapshot_hours * 3600 * 1000,))
        for row in c.execute("SELECT DISTINCT symbol FROM report").fetchall():
            sym = row["symbol"]
            c.execute(
                "DELETE FROM report WHERE symbol=? AND id NOT IN "
                "(SELECT id FROM report WHERE symbol=? ORDER BY ts DESC LIMIT ?)",
                (sym, sym, keep_reports_per_symbol))
        c.execute("DELETE FROM news WHERE ts < ?", (now - news_days * 86400000,))
        c.execute("DELETE FROM sample WHERE ts < ?", (now - event_days * 86400000,))
        c.execute("DELETE FROM event WHERE COALESCE(end_at, start_at) < ?",
                  (now - event_days * 86400000,))
    try:
        with conn() as c:
            c.execute("VACUUM")
    except Exception:  # noqa: BLE001
        pass
    return True
