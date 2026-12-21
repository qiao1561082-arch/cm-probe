"""生成加密静态站：数据打包 -> 加密 -> 套模板 -> index.html"""
import json
import os
import subprocess
import time

import cmdb

OUT = "dist"
PASSWORD = os.environ.get("CM_PASSWORD", "")


def collect_data():
    cmdb.init()
    rows = cmdb.latest(60)
    items = []
    for r in rows:
        d = json.loads(r["payload"])
        c = (d.get("cards") or [{}])[0]
        cf = d.get("conflict") or {}
        p = (d.get("plans") or [None])[0]
        items.append({
            "symbol": r["symbol"],
            "price": c.get("latestPrice"),
            "market": c.get("market"),
            "asOf": c.get("dataAsOf"),
            "stance": d.get("stance"),
            "conflict": bool(cf.get("has")),
            "verdict": cf.get("verdict") or d.get("summary"),
            "narrative": d.get("narrative"),
            "plan": p,
            "signals": c.get("signals") or [],
            "positioning": c.get("positioning") or [],
            "momentum": c.get("momentum") or [],
            "levels": c.get("levels") or [],
            "gaps": d.get("gaps") or [],
            "lastPlan": d.get("lastPlan"),
            "candles": [x["c"] for x in ((d.get("chart") or {}).get("candles") or [])][-80:],
        })

    events = []
    try:
        import cmevent
        with cmevent.conn() as cc:
            for e in cc.execute("SELECT * FROM event WHERE end_at IS NULL "
                                "ORDER BY start_at DESC LIMIT 40").fetchall():
                ev = dict(e)
                sm = cc.execute("SELECT ts,price,phase,chg_24h,funding,top_pos,taker,vol_ratio "
                                "FROM sample WHERE event_id=? ORDER BY ts", (ev["id"],)).fetchall()
                events.append({
                    "symbol": ev["symbol"], "phase": ev["phase"],
                    "trigger": ev["trigger"], "samples": len(sm),
                    "startPrice": ev["start_price"],
                    "rows": [dict(x) for x in sm],
                })
    except Exception:  # noqa: BLE001
        pass

    st = cmdb.stats()
    return {
        "updated": time.strftime("%Y-%m-%d %H:%M"),
        "stats": {"coins": st["symbols"], "records": st["reports"],
                  "events": len(events)},
        "items": items,
        "events": events,
    }


