"""接大模型：只让它把数字翻译成人话，不让它算数。

配置在 cm_config.json：
  {"api_key": "sk-...", "base": "https://api.deepseek.com", "model": "deepseek-chat"}
"""
import json
import os
import time
import urllib.error
import urllib.request

CFG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cm_config.json")
_DEFAULT = {"base": "https://api.deepseek.com", "model": "deepseek-chat",
            "api_key": "", "enabled": True, "max_tokens": 900}

SYSTEM = """你是一个加密货币交易分析助手。用户会给你一组已经算好的量化数据，
你要把它们写成一段人能读懂的分析。

死规矩，一条都不能破：
1. 只能用我给你的数字。不许自己编任何新的价格、比例、指标值。
2. 不许说"一定会涨/跌""必然""肯定"。只说条件、情景、概率。
3. 不要罗列指标名称堆砌。要说这些数字意味着什么。
4. 如果系统给了 conflict（结构与资金打架），你必须正面解释这个矛盾，
   并说清楚等什么信号才算确认。
5. 不给投资建议口吻，用"参考""条件化""若…则…"的写法。
6. 纯文本输出，不要 markdown 标题符号，不要代码块。
7. 如果给了「近期轨迹」，必须指出变化的方向和速度，不能只描述当前值。
   好句子："大户持仓比从 1.9 掉到 1.1，多头在撤，但价格还没跌，属于顶部背离。"
   坏句子："大户持仓比 1.1，属多头。"
8. 如果给了「当前事件」阶段，要结合阶段说话：启动期看能不能延续，
   主升期看拥挤度，见顶/回落期看谁在接盘、谁被套。
9. 如果给了「同期异动榜」，可以横向对比一句（这个币是独走还是跟风）。
10. 如果给了「相关新闻」，挑一条最相关的提一句，说明它对这个标的是利好还是利空；
    如果给的是「大盘新闻」，只说一句"大盘层面没什么直接影响这个标的的消息"，不要硬扯。
    新闻是英文标题，你用中文说，不要照抄。
11. 如果给了「回测」数据，必须遵守：
    - 样本笔数 < 20 时，只说"样本太少，胜率不可靠"，不许把胜率当依据；
    - 样本 ≥ 20 且 期望R 为负时，必须直说"这套规则在这个币历史上是亏的"，
      不许回避、不许用"仅供参考"糊过去；
    - 期望R 为负还给出做单计划时，必须在风险里写明"历史表现不支持这个方向"。

输出格式（严格遵守，每节单独一行开头）：
【结论】一两句话，直接给判断
【结构】看图得出的结论
【资金】谁在买谁在卖、拥挤不拥挤
【风险】最可能被打脸的地方
"""


def load():
    c = dict(_DEFAULT)
    if os.path.exists(CFG):
        try:
            with open(CFG, encoding="utf-8") as f:
                c.update(json.load(f) or {})
        except Exception:  # noqa: BLE001
            pass
    if not c.get("api_key"):
        c["api_key"] = os.environ.get("DEEPSEEK_KEY", "")
    return c


def save(cfg):
    cur = load()
    cur.update(cfg)
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(CFG, 0o600)
    except OSError:
        pass
    return cur


def available():
    c = load()
    return bool(c.get("api_key")) and bool(c.get("enabled"))


def _compact(doc):
    """只把必要的数字丢给模型，K线和重复项一律不带，省 token。"""
    c = (doc.get("cards") or [{}])[0]
    cf = doc.get("conflict") or {}
    p = (doc.get("plans") or [{}])[0] if doc.get("plans") else {}
    hist = {}
    try:
        import cmctx
        hist = cmctx.build(c.get("symbol") or "")
    except Exception:  # noqa: BLE001
        hist = {}

    out = {
        "symbol": c.get("symbol"),
        "price": c.get("latestPrice"),
        "market": c.get("market"),
        "数据时间": c.get("dataAsOf"),
        "结构信号": [{"项": s.get("label"), "值": s.get("value")} for s in (c.get("signals") or [])],
        "持仓与资金": [{"项": s.get("label"), "值": s.get("value"),
                        "单位": s.get("unit", ""), "说明": s.get("note", "")}
                       for s in (c.get("positioning") or [])],
        "动量与波动": [{"项": s.get("label"), "值": s.get("value"),
                        "单位": s.get("unit", ""), "说明": s.get("note", "")}
                       for s in (c.get("momentum") or [])],
        "关键价位": [{"类型": l.get("kind"), "价格": l.get("price"),
                      "距现价%": l.get("dist_pct")} for l in (c.get("levels") or [])][:8],
        "系统判定": {
            "结构方向": doc.get("stance"),
            "资金方向": cf.get("flow"),
            "资金打分": cf.get("flowScore"),
            "是否打架": cf.get("has"),
            "系统结论": cf.get("verdict"),
            "等待条件": cf.get("wait"),
            "建议仓位": (p.get("positionScale") if p else None),
        },
        "参考计划": ({"方向": p.get("direction"), "入场低": p.get("entryLow"),
                      "入场高": p.get("entryHigh"), "止损": p.get("stopLossPrice"),
                      "目标": p.get("takeProfitPrice"), "盈亏比": p.get("riskReward")}
                     if p else None),
    }
    if hist:
        out["过程数据"] = hist

    try:
        import cmnews
        sym = c.get("symbol") or ""
        hits = cmnews.match(sym, hours=48, limit=5)
        if hits:
            out["相关新闻"] = [{"源": h["source"], "标题": h["title"]} for h in hits]
        else:
            mk = cmnews.market_news(hours=6, limit=4)
            if mk:
                out["大盘新闻"] = [{"源": h["source"], "标题": h["title"]} for h in mk[:4]]
    except Exception:  # noqa: BLE001
        pass

    try:
        import cmaug
        bt = cmaug.summary(c.get("symbol") or "")
        if bt and not bt.get("错误"):
            out["回测"] = bt
    except Exception:  # noqa: BLE001
        pass
    return out


def narrate(doc, timeout=60):
    """返回 (summary, sections) 或 (None, 原因)"""
    cfg = load()
    if not cfg.get("api_key"):
        return None, "没有配置 API key"

    ctx = _compact(doc)
    user = ("以下是 %s 的量化快照，请按格式写分析：\n\n%s"
            % (ctx.get("symbol"), json.dumps(ctx, ensure_ascii=False, indent=1)))

    body = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": user},
        ],
        "temperature": 0.3,
        "max_tokens": int(cfg.get("max_tokens") or 900),
        "stream": False,
    }
    req = urllib.request.Request(
        (cfg.get("base") or "https://api.deepseek.com").rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + cfg["api_key"]})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")[:200]
        return None, "HTTP %s %s" % (e.code, msg)
    except Exception as e:  # noqa: BLE001
        return None, "请求失败 %s" % str(e)[:80]

    try:
        text = d["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError):
        return None, "返回格式异常"

    usage = d.get("usage") or {}
    sections = []
    cur = None
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.startswith("【") and "】" in line:
            if cur:
                sections.append(cur)
            cur = line
        elif cur:
            cur += "\n" + line
        else:
            sections.append(line)
    if cur:
        sections.append(cur)

    summary = sections[0] if sections else text[:120]
    return {"text": text, "sections": sections, "summary": summary,
            "usage": usage, "at": int(time.time())}, None
