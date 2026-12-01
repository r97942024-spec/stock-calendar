#!/usr/bin/env python3
"""
個股事件行事曆產生器
從公開資訊觀測站抓「除息交易日」「現金股利發放日」「法說會」，產生 iPhone 可匯入/訂閱的 .ics。

用法：
    python3 stock_calendar.py                      # 讀同資料夾的 stocks.txt
    python3 stock_calendar.py -s stocks.txt -o stock_events.ics --months-ahead 3

stocks.txt：一行一個股票代號，# 後面是註解，例如
    2330  # 台積電
    6488  # 環球晶（上櫃也可以）

需要：pandas、lxml（pip install pandas lxml）
資料來源：
    公開資訊觀測站 t108sb27  公司股利分派公告資料彙總表（除息交易日、現金股利發放日、每股現金股利）
    公開資訊觀測站 t100sb02_1 法人說明會一覽表
    證交所 OpenAPI TWT48U_ALL 除權除息預告表（補上剛公告、彙總表還沒收錄的除息日）
"""
import argparse
import datetime as dt
import io
import json
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

MOPS = "https://mopsov.twse.com.tw/mops/web/"
UA = {"User-Agent": "Mozilla/5.0 (stock-calendar script)"}
TZ = "Asia/Taipei"

# 觀測站舊站只提供 RSA 金鑰交換（AES256-GCM-SHA384），新版 Python 預設不接受，這裡放寬
_CTX = ssl.create_default_context()
_CTX.set_ciphers("DEFAULT:@SECLEVEL=1")
_CTX.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
_OPENER = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_CTX))
MARKETS = ("sii", "otc")  # 上市、上櫃


# ---------- 抓資料 ----------
def http(url, data=None, retries=3):
    body = urllib.parse.urlencode(data).encode() if data else None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=body, headers=UA)
            with _OPENER.open(req, timeout=40) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            if i == retries - 1:
                raise
            print(f"  重試 {url}（{e}）", file=sys.stderr)
            time.sleep(3 * (i + 1))


def mops_table(page, form):
    """POST 到觀測站 ajax 頁，回傳以第二層欄名為欄位、全部字串的 DataFrame。"""
    html = http(MOPS + "ajax_" + page, form)
    time.sleep(1.5)  # 觀測站對連續查詢很敏感，放慢一點
    if "公司代號" not in html:
        return pd.DataFrame()
    tables = pd.read_html(io.StringIO(html), converters={0: str})
    df = max(tables, key=len)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[-1] for c in df.columns]
    df = df[df["公司代號"].astype(str) != "公司代號"]  # 去掉中途重複的表頭
    return df.fillna("").astype(str)


def roc_to_date(s):
    """'115/07/01' 或 '1150701' 或 '115年07月01日' → date"""
    nums = re.findall(r"\d+", str(s))
    if len(nums) == 1 and len(nums[0]) == 7:
        nums = [nums[0][:3], nums[0][3:5], nums[0][5:]]
    if len(nums) < 3:
        return None
    try:
        return dt.date(int(nums[0]) + 1911, int(nums[1]), int(nums[2]))
    except ValueError:
        return None


