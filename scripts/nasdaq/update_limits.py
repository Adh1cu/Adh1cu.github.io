#!/usr/bin/env python3
"""纳指 QDII 定投管家：每日限额 + 单位净值自动更新。

数据源：天天基金基金详情页 https://fund.eastmoney.com/<code>.html
页面「交易状态」区含申购状态与单日累计购买上限；头部含单位净值与净值日期
（QDII 净值滞后 1-2 天，nav_date 为净值实际日期）。fundgz 估值接口已失效，不用。
限额与净值合并写同目录 limits.json（页面一次请求拿全），并与旧版对比输出变化清单。
另抓纳斯达克100指数（^NDX，Yahoo chart API 日线）算 200 日均线，及 CNN 恐惧贪婪指数
（production.dataviz.cnn.io，需带 Referer），一并写入 limits.json 的 ndx / fear_greed 字段；
抓取失败保留旧值，不编造。Stooq 日线 CSV 已被 JS 验证拦截，不用。
新闻抓华尔街见闻公开 RSS（dedicated.wallstreetcn.com/rss.xml），按美股/科技/美联储
关键词过滤取最新 5 条写入 news 字段；财联社/金十/RSSHub 公开 feed 实测不可用。失败保留旧值。
请求克制：串行、间隔 0.8s、失败重试 2 次。查不到标 unknown/保留旧净值，不编造。
"""
import argparse, json, re, sys, time, urllib.request, urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
# 内嵌基金池（代码, 简称, 基线状态, 基线限额）：脚本自包含，不依赖页面文件；
# 传 --index 时优先从页面 POOL 解析，基金池增减只需改页面。
POOL_FALLBACK = [
 ("270042","广发A","open",5),("006479","广发C","open",5),
 ("040046","华安A","paused",None),("014978","华安C","paused",None),
 ("160213","国泰","open",10),("016452","南方A","open",10),("016453","南方C","open",10),
 ("019172","摩根A","open",1),("019173","摩根C","paused",None),
 ("019736","宝盈A","open",10),("019737","宝盈C","open",10),
 ("000834","大成A","open",5),("008971","大成C","open",5),
 ("015299","华夏A","paused",None),("015300","华夏C","paused",None),
 ("161130","易方达A","paused",None),("012870","易方达C","paused",None),
 ("019547","招商A","paused",None),("019548","招商C","paused",None),
 ("016532","嘉实A","paused",None),("016533","嘉实C","paused",None),
 ("018966","汇添富A","paused",None),("018967","汇添富C","paused",None),
 ("539001","建信A","open",10),("012752","建信C","open",10),
 ("016055","博时A","paused",None),("016057","博时C","paused",None),
 ("018043","天弘A","paused",None),("018044","天弘C","paused",None),
 ("019441","万家A","open",5),("019442","万家C","open",5),
 ("019524","华泰柏瑞A","open",5),("019525","华泰柏瑞C","open",5),
]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
CST = timezone(timedelta(hours=8))

def parse_pool(index_path=None):
    """优先从页面 POOL 解析；无页面/解析为空时用内嵌基金池。"""
    if index_path and Path(index_path).exists():
        html = Path(index_path).read_text(encoding="utf-8")
        pool = []
        for m in re.finditer(
            r'\{code:"(\d{6})",name:"([^"]+)"[^}]*?status:"(\w+)",limit:([\d.]+|null)[,}]', html):
            code, name, status, limit = m.groups()
            pool.append({"code": code, "name": name, "status": status,
                         "limit": None if limit == "null" else float(limit)})
        if pool:
            return pool
    return [{"code": c, "name": n, "status": st, "limit": lim}
            for c, n, st, lim in POOL_FALLBACK]

def fetch(code):
    url = f"https://fund.eastmoney.com/{code}.html"
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Referer": "https://fund.eastmoney.com/"})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode("utf-8", "ignore")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    raise last

def parse_status(html):
    m = re.search(r'交易状态：</span>(.{0,200}?)开放赎回', html, re.S)
    if not m:
        return None
    text = re.sub(r'<[^>]+>', ' ', m.group(1))
    text = re.sub(r'\s+', ' ', text).strip()
    lim = re.search(r'单日累计购买上限([\d,.]+)元', text)
    limit = float(lim.group(1).replace(",", "")) if lim else None
    if "暂停申购" in text:
        return {"status": "paused", "limit": None, "raw": text}
    if "限大额" in text:
        return {"status": "open", "limit": limit, "raw": text}
    if "开放申购" in text:
        return {"status": "open", "limit": limit, "raw": text}
    return None

def parse_nav(html):
    """详情页头部：单位净值 + 净值日期。完整日期在注释块，兜底用 (MM-DD) 推年份。"""
    m = re.search(r'class="fix_dwjz[^"]*">([\d.]+)</span>', html)
    if not m:
        return None
    nav = float(m.group(1))
    d = re.search(r'单位净值</a></span> \(</span>(\d{4}-\d{2}-\d{2})\)', html)
    if d:
        return {"nav": nav, "nav_date": d.group(1)}
    d = re.search(r'class="fix_date">\((\d{2})-(\d{2})\)', html)
    if d:
        today = datetime.now(CST).date()
        cand = today.replace(month=int(d.group(1)), day=int(d.group(2)))
        if cand > today:  # 跨年：12 月的净值在 1 月抓到
            cand = cand.replace(year=today.year - 1)
        return {"nav": nav, "nav_date": cand.isoformat()}
    return {"nav": nav, "nav_date": None}


