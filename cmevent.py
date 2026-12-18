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
  priority    TEXT DEFAULT 'minor',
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

# 触发阈值：分两档
TH_MAJOR = 15.0     # 主事件：真正的暴动
TH_MINOR = 8.0      # 次事件：中等波动
TH_MINOR_SKIP = 3.0 # 次事件至少要比这个更像行情
# 大盘币波动本来就小，门槛抬高，否则天天触发
BIG_CAPS = {"BTC", "ETH", "BNB", "SOL", "XRP", "DOGE", "ADA", "TRX", "LTC", "LINK"}
BIG_MULT = 1.5

# 阶段判定
PEAK_DROP = 8.0     # 从峰值回落多少算见顶
QUIET_CHG = 3.0     # 平静阈值
QUIET_HOURS = 6     # 平静多少小时算结束
MAX_EVENT_HOURS = 96  # 事件最多跟踪 4 天，之后强制关闭
SAMPLE_EVERY = 8        # 次事件每隔几小时采一次
SAMPLE_EVERY_MAJOR = 2  # 主事件采得更勤


def conn():
    c = sqlite3.connect(DB, timeout=20)
    c.row_factory = sqlite3.Row
    return c


def init():
    with conn() as c:
        c.executescript(SCHEMA)
        try:
            c.execute("ALTER TABLE event ADD COLUMN priority TEXT DEFAULT 'minor'")
            c.commit()
        except Exception:  # noqa: BLE001
            pass


# ---------- 扫描 ----------
def all_tickers():
    """扫全市场：优先 OKX（不受地区/频率限制），币安兜底。
    返回统一结构，字段与原来一致。"""
    import cmdata
    try:
        d = cmdata._okx("/market/tickers?instType=SWAP")
        out = []
        for x in d:
            inst = x.get("instId") or ""
            if not inst.endswith("-USDT-SWAP"):
                continue
            sym = inst.replace("-USDT-SWAP", "")
            try:
                last = float(x["last"])
                op = float(x["open24h"])
            except (KeyError, ValueError, TypeError):
                continue
            if not op:
                continue
            qvol = 0.0
            try:
                qvol = float(x.get("volCcy24h") or 0) * last
            except (ValueError, TypeError):
                pass
            out.append({
                "symbol": sym,
                "chg24": (last / op - 1) * 100,
                "price": last,
                "qvol": qvol,
                "vol": 0.0,
                "high": float(x.get("high24h") or last),
                "low": float(x.get("low24h") or last),
                "open": op,
                "ts": int(x.get("ts") or 0),
                "src": "okx",
            })
        if out:
            return out
    except Exception:  # noqa: BLE001
        pass

    # 兜底：币安
    import cmbinance
    d = cmbinance._get(cmbinance.FAPI + "/fapi/v1/ticker/24hr")
    out = []
    for x in d:
        s_ = x["symbol"]
        if not s_.endswith("USDT"):
            continue
        try:
            out.append({
                "symbol": s_[:-4],
                "chg24": float(x["priceChangePercent"]),
                "price": float(x["lastPrice"]),
                "qvol": float(x["quoteVolume"]),
                "vol": float(x["volume"]),
                "high": float(x["highPrice"]),
                "low": float(x["lowPrice"]),
                "open": float(x["openPrice"]),
                "ts": int(x["closeTime"]),
                "src": "binance",
            })
        except (KeyError, ValueError):
            continue
    return out


def triggered(t):
    """返回 (原因, 级别) 或 None"""
    sym = t["symbol"].upper()
    sym = sym.replace("1000", "", 1) if sym.startswith("1000") else sym
    a = abs(t["chg24"])
    mult = BIG_MULT if sym in BIG_CAPS else 1.0
    if a >= TH_MAJOR * mult:
        return ("涨跌幅 %+.1f%%（主）" % t["chg24"], "major")
    if a >= TH_MINOR * mult:
        return ("涨跌幅 %+.1f%%（次）" % t["chg24"], "minor")
    return None


# ---------- 事件 ----------
def open_events():
    with conn() as c:
        rows = c.execute(
            "SELECT e.*, (SELECT MAX(ts) FROM sample s WHERE s.event_id=e.id) AS last_ts "
            "FROM event e WHERE e.end_at IS NULL").fetchall()
    return [dict(r) for r in rows]


def start_event(t, why, prio="minor"):
    now = t["ts"] or int(time.time() * 1000)
    with conn() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO event(symbol,start_price,start_at,peak_price,peak_at,"
            "low_price,low_at,trigger,phase,samples,priority) VALUES(?,?,?,?,?,?,?,?,?,0,?)",
            (t["symbol"], t["price"], now, t["price"], now, t["price"], now, why, "启动", prio))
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
def tick(max_collect=100):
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
        if (phase == "横盘" and hours >= QUIET_HOURS) or hours >= MAX_EVENT_HOURS:
            close_event(ev["id"])
            continue
        todo.append((ev, t, phase, hours, drop, rise))

    # 2) 新触发的建事件
    new_cnt = 0
    for t in ts:
        if t["symbol"] in active_sym:
            continue
        got = triggered(t)
        if not got:
            continue
        why, prio = got
        ev = start_event(t, why, prio)
        if ev:
            new_cnt += 1
            todo.append((ev, t, "启动", 0.0, 0.0, 0.0))

    # 3) 采集：优先没采过的、主事件、最久没采的
    from concurrent.futures import ThreadPoolExecutor, as_completed
    todo.sort(key=lambda x: (
        0 if (x[0].get("samples") or 0) == 0 else 1,
        0 if x[0].get("priority") == "major" else 1,
        x[0].get("last_ts") or 0,
    ))
    jobs, skipped = [], 0
    for ev, t, phase, hours, drop, rise in todo:
        is_new = (ev.get("samples") or 0) == 0
        every = SAMPLE_EVERY_MAJOR if (ev.get("priority") == "major") else SAMPLE_EVERY
        due = is_new or (hours % every < 1.1)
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
    r = tick(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
    print(json.dumps(r, ensure_ascii=False))
