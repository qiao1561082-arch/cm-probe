"""行情事件跟踪：扫全市场，谁有行情就跟谁，记到行情结束。

表结构：
  event   一个「行情事件」的生命周期
  sample  事件期间每小时的快照（25 个指标）
"""
import json
import sqlite3
import time

import cmbinance
import cmind

DB = "cm.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS event (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol      TEXT NOT NULL,
  start_price REAL,
  start_at    INTEGER NOT NULL,
  peak_price  REAL,
  peak_at     INTEGER,
  low_price   REAL,
  low_at      INTEGER,
  trigger     TEXT,
  phase       TEXT,
  end_at      INTEGER,
  samples     INTEGER DEFAULT 0,
  UNIQUE(symbol, start_at)
);
CREATE TABLE IF NOT EXISTS sample (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id   INTEGER NOT NULL,
  symbol     TEXT NOT NULL,
  ts         INTEGER NOT NULL,
  phase      TEXT,
  hours_in   REAL,
  price      REAL,
  chg_1h     REAL,
  chg_4h     REAL,
  chg_24h    REAL,
  quote_vol  REAL,
  vol_ratio  REAL,
  atr_pct    REAL,
  dist_hi    REAL,
  dist_lo    REAL,
  funding    REAL,
  funding_q  REAL,
  oi         REAL,
  oi_chg     REAL,
  top_acct   REAL,
  top_acct_q REAL,
  top_pos    REAL,
  top_pos_q  REAL,
  global_ls  REAL,
  taker      REAL,
  liq_long   REAL,
  liq_short  REAL,
  trend      TEXT,
  swing      TEXT,
  range_pos  REAL,
  is_high    INTEGER
);
CREATE INDEX IF NOT EXISTS idx_ev_sym ON event(symbol, start_at);
CREATE INDEX IF NOT EXISTS idx_sm_ev  ON sample(event_id, ts);
CREATE INDEX IF NOT EXISTS idx_sm_sym ON sample(symbol, ts);
"""

# 触发阈值
TH_CHG = 8.0        # 24h 涨跌幅绝对值
TH_VOL = 5e7        # 24h 成交额（美元）
TH_VOL_CHG = 5.0    # 大成交额时的涨跌幅门槛
TH_VOLR = 3.0       # 量比

# 阶段判定
PEAK_DROP = 8.0     # 从峰值回落多少算见顶
QUIET_CHG = 3.0     # 平静阈值
QUIET_HOURS = 6     # 平静多少小时算结束
SAMPLE_EVERY = 6    # 事件中每隔几小时采一次


def conn():
    c = sqlite3.connect(DB, timeout=20)
    c.row_factory = sqlite3.Row
    return c


def init():
    with conn() as c:
        c.executescript(SCHEMA)


# ---------- 扫描 ----------
def all_tickers():
    d = cmbinance._get(cmbinance.FAPI + "/fapi/v1/ticker/24hr")
    out = []
    for x in d:
        s = x["symbol"]
        if not s.endswith("USDT"):
            continue
        try:
            out.append({
                "symbol": s[:-4],
                "chg24": float(x["priceChangePercent"]),
                "price": float(x["lastPrice"]),
                "qvol": float(x["quoteVolume"]),
                "vol": float(x["volume"]),
                "high": float(x["highPrice"]),
                "low": float(x["lowPrice"]),
                "open": float(x["openPrice"]),
                "ts": int(x["closeTime"]),
            })
        except (KeyError, ValueError):
            continue
    return out


def triggered(t):
    a = abs(t["chg24"])
    if a >= TH_CHG:
        return "涨跌幅 %.1f%%" % t["chg24"]
    if t["qvol"] >= TH_VOL and a >= TH_VOL_CHG:
        return "大成交额 %.0fM 且 %.1f%%" % (t["qvol"] / 1e6, t["chg24"])
    return None


# ---------- 事件 ----------
def open_events():
    with conn() as c:
        rows = c.execute("SELECT * FROM event WHERE end_at IS NULL").fetchall()
    return [dict(r) for r in rows]


def start_event(t, why):
    now = t["ts"] or int(time.time() * 1000)
    with conn() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO event(symbol,start_price,start_at,peak_price,peak_at,"
            "low_price,low_at,trigger,phase,samples) VALUES(?,?,?,?,?,?,?,?,?,0)",
            (t["symbol"], t["price"], now, t["price"], now, t["price"], now, why, "启动"))
        c.commit()
        row = c.execute("SELECT * FROM event WHERE symbol=? AND start_at=?",
                        (t["symbol"], now)).fetchone()
    return dict(row) if row else None


def phase_of(ev, t):
    """根据当前价和事件起点判断阶段"""
    p, peak, low = t["price"], ev["peak_price"] or t["price"], ev["low_price"] or t["price"]
    drop = (peak - p) / peak * 100 if peak else 0
    rise = (p - ev["start_price"]) / ev["start_price"] * 100 if ev["start_price"] else 0
    hours = (t["ts"] - ev["start_at"]) / 3600000.0

    if abs(t["chg24"]) <= QUIET_CHG and hours > QUIET_HOURS:
        return "横盘", drop, rise
    if drop >= PEAK_DROP * 2:
        return "回落", drop, rise
    if drop >= PEAK_DROP:
        return "见顶", drop, rise
    if rise >= 10:
        return "主升", drop, rise
    return "启动", drop, rise


def close_event(eid):
    with conn() as c:
        c.execute("UPDATE event SET end_at=?, phase='结束' WHERE id=?",
                  (int(time.time() * 1000), eid))


# ---------- 采集 ----------
def collect(sym, ev, t, phase, hours_in, drop, rise):
    """抓一次样本并写库（单线程用）"""
    row = fetch_row(sym, ev, t, phase, hours_in)
    if row:
        save_row(row, ev["id"])
    return bool(row)


def fetch_row(sym, ev, t, phase, hours_in):
    """只抓数据，不写库，可多线程并发调用"""
    snap = {}
    try:
        snap["k"] = cmbinance.klines(sym, "1h", 120)
    except Exception:  # noqa: BLE001
        snap["k"] = []
    for k, fn in [
        ("funding", lambda: cmbinance.funding(sym)),
        ("oi", lambda: cmbinance.open_interest(sym)),
        ("top", lambda: cmbinance.top_ratio(sym, "topLongShortAccountRatio", limit=72)),
        ("toppos", lambda: cmbinance.top_ratio(sym, "topLongShortPositionRatio", limit=72)),
        ("ls", lambda: cmbinance.top_ratio(sym, "globalLongShortAccountRatio", limit=72)),
        ("taker", lambda: cmbinance.taker(sym, limit=24)),
    ]:
        try:
            snap[k] = fn()
        except Exception:  # noqa: BLE001
            snap[k] = None

    kl = snap["k"]
    atr_pct = None
    trend = swing = None
    range_pos = None
    is_high = 0
    vol_ratio = None
    chg_1h = chg_4h = None

    if len(kl) >= 60:
        closes = [x["c"] for x in kl]
        a = cmind.atr(kl, 14)
        atr_pct = a / closes[-1] * 100 if a else None
        trend = cmind.trend_of(closes[-260:])
        sw = cmind.swings(kl[-120:], 3)
        hs = [s for s in sw if s[2] == "H"][-2:]
        ls_ = [s for s in sw if s[2] == "L"][-2:]
        if len(hs) >= 2 and len(ls_) >= 2:
            hu, lu = hs[-1][1] > hs[-2][1], ls_[-1][1] > ls_[-2][1]
            swing = "抬升" if (hu and lu) else ("下移" if (not hu and not lu) else "收敛")
        w = kl[-20:]
        hi, lo = max(x["h"] for x in w), min(x["l"] for x in w)
        range_pos = (closes[-1] - lo) / (hi - lo) * 100 if hi > lo else 50
        if len(closes) >= 25:
            chg_1h = (closes[-1] / closes[-2] - 1) * 100
            chg_4h = (closes[-1] / closes[-5] - 1) * 100
        if len(kl) >= 21:
            ma = sum(x["v"] for x in kl[-21:-1]) / 20
            vol_ratio = kl[-1]["v"] / ma if ma else None
        is_high = 1 if closes[-1] >= max(closes[-50:] or [closes[-1]]) else 0

    dist_hi = dist_lo = None
    if t["high"]:
        dist_hi = (t["price"] - t["high"]) / t["high"] * 100
    if t["low"]:
        dist_lo = (t["price"] - t["low"]) / t["low"] * 100

    f = snap.get("funding") or {}
    funding = f.get("current")
    funding_q = None
    if funding is not None and f.get("history"):
        funding_q = cmind.quantile_rank(f["history"], funding)

    oi_v = oi_chg = None
    o = snap.get("oi") or {}
    if o.get("oi"):
        oi_v = o["oi"]
        h = o.get("history") or []
        if len(h) >= 2 and h[0][1]:
            oi_chg = (h[-1][1] - h[0][1]) / h[0][1] * 100

    def last(rows):
        return rows[-1][1] if rows else None

    def q(rows):
        if not rows:
            return None
        v = rows[-1][1]
        return cmind.quantile_rank([x[1] for x in rows], v)

    top, topp, gl = snap.get("top"), snap.get("toppos"), snap.get("ls")
    tk = snap.get("taker") or []
    taker = (sum(x[2] for x in tk[-12:]) / sum(x[1] for x in tk[-12:])
             if tk and sum(x[1] for x in tk[-12:]) else None)

    liq_l = liq_s = None
    try:
        g = cmbinance_gate(sym)
        liq_l, liq_s = g.get("long_liq_usd"), g.get("short_liq_usd")
    except Exception:  # noqa: BLE001
        pass

    return (ev["id"], sym, t["ts"], phase, round(hours_in, 2), t["price"],
           chg_1h, chg_4h, t["chg24"], t["qvol"], vol_ratio, atr_pct,
           dist_hi, dist_lo, funding, funding_q, oi_v, oi_chg,
           last(top), q(top), last(topp), q(topp), last(gl), taker,
           liq_l, liq_s, trend, swing, range_pos, is_high)


def save_row(row, eid):
    with conn() as c:
        c.execute(
            "INSERT INTO sample(event_id,symbol,ts,phase,hours_in,price,chg_1h,chg_4h,"
            "chg_24h,quote_vol,vol_ratio,atr_pct,dist_hi,dist_lo,funding,funding_q,"
            "oi,oi_chg,top_acct,top_acct_q,top_pos,top_pos_q,global_ls,taker,"
            "liq_long,liq_short,trend,swing,range_pos,is_high)"
            " VALUES(" + ",".join("?" * 30) + ")", row)
        c.execute("UPDATE event SET samples=samples+1 WHERE id=?", (eid,))


def cmbinance_gate(sym):
    import cmdata
    return cmdata.gate_stats(sym, 3)


# ---------- 主流程 ----------
def tick(max_collect=25):
    init()
    ts = all_tickers()
    by_sym = {t["symbol"]: t for t in ts}

    # 1) 更新已有事件
    active = open_events()
    active_sym = {e["symbol"] for e in active}
    todo = []
    for ev in active:
        t = by_sym.get(ev["symbol"])
        if not t:
            continue
        phase, drop, rise = phase_of(ev, t)
        hours = (t["ts"] - ev["start_at"]) / 3600000.0
        with conn() as c:
            c.execute(
                "UPDATE event SET phase=?, peak_price=MAX(COALESCE(peak_price,?),?),"
                " peak_at=CASE WHEN ? > COALESCE(peak_price,0) THEN ? ELSE peak_at END,"
                " low_price=MIN(COALESCE(low_price,?),?),"
                " low_at=CASE WHEN ? < COALESCE(low_price,9e18) THEN ? ELSE low_at END"
                " WHERE id=?",
                (phase, t["price"], t["price"], t["price"], t["ts"],
                 t["price"], t["price"], t["price"], t["ts"], ev["id"]))
        if phase == "横盘" and hours >= QUIET_HOURS:
            close_event(ev["id"])
            continue
        todo.append((ev, t, phase, hours, drop, rise))

    # 2) 新触发的建事件
    new_cnt = 0
    for t in ts:
        if t["symbol"] in active_sym:
            continue
        why = triggered(t)
        if not why:
            continue
        ev = start_event(t, why)
        if ev:
            new_cnt += 1
            todo.append((ev, t, "启动", 0.0, 0.0, 0.0))

    # 3) 采集：新事件必采，老事件每 4 小时一次
    from concurrent.futures import ThreadPoolExecutor, as_completed
    jobs, skipped = [], 0
    for ev, t, phase, hours, drop, rise in todo:
        is_new = (ev.get("samples") or 0) == 0
        due = is_new or (hours % SAMPLE_EVERY < 1.1)
        if not due:
            skipped += 1
            continue
        if len(jobs) >= max_collect:
            continue
        jobs.append((ev, t, phase, hours))

    done = 0
    if jobs:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {pool.submit(fetch_row, ev["symbol"], ev, t, ph, hr): ev
                    for ev, t, ph, hr in jobs}
            for f in as_completed(futs):
                ev = futs[f]
                try:
                    row = f.result()
                except Exception:  # noqa: BLE001
                    continue
                if row:
                    save_row(row, ev["id"])
                    done += 1

    return {"scanned": len(ts), "active": len(active), "new": new_cnt,
            "collected": done, "skipped": skipped,
            "pending": max(0, len(todo) - done - skipped)}


if __name__ == "__main__":
    import sys
    r = tick(int(sys.argv[1]) if len(sys.argv) > 1 else 25)
    print(json.dumps(r, ensure_ascii=False))
