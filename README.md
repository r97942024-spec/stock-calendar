# 個股事件行事曆

`stock_calendar.py` 從公開資訊觀測站和證交所抓清單中個股的事件，產生 iPhone 行事曆可匯入或訂閱的 `stock_events.ics`。

| 圖示 | 事件 | 來源 | 形式 |
|---|---|---|---|
| 💰 | 除息交易日（含每股現金股利，前一晚 20:00 提醒） | 觀測站 t108sb27、證交所除權除息預告表 | 全天 |
| 🏦 | 現金股利發放日 | 觀測站 t108sb27 | 全天 |
| 📈 | 除權交易日（有配股時才有） | 觀測站 t108sb27 | 全天 |
| 🎤 | 法說會（時間、地點、摘要） | 觀測站 t100sb02_1 | 1 小時 |

上市、上櫃都支援。法說會預設略過「受邀參加券商論壇、海外 Corporate Day」這類場次，加 `--include-invited` 可全收。

## 使用

```bash
pip install pandas lxml
# 編輯 stocks.txt，一行一個代號
python3 stock_calendar.py            # 產生 stock_events.ics
python3 stock_calendar.py --months-ahead 6 --include-invited
```

## 放到 iPhone

- **一次匯入**：把 .ics 用 AirDrop、郵件或 iCloud 雲碟傳到 iPhone，點開後選「加入全部」，建議新增成獨立的行事曆。之後重新匯入會重複，所以適合偶爾更新。
- **訂閱（自動更新）**：把 .ics 放上一個網址，iPhone「設定 → App → 行事曆 → 行事曆帳號 → 加入帳號 → 其他 → 加入已訂閱的行事曆」貼上網址。iOS 大約每幾小時到一天重抓一次，事件的 UID 固定，所以不會重複。網址的託管方式待決定。

## 注意

- 觀測站舊站（mopsov）只支援較舊的 TLS 加密方式，程式裡已放寬 Python 的 SSL 設定才連得上。
- 觀測站對連續查詢敏感，程式每次查詢間隔 1.5 秒；一次執行約 1 分鐘。
- 公告日期會隨公司更新，例如董事會後才公告發放日，所以要定期重跑。
