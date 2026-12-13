"""币名解析：中文、别名、大小写都能认。"""

ALIAS = {
    "比特币": "BTC", "大饼": "BTC", "饼子": "BTC", "btc": "BTC",
    "以太坊": "ETH", "以太": "ETH", "二饼": "ETH", "eth": "ETH",
    "索拉纳": "SOL", "solana": "SOL", "sol": "SOL",
    "瑞波": "XRP", "xrp": "XRP",
    "币安币": "BNB", "bnb": "BNB",
    "狗狗": "DOGE", "狗狗币": "DOGE", "doge": "DOGE",
    "佩佩": "PEPE", "青蛙": "PEPE", "pepe": "PEPE",
    "wif": "WIF", "狗帽": "WIF",
    "柴犬": "SHIB", "shib": "SHIB",
    "bonk": "BONK",
    "ada": "ADA", "艾达": "ADA",
    "avax": "AVAX", "雪崩": "AVAX",
    "link": "LINK", "链环": "LINK",
    "uni": "UNI",
    "dot": "DOT", "波卡": "DOT",
    "ltc": "LTC", "莱特": "LTC",
    "trx": "TRX", "波场": "TRX",
    "ton": "TON",
    "sui": "SUI",
    "apt": "APT",
    "arb": "ARB",
    "op": "OP",
    "floki": "FLOKI",
    "ordi": "ORDI",
    "wld": "WLD",
}

SUFFIX = ["USDT", "-USDT", "USDT-SWAP", "/USDT", "-USDT-SWAP", "_USDT"]


def parse(text):
    if not text:
        return None, "没有输入币名"
    t = str(text).strip()
    if not t:
        return None, "没有输入币名"

    low = t.lower().replace(" ", "")
    if low in ALIAS:
        return ALIAS[low], None

    # 先把常见后缀和分隔符清掉
    up = t.upper().replace(" ", "").replace("-", "").replace("/", "").replace("_", "")
    for s in ("SWAP", "USDT", "USD"):
        if up.endswith(s) and len(up) > len(s) + 1:
            up = up[: -len(s)]

    # 含中文但别名表里没有 -> 认不出
    if any("\u4e00" <= ch <= "\u9fff" for ch in t):
        return None, "认不出「%s」是哪个币，试试币种代码（如 BTC）" % t[:20]

    if up.isalnum() and 2 <= len(up) <= 12:
        return up, None

    return None, "认不出「%s」是哪个币" % t[:20]
