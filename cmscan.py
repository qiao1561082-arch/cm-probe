"""参数扫描：用多币历史找出最优的止损/止盈组合。纯计算，不调 AI。"""
import itertools
import json
import sys
import time

import cmaug
import cmbinance
import cmdata

COINS = ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "PEPE", "WIF", "SHIB",
         "BONK", "ADA", "AVAX", "LINK", "UNI", "DOT", "LTC", "TRX", "SUI", "APT", "ARB"]

SL_LIST = [0.6, 0.8, 1.0, 1.3, 1.6, 2.0]
TP_LIST = [1.5, 2.0, 2.5, 3.0, 4.0]


BAR = sys.argv[1] if len(sys.argv) > 1 else "1H"
DAYS = int(sys.argv[2]) if len(sys.argv) > 2 else (62 if BAR == "1H" else 180)


def fetch(sym):
    """优先 OKX，失败用币安"""
    try:
        kl = cmdata.hist_candles(sym, BAR, days=DAYS)
        if len(kl) > 400:
            return kl, "okx"
    except Exception:  # noqa: BLE001
        pass
    try:
        kl = cmbinance.klines(sym, "4h" if BAR == "4H" else "1h", 1500)
        if len(kl) > 400:
            return kl, "binance"
    except Exception:  # noqa: BLE001
        pass
    return [], None


def main():
    data = {}
    print("拉数据…")
    for s in COINS:
        kl, src = fetch(s)
        if kl:
            data[s] = kl
            print("  %-6s %4d 根 (%s)" % (s, len(kl), src))
        else:
            print("  %-6s 失败" % s)
        time.sleep(0.4)

    if not data:
        print("没有数据")
        return 1

    print("\n扫参数（%d 币 × %d 组合）…" % (len(data), len(SL_LIST) * len(TP_LIST)))
    results = []
    for direction in ("short", "long"):
        for sl, tp in itertools.product(SL_LIST, TP_LIST):
            wins = losses = 0
            bars = 0
            per_coin = 0
            for sym, kl in data.items():
                try:
                    h = 48 if BAR == "1H" else 18
                    r = cmaug.backtest(kl, direction, horizon=h, sl=sl, tp=tp, min_gap=h)
                except Exception:  # noqa: BLE001
                    continue
                wins += r.get("止盈", 0)
                losses += r.get("止损", 0)
                n = r.get("样本笔数", 0)
                bars += n * r.get("平均持仓h", 0)
                per_coin += n
            done = wins + losses
            wr = wins / done * 100 if done else 0
            rr = tp / sl
            ev = (wr / 100) * rr - (1 - wr / 100) if done else 0
            results.append({
                "方向": direction, "止损ATR": sl, "止盈ATR": tp,
                "笔数": done, "胜率%": round(wr, 1), "盈亏比": round(rr, 2),
                "期望R": round(ev, 3),
                "平均持仓h": round(bars / done, 1) if done else 0,
            })
            print("  %-5s SL%.1f TP%.1f → %3d 笔 胜率%4.1f%% 期望%+.3fR" % (
                direction, sl, tp, done, wr, ev))

    results.sort(key=lambda x: -x["期望R"])
    print("\n=== 期望值最高的 8 个组合 ===")
    print("%-6s %-6s %-6s %-6s %-7s %-7s %-7s" % ("方向", "止损", "止盈", "笔数", "胜率", "盈亏比", "期望R"))
    for r in results[:8]:
        print("%-6s %-6.1f %-6.1f %-6d %-7.1f %-7.2f %+.3f" % (
            "做空" if r["方向"] == "short" else "做多",
            r["止损ATR"], r["止盈ATR"], r["笔数"], r["胜率%"], r["盈亏比"], r["期望R"]))

    with open("scan_%s.json" % BAR, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    print("\n结果已存 scan_%s.json" % BAR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