def build(password):
    os.makedirs(OUT, exist_ok=True)
    data = collect_data()
    raw = os.path.join(OUT, "data.json")
    enc = os.path.join(OUT, "data.enc.json")
    with open(raw, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run(["node", os.path.join(here, "cmcrypt.mjs"), raw, enc, password],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("加密失败: %s" % (r.stderr or r.stdout)[:200])

    payload = open(enc, encoding="utf-8").read()
    html = TEMPLATE.replace("__PAYLOAD__", payload).replace(
        "__UPDATED__", data["updated"])
    out = os.path.join(OUT, "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    return out, len(payload)


TEMPLATE = r"""<!doctype html>
<html lang="zh" translate="no"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="google" content="notranslate">
<meta name="robots" content="noindex,nofollow">
<title>看盘</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0e1116;color:#e6edf3;font:15px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;
 padding:14px 12px 40px;max-width:620px;margin:0 auto}
h1{font-size:19px;font-weight:600}
h2{font-size:15px;font-weight:600;margin-bottom:8px}
.sub{color:#7d8590;font-size:12px;margin:2px 0 14px}
.card{background:#171a1d;border:1px solid #23282e;border-radius:12px;padding:12px 14px;margin-bottom:9px}
.card:active{background:#1d2126}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px}
.sym{font-size:17px;font-weight:600}
.price{font-variant-numeric:tabular-nums;color:#c9d1d9}
.tag{font-size:11px;padding:2px 7px;border-radius:6px;background:#23282e;color:#9aa4af}
.tag.bear{background:#3d1d1d;color:#ff7b72}
.tag.bull{background:#12301f;color:#3fb950}
.tag.warn{background:#3d3418;color:#d29922}
.verdict{font-size:13px;color:#9aa4af;margin-top:6px}
.big{background:#171a1d;border:1px solid #23282e;border-radius:12px;padding:13px;margin-bottom:10px}
ul{list-style:none}
li{display:flex;justify-content:space-between;gap:10px;padding:6px 0;border-bottom:1px solid #1d2126;font-size:13px}
li:last-child{border:0}
li .n{color:#8b949e}
li .val{text-align:right;font-variant-numeric:tabular-nums}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:6px}
th,td{padding:6px 4px;text-align:right;border-bottom:1px solid #1d2126}
th{color:#7d8590;font-size:11px;font-weight:500}
td:first-child,th:first-child{text-align:left}
.muted{color:#7d8590;font-size:12px}
svg{width:100%;height:auto;display:block;border-radius:8px;background:#12161a}
.note{font-size:12px;color:#7d8590;margin-top:10px}
form.q{display:flex;gap:8px;margin:6px 0}
form.q input{flex:1;background:#171a1d;border:1px solid #30363d;border-radius:10px;
 color:#e6edf3;padding:13px 14px;font-size:16px;outline:none}
form.q input:focus{border-color:#388bfd}
form.q button{background:#238636;color:#fff;border:0;border-radius:10px;
 padding:0 18px;font-size:15px;font-weight:600}
#lock{max-width:320px;margin:22vh auto 0;text-align:center}
#lock input{width:100%;background:#171a1d;border:1px solid #30363d;border-radius:10px;
 color:#e6edf3;padding:12px;font-size:16px;text-align:center;margin:14px 0 10px;outline:none}
#lock button{width:100%;background:#238636;color:#fff;border:0;border-radius:10px;padding:12px;font-size:15px;font-weight:600}
#err{color:#f85149;font-size:13px;height:18px}
.back{color:#58a6ff;font-size:13px;display:inline-block;margin-bottom:10px}
details summary{cursor:pointer;color:#58a6ff;font-size:13px;margin-top:8px}
</style></head><body>

<div id="lock">
  <h1>看盘</h1>
  <p class="sub">数据已加密，需要密码</p>
  <input id="pw" type="password" placeholder="输入密码" autocomplete="current-password">
  <div id="err"></div>
  <button onclick="unlock()">解锁</button>
  <p class="note">上次更新：__UPDATED__</p>
</div>

<div id="app" style="display:none"></div>

<script id="payload" type="application/json">__PAYLOAD__</script>
<script>
let DATA = null;

function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function fmt(v){
  if(v==null||isNaN(v))return '-';
  v=Number(v);
  if(Math.abs(v)>=10000)return v.toLocaleString('en-US',{maximumFractionDigits:0});
  if(Math.abs(v)>=1)return v.toFixed(2);
  return v.toFixed(6);
}
function tag(it){
  if(it.conflict)return '<span class="tag warn">打架</span>';
  if(it.stance==='偏多')return '<span class="tag bull">偏多</span>';
  if(it.stance==='偏空')return '<span class="tag bear">偏空</span>';
  return '<span class="tag">'+esc(it.stance||'-')+'</span>';
}
function spark(arr){
  if(!arr||arr.length<2)return '';
  const hi=Math.max(...arr),lo=Math.min(...arr),rg=(hi-lo)||1;
  const st=(520-16)/(arr.length-1);
  const pts=arr.map((v,i)=>(8+i*st).toFixed(1)+','+(8+(hi-v)/rg*104).toFixed(1)).join(' ');
  return '<svg viewBox="0 0 520 120" preserveAspectRatio="none"><polyline points="'+pts+
    '" fill="none" stroke="#58a6ff" stroke-width="2"/></svg>';
}

async function unlock(){
  const pw=document.getElementById('pw').value;
  const err=document.getElementById('err');
  if(!pw){err.textContent='请输入密码';return;}
  err.textContent='解密中…';
  try{
    const p=JSON.parse(document.getElementById('payload').textContent);
    const b2u=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
    const enc=new TextEncoder();
    const base=await crypto.subtle.importKey('raw',enc.encode(pw),'PBKDF2',false,['deriveKey']);
    const key=await crypto.subtle.deriveKey(
      {name:'PBKDF2',salt:b2u(p.salt),iterations:120000,hash:'SHA-256'},
      base,{name:'AES-GCM',length:256},false,['decrypt']);
    const plain=await crypto.subtle.decrypt({name:'AES-GCM',iv:b2u(p.iv)},key,b2u(p.data));
    DATA=JSON.parse(new TextDecoder().decode(plain));
    err.textContent='';
    try{sessionStorage.setItem('cmpw',pw)}catch(e){}
    render();
  }catch(e){
    err.textContent='失败：'+(e.name||'')+' '+(e.message||'')+' | 密码长度 '+pw.length;
  }
}

function render(){
  document.getElementById('lock').style.display='none';
  const app=document.getElementById('app');
  app.style.display='block';
  app.innerHTML='<form class="q" onsubmit="doSearch();return false">'+
    '<input id="q" placeholder="输入币名，如 BTC" autocomplete="off" autocapitalize="characters">'+
    '<button type="submit">搜索</button></form><div id="hits"></div>';
  const q=document.getElementById('q'); if(q)q.focus();
}

const CN = {'比特币':'BTC','以太坊':'ETH','狗狗币':'DOGE','佩佩':'PEPE','柴犬':'SHIB',
            '索拉纳':'SOL','币安币':'BNB','瑞波':'XRP','波场':'TRX','莱特':'LTC'};

function doSearch(){
  const raw=(document.getElementById('q').value||'').trim();
  if(!raw)return;
  const sym=(CN[raw]||raw.toUpperCase());
  const hits=DATA.items.filter(x=>x.symbol===sym || x.symbol.includes(sym));
  const box=document.getElementById('hits');
  if(!hits.length){
    box.innerHTML='<p class="note">没有找到「'+esc(raw)+'」的分析。目前只跟踪：'+
      DATA.items.map(x=>x.symbol).join(' / ')+'</p>';
    return;
  }
  if(hits.length===1){ show(hits[0].symbol); return; }
  let h='';
  for(const it of hits){
    h+='<div class="card" onclick="show(\''+it.symbol+'\')">'+
      '<div class="row"><span class="sym">'+esc(it.symbol)+'</span>'+tag(it)+'</div>'+
      '<div class="row" style="margin-top:5px"><span class="price">'+fmt(it.price)+
      '</span><span class="muted">'+esc(it.market||'')+'</span></div>'+
      '<div class="verdict">'+esc(it.verdict||'')+'</div></div>';
  }
  box.innerHTML=h;
}

function show(sym){
  const it=DATA.items.find(x=>x.symbol===sym);
  if(!it)return;
  let h='<a class="back" href="#" onclick="render();return false">← 返回</a>';
  h+='<h1>'+esc(it.symbol)+'</h1><p class="sub">'+fmt(it.price)+' · '+esc(it.market||'')+
     ' · '+esc(it.asOf||'')+'</p>';
  h+='<div class="big"><h2>结论</h2><div>'+esc(it.verdict||'')+'</div></div>';
  if(it.candles&&it.candles.length>2)h+='<div class="big">'+spark(it.candles)+'</div>';
  if(it.plan){
    const p=it.plan;
    h+='<div class="big"><h2>参考计划</h2><p class="muted">'+
      (p.direction==='long'?'做多':'做空')+' · '+(p.positionScale?Math.round(p.positionScale*100)+'% 仓位':'')+
      '</p><table><tr><th>入场</th><th>止损</th><th>目标</th><th>盈亏比</th></tr><tr><td>'+
      fmt(p.entryLow)+' ~ '+fmt(p.entryHigh)+'</td><td>'+fmt(p.stopLossPrice)+'</td><td>'+
      fmt(p.takeProfitPrice)+'</td><td>'+(p.riskReward||0).toFixed(2)+'</td></tr></table></div>';
  }
  if(it.narrative){
    h+='<div class="big"><h2>分析</h2><div style="white-space:pre-wrap">'+esc(it.narrative)+'</div></div>';
  }
  if(it.positioning&&it.positioning.length){
    h+='<div class="big"><h2>持仓与资金</h2><ul>';
    for(const x of it.positioning)h+='<li><span class="n">'+esc(x.label)+'</span><span class="val">'+
      esc(x.value)+esc(x.unit||'')+'<br><small class="muted">'+esc(x.note||'')+'</small></span></li>';
    h+='</ul></div>';
  }
  if(it.gaps&&it.gaps.length){
    h+='<div class="big"><h2>数据缺口</h2><p class="muted">'+esc(it.gaps.join('；'))+'</p></div>';
  }
  h+='<p class="note">数据为 '+esc(it.asOf||'')+' 的快照，不构成投资建议。</p>';
  const app=document.getElementById('app');
  app.innerHTML=h;
  window.scrollTo(0,0);
}

function showEvent(sym){
  const e=DATA.events.find(x=>x.symbol===sym);
  if(!e)return;
  let h='<a class="back" href="#" onclick="render();return false">← 返回</a>';
  h+='<h1>'+esc(e.symbol)+'</h1><p class="sub">'+esc(e.trigger||'')+' · '+e.samples+' 条样本</p>';
  if(e.rows&&e.rows.length){
    h+='<div class="big"><h2>时间线</h2><table><tr><th>时间</th><th>价格</th><th>24h</th><th>费率</th><th>大户持仓</th></tr>';
    for(const r of e.rows){
      const t=new Date(r.ts).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'});
      h+='<tr><td>'+t+'</td><td>'+fmt(r.price)+'</td><td>'+
        (r.chg_24h!=null?(r.chg_24h>0?'+':'')+r.chg_24h.toFixed(1)+'%':'-')+'</td><td>'+
        (r.funding!=null?(r.funding*100).toFixed(4)+'%':'-')+'</td><td>'+
        (r.top_pos!=null?r.top_pos.toFixed(2):'-')+'</td></tr>';
    }
    h+='</table></div>';
  }
  document.getElementById('app').innerHTML=h;
  window.scrollTo(0,0);
}

try{
  const saved=sessionStorage.getItem('cmpw');
  if(saved){document.getElementById('pw').value=saved;unlock();}
}catch(e){}
document.getElementById('pw').addEventListener('keydown',e=>{if(e.key==='Enter')unlock();});
</script>
</body></html>
"""

if __name__ == "__main__":
    import sys
    pw = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("CM_PASSWORD", "")
    if not pw:
        print("需要一个密码：python3 cmbuild.py <密码>")
        raise SystemExit(2)
    out, n = build(pw)
    print("已生成:", out, "| 密文", n, "字节")