def to_num(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return 0.0


def fetch_dividends(codes, years):
    events = []
    for year in years:
        for mkt in MARKETS:
            print(f"股利公告 {year} 年 {mkt} …", file=sys.stderr)
            df = mops_table("t108sb27", {
                "encodeURIComponent": 1, "step": 1, "firstin": 1, "off": 1,
                "TYPEK": mkt, "year": year, "month": "", "b_date": "", "e_date": "", "type": "",
            })
            if df.empty:
                continue
            df = df[df["公司代號"].str.strip().isin(codes)]
            for _, r in df.iterrows():
                code, name = r["公司代號"].strip(), r["公司名稱"].strip()
                cash = sum(to_num(r.get(c, "")) for c in (
                    "盈餘分配之股東現金股利(元/股)",
                    "法定盈餘公積、資本公積發放之現金(元/股)"))
                period = r.get("股利所屬期間", "").strip()
                amount = f"{cash:g} 元" if cash else ""
                ex_day = roc_to_date(r.get("除息交易日", ""))
                pay_day = roc_to_date(r.get("現金股利發放日", ""))
                ex_right = roc_to_date(r.get("除權交易日", ""))
                desc = f"{name}（{code}）{period} 股利\n每股現金股利：{amount or '—'}"
                if ex_day:
                    desc_ex = desc + (f"\n現金股利發放日：{pay_day:%Y-%m-%d}" if pay_day else "")
                    events.append(dict(kind="ex", code=code, date=ex_day,
                                       title=f"💰 {code} {name} 除息 {amount}".strip(),
                                       desc=desc_ex))
                if pay_day:
                    events.append(dict(kind="pay", code=code, date=pay_day,
                                       title=f"🏦 {code} {name} 股利入帳 {amount}".strip(),
                                       desc=desc + (f"\n除息交易日：{ex_day:%Y-%m-%d}" if ex_day else "")))
                if ex_right:
                    stock = sum(to_num(r.get(c, "")) for c in (
                        "盈餘轉增資配股(元/股)", "法定盈餘公積、資本公積轉增資配股(元/股)"))
                    events.append(dict(kind="exr", code=code, date=ex_right,
                                       title=f"📈 {code} {name} 除權 配股 {stock:g} 元",
                                       desc=f"{name}（{code}）{period} 股票股利"))
    return events


def fetch_twse_preview(codes):
    """證交所除權除息預告表，只用來補彙總表還沒有的除息日。"""
    try:
        data = json.loads(http("https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL"))
    except Exception as e:  # noqa: BLE001
        print(f"  證交所預告表抓取失敗，略過（{e}）", file=sys.stderr)
        return []
    events = []
    for r in data:
        code = r.get("Code", "").strip()
        d = roc_to_date(r.get("Date", ""))
        if code not in codes or not d:
            continue
        kind_txt = r.get("Exdividend", "")
        cash = to_num(r.get("CashDividend", ""))
        amount = f" {cash:g} 元" if cash else ""
        if "息" in kind_txt:
            events.append(dict(kind="ex", code=code, date=d,
                               title=f"💰 {code} {r.get('Name','').strip()} 除息{amount}",
                               desc=f"證交所除權除息預告表（{kind_txt}）"))
    return events


INVITED = re.compile(r"受邀|應邀|邀請參加|主辦|投資論壇|Corporate Day|Conference", re.I)


def fetch_conferences(codes, months, include_invited=False):
    events = []
    for (y, m) in months:
        for mkt in MARKETS:
            print(f"法說會 {y}/{m:02d} {mkt} …", file=sys.stderr)
            df = mops_table("t100sb02_1", {
                "encodeURIComponent": 1, "step": 1, "firstin": 1, "off": 1,
                "TYPEK": mkt, "year": y, "month": f"{m:02d}", "co_id": "",
            })
            if df.empty:
                continue
            df = df[df["公司代號"].str.strip().isin(codes)]
            for _, r in df.iterrows():
                code, name = r["公司代號"].strip(), r["公司名稱"].strip()
                d = roc_to_date(r["召開法人說明會日期"])
                if not d:
                    continue
                tm = re.match(r"(\d{1,2}):(\d{2})", r.get("召開法人說明會時間", "").strip())
                start = dt.datetime.combine(d, dt.time(int(tm[1]), int(tm[2]))) if tm else None
                place = r.get("召開法人說明會地點", "").strip()
                summary = r.get("法人說明會擇要訊息", "").strip()
                if not include_invited and INVITED.search(summary):
                    continue  # 券商論壇、海外 Corporate Day 這類受邀場次預設略過
                site = r.get("公司網站是否提供法人說明會相關資訊", "").strip()
                desc = summary + (f"\n公司網站：{site}" if site and site != "無" else "")
                events.append(dict(kind="conf", code=code, date=d, start=start,
                                   title=f"🎤 {code} {name} 法說會", desc=desc, location=place))
    return events


# ---------- 產生 .ics ----------
def esc(s):
    return (str(s).replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\n", "\\n"))


def fold(line):
    """RFC 5545：每行最多 75 bytes，續行以空白開頭。"""
    out, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > 73:
            out.append(cur.decode("utf-8"))
            cur = b" "
        cur += b
    out.append(cur.decode("utf-8"))
    return "\r\n".join(out)


def build_ics(events, cal_name):
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//stock-calendar//alpha factory//ZH-TW",
        "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        f"X-WR-CALNAME:{esc(cal_name)}", f"X-WR-TIMEZONE:{TZ}",
        "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H",
        "BEGIN:VTIMEZONE", f"TZID:{TZ}", "BEGIN:STANDARD", "DTSTART:19700101T000000",
        "TZOFFSETFROM:+0800", "TZOFFSETTO:+0800", "TZNAME:CST", "END:STANDARD", "END:VTIMEZONE",
    ]
    for e in sorted(events, key=lambda x: (x["date"], x["code"], x["kind"])):
        uid = f"{e['kind']}-{e['code']}-{e['date']:%Y%m%d}@stock-calendar"
        lines += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{now}"]
        if e.get("start"):
            end = e["start"] + dt.timedelta(hours=1)
            lines += [f"DTSTART;TZID={TZ}:{e['start']:%Y%m%dT%H%M%S}",
                      f"DTEND;TZID={TZ}:{end:%Y%m%dT%H%M%S}"]
        else:
            lines += [f"DTSTART;VALUE=DATE:{e['date']:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{e['date'] + dt.timedelta(days=1):%Y%m%d}",
                      "TRANSP:TRANSPARENT"]
        lines.append(f"SUMMARY:{esc(e['title'])}")
        if e.get("desc"):
            lines.append(f"DESCRIPTION:{esc(e['desc'])}")
        if e.get("location"):
            lines.append(f"LOCATION:{esc(e['location'])}")
        if e["kind"] == "ex":
            # 除息前一個晚上 20:00 提醒（最後買進日）
            lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{esc(e['title'])}",
                      "TRIGGER:-PT4H", "END:VALARM"]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(l) for l in lines) + "\r\n"


