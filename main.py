"""云端主程序：采集 -> 分析 -> 生成加密页面"""
import os
import sys
import time
import traceback

import cmdata
import cmdb
import cmdoc

COINS = os.environ.get("CM_COINS", "BTC,ETH,SOL,BNB,XRP,DOGE,PEPE,WIF,SHIB,BONK").split(",")


def run():
    cmdb.init()
    try:
        import cmnews
        n = cmnews.fetch_all()
        print("[NEWS] 入库", n, "条")
    except Exception as e:  # noqa: BLE001
        print("[NEWS-FAIL]", str(e)[:80])
    ok, fail = [], []
    for i, s in enumerate(COINS):
        s = s.strip().upper()
        if not s:
            continue
        if i:
            time.sleep(3)
        try:
            snap = cmdata.full_snapshot(s)
            if not snap.get("c1h"):
                fail.append((s, "无K线"))
                print(s, "skip", snap.get("gaps"))
                continue
            doc = cmdoc.build_document(snap)
            cmdb.init()
            try:
                import cmplan
                doc = cmplan.attach_last(s, doc)
            except Exception:
                pass
            cmdb.save(snap, doc, keep_snapshot=False)
            ok.append(s)
            print("[OK]", s, doc.get("stance"), (doc.get("cards") or [{}])[0].get("latestPrice"))
        except Exception as e:  # noqa: BLE001
            fail.append((s, str(e)[:60]))
            print("[FAIL]", s, str(e)[:100])

    # 扫全市场事件
    try:
        import cmevent
        r = cmevent.tick(100)
        print("[EVENT]", r)
    except Exception as e:  # noqa: BLE001
        print("[EVENT-FAIL]", str(e)[:100])

    # 清理过期数据，控制仓库体积
    try:
        cmdb.prune()
        print("[PRUNE] 已清理")
    except Exception as e:  # noqa: BLE001
        print("[PRUNE-FAIL]", str(e)[:80])

    # 生成加密页
    pw = os.environ.get("CM_PASSWORD", "")
    if not pw:
        print("[ERR] 缺少 CM_PASSWORD")
        return 1
    try:
        import cmbuild
        out, n = cmbuild.build(pw)
        print("[BUILD]", out, n, "bytes")
        os.replace(os.path.join("dist", "index.html"), "index.html")
        print("[OK] index.html 已生成")
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        return 1

    print("[DONE] 成功 %d 个，失败 %d 个" % (len(ok), len(fail)))
    return 0


if __name__ == "__main__":
    sys.exit(run())