def fetch_json(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8", "ignore"))
        except Exception as e:
            last = e
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    raise last

def fetch_ndx():
    """^NDX 日线（Yahoo chart API，2 年约 500 点）→ 收盘/MA200/偏离/穿越，序列留最近 260 点。"""
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%5ENDX?range=2y&interval=1d"
    res = fetch_json(url)["chart"]["result"][0]
    ts, closes = res["timestamp"], res["indicators"]["quote"][0]["close"]
    pts = []
    for t, c in zip(ts, closes):
        if c:
            d = datetime.fromtimestamp(t, timezone.utc).date().isoformat()
            pts.append([d, round(float(c), 2)])
    if len(pts) < 201:
        raise ValueError(f"^NDX 日线仅 {len(pts)} 点，不足算 MA200")
    series = []
    for i, (d, c) in enumerate(pts):
        ma = round(sum(x[1] for x in pts[i-199:i+1]) / 200, 2) if i >= 199 else None
        series.append([d, c, ma])
    last, prev = series[-1], series[-2]
    crossed = None
    if prev[2] and last[2]:
        if prev[1] <= prev[2] and last[1] > last[2]:
            crossed = "up"    # 刺破 200 日均线
        elif prev[1] >= prev[2] and last[1] < last[2]:
            crossed = "down"  # 跌破 200 日均线
    return {"symbol": "^NDX", "date": last[0], "close": last[1], "ma200": last[2],
            "deviation_pct": round((last[1] / last[2] - 1) * 100, 2),
            "above_ma200": last[1] > last[2], "crossed": crossed,
            "series": series[-260:], "source": "Yahoo Finance ^NDX 日线"}

FG_LABELS = {"extreme fear": "极度恐惧", "fear": "恐惧", "neutral": "中性",
             "greed": "贪婪", "extreme greed": "极度贪婪"}

def fetch_fear_greed():
    """CNN Fear & Greed 当前值；接口需带 CNN Referer，否则 418。"""
    url = "https://production.dataviz.cnn.io/index/fearandgreed/current"
    d = fetch_json(url, {"Referer": "https://edition.cnn.com/markets/fear-and-greed",
                         "Origin": "https://edition.cnn.com", "Accept": "application/json"})
    rating = str(d.get("rating", "")).lower()
    return {"score": round(float(d["score"]), 1), "rating": rating,
            "label": FG_LABELS.get(rating, rating), "timestamp": d.get("timestamp"),
            "previous_close": round(float(d["previous_close"]), 1) if d.get("previous_close") is not None else None,
            "previous_1_week": round(float(d["previous_1_week"]), 1) if d.get("previous_1_week") is not None else None,
            "previous_1_month": round(float(d["previous_1_month"]), 1) if d.get("previous_1_month") is not None else None,
            "source": "CNN Fear & Greed"}

# 新闻只留与纳指100直接相关的：美股大盘 / 科技巨头 / 美联储与利率
NEWS_KEYWORDS = ["美股", "纳指", "纳斯达克", "标普", "道指", "华尔街", "科技股",
                 "英伟达", "苹果", "微软", "谷歌", "亚马逊", "Meta", "特斯拉",
                 "博通", "台积电", "OpenAI", "Anthropic", "AI芯片", "芯片",
                 "美联储", "加息", "降息", "PCE", "CPI", "非农", "美债收益率"]

def fetch_news(limit=5):
    """华尔街见闻公开 RSS → 关键词过滤后最新 5 条（标题/来源/时间/链接）。"""
    url = "https://dedicated.wallstreetcn.com/rss.xml"
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Referer": "https://wallstreetcn.com/"})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                root = ET.fromstring(r.read())
            break
        except Exception as e:
            last = e
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    else:
        raise last
    out, seen = [], set()
    for it in root.findall(".//item"):
        title = re.sub(r"\s+", " ", it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not title or not link.startswith("http") or title in seen:
            continue
        if not any(k in title for k in NEWS_KEYWORDS):
            continue
        seen.add(title)
        published = None
        raw_date = it.findtext("pubDate")
        if raw_date:
            try:
                published = parsedate_to_datetime(raw_date).astimezone(CST) \
                    .isoformat(timespec="minutes")
            except Exception:
                published = None
        out.append({"title": title, "source": "华尔街见闻",
                    "published_at": published, "url": link})
        if len(out) >= limit:
            break
    if not out:
        raise ValueError("RSS 无匹配新闻")
    return out

def fmt(v):
    if v is None: return "—"
    return f"{v:g}"

def main():
    ap = argparse.ArgumentParser(description="纳指管家限额+净值更新")
    ap.add_argument("--out", default=str(HERE / "limits.json"),
                    help="输出 limits.json 路径（Actions 里传 source/nasdaq/limits.json）")
    ap.add_argument("--index", default=str(HERE / "index.html"),
                    help="页面路径，用于同步基金池；不存在则用内嵌基金池")
    args = ap.parse_args()
    out = Path(args.out)
    pool = parse_pool(args.index)
    old, old_doc = {}, {}
    if out.exists():
        try:
            old_doc = json.loads(out.read_text(encoding="utf-8"))
            old = old_doc.get("funds", {})
        except Exception:
            old, old_doc = {}, {}
    now = datetime.now(CST).isoformat(timespec="seconds")
    funds, changes, failed = {}, [], []
    for i, f in enumerate(pool):
        if i: time.sleep(0.8)
        navinfo = None
        try:
            page = fetch(f["code"])
            parsed = parse_status(page)
            navinfo = parse_nav(page)
        except Exception as e:
            parsed = None
            failed.append((f, f"请求失败 {e}"))
        if navinfo is None:  # 净值没抓到：保留旧净值，不编造
            prev_nav = old.get(f["code"], {})
            if prev_nav.get("nav"):
                navinfo = {"nav": prev_nav["nav"], "nav_date": prev_nav.get("nav_date")}
        if parsed is None:
            if not any(x[0]["code"] == f["code"] for x in failed):
                failed.append((f, "页面未解析到交易状态"))
            funds[f["code"]] = {"name": f["name"], "status": "unknown",
                                "limit": None, "source": "天天基金详情页",
                                "fetched_at": now, **(navinfo or {})}
            continue
        funds[f["code"]] = {"name": f["name"], "status": parsed["status"],
                            "limit": parsed["limit"], "raw": parsed["raw"],
                            "source": "天天基金详情页", "fetched_at": now,
                            **(navinfo or {})}
        # 对比：优先旧 limits.json，否则硬编码基线（failed 视为 paused 口径）
        prev = old.get(f["code"])
        if prev and prev.get("status") != "unknown":
            p_status, p_limit = prev["status"], prev.get("limit")
        else:
            p_status = "paused" if f["status"] in ("paused", "failed") else f["status"]
            p_limit = f["limit"]
        if parsed["status"] != p_status:
            changes.append(f"{f['name']}({f['code']}) 状态 {p_status} → {parsed['status']}")
        elif parsed["status"] == "open" and parsed["limit"] != p_limit:
            changes.append(f"{f['name']}({f['code']}) 限额 {fmt(p_limit)} → {fmt(parsed['limit'])} 元/日")
    # 技术指标：^NDX 200 日均线 + CNN 恐贪指数，失败保留旧值
    ndx, fear_greed = old_doc.get("ndx"), old_doc.get("fear_greed")
    try:
        ndx = fetch_ndx()
    except Exception as e:
        print(f"  ^NDX 抓取失败 {e}（保留旧值）")
    try:
        fear_greed = fetch_fear_greed()
    except Exception as e:
        print(f"  CNN 恐贪指数抓取失败 {e}（保留旧值）")
    news = old_doc.get("news")
    try:
        news = fetch_news()
    except Exception as e:
        print(f"  新闻抓取失败 {e}（保留旧值）")
    # 无实质变化（忽略时间戳）则不写文件，Actions 据此跳过 commit
    def norm(d):
        return {k: {kk: vv for kk, vv in v.items() if kk != "fetched_at"}
                for k, v in d.items()}
    if old and norm(old) == norm(funds) and old_doc.get("ndx") == ndx and old_doc.get("fear_greed") == fear_greed and old_doc.get("news") == news:
        print(f"限额+净值无变化（{now}），不写 {out}")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(
        {"updated_at": now, "source": "天天基金 fund.eastmoney.com 详情页交易状态+单位净值",
         "funds": funds, "ndx": ndx, "fear_greed": fear_greed, "news": news},
        ensure_ascii=False, indent=1), encoding="utf-8")
    ok = len(pool) - len(failed)
    nav_ok = sum(1 for v in funds.values() if v.get("nav"))
    nav_dates = sorted({v["nav_date"] for v in funds.values() if v.get("nav_date")})
    print(f"限额+净值更新 {now}：限额成功 {ok}/{len(pool)} 只，净值 {nav_ok}/{len(pool)} 只"
          f"（净值日期 {','.join(nav_dates) or '无'}）→ {out}")
    if ndx:
        print(f"  ^NDX {ndx['date']} 收盘 {ndx['close']} MA200 {ndx['ma200']} "
              f"偏离 {ndx['deviation_pct']:+.2f}%{' 穿越:' + ndx['crossed'] if ndx.get('crossed') else ''}")
    if fear_greed:
        print(f"  恐贪指数 {fear_greed['score']}（{fear_greed['label']}，CNN）")
    if news:
        print(f"  新闻 {len(news)} 条（华尔街见闻）：{news[0]['title']}")
    for f, why in failed:
        print(f"  失败 {f['name']}({f['code']}): {why}（标 unknown，页面用内置值）")
    if changes:
        print("变化清单：")
        for c in changes: print(f"  {c}")
    else:
        print("变化清单：无（与上一版/硬编码基线一致）")
    return 0

if __name__ == "__main__":
    sys.exit(main())