def read_codes(path):
    codes = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        c = line.split("#")[0].strip()
        if c:
            codes.append(c.split()[0])
    return set(codes)


def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="個股事件行事曆產生器")
    ap.add_argument("-s", "--stocks", default=here / "stocks.txt")
    ap.add_argument("-o", "--out", default=here / "stock_events.ics")
    ap.add_argument("--months-ahead", type=int, default=3, help="法說會往後抓幾個月")
    ap.add_argument("--name", default="個股行事曆")
    ap.add_argument("--include-invited", action="store_true",
                    help="法說會也收券商論壇等受邀場次（預設只收公司自辦）")
    a = ap.parse_args()

    codes = read_codes(a.stocks)
    print(f"共 {len(codes)} 檔：{' '.join(sorted(codes))}", file=sys.stderr)
    today = dt.date.today()
    roc = today.year - 1911
    years = [roc - 1, roc] if today.month <= 3 else [roc]
    months = []
    for k in range(-1, a.months_ahead + 1):
        mm = today.month - 1 + k
        months.append((today.year + mm // 12 - 1911, mm % 12 + 1))

    events = fetch_dividends(codes, years)
    have = {(e["kind"], e["code"], e["date"]) for e in events}
    events += [e for e in fetch_twse_preview(codes)
               if (e["kind"], e["code"], e["date"]) not in have]
    events += fetch_conferences(codes, months, a.include_invited)

    # 同一天同一檔同類事件只留一筆（例如同時有普通股和特別股公告）
    uniq = {}
    for e in events:
        uniq.setdefault((e["kind"], e["code"], e["date"], e.get("start")), e)
    events = list(uniq.values())

    Path(a.out).write_text(build_ics(events, a.name), encoding="utf-8")
    print(f"完成：{len(events)} 筆事件 → {a.out}", file=sys.stderr)
    for e in sorted(events, key=lambda x: x["date"]):
        when = e["start"].strftime("%Y-%m-%d %H:%M") if e.get("start") else f"{e['date']}"
        print(f"{when}  {e['title']}")


if __name__ == "__main__":
    main()
