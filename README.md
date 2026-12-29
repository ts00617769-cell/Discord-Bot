# 波拉西亞戰記 Discord 戰情雷達與資料管線

[![CI](https://github.com/ts00617769-cell/Discord-Bot/actions/workflows/ci.yml/badge.svg)](https://github.com/ts00617769-cell/Discord-Bot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.12-3776AB?logo=python&logoColor=white)
![discord.py](https://img.shields.io/badge/discord.py-2.5-5865F2?logo=discord&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20%2B%20RW%2FRO%20Split-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/tests-221%20passed%20%7C%2078%25%20core%20cov-brightgreen)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

一套以 **Python `asyncio` + `discord.py` + SQLite** 建置的非同步戰情資料管線與 Discord Bot：每 10 分鐘多伺服器快照擷取、練功時速異常偵測、跨服改名／轉服追蹤（Entity Resolution）、據點稅收掃描，以及戰情室自動化巡檢與娛樂指令。

> 資料來源：[Wars of Prasia 官網](https://warsofprasia.beanfun.com/) 公開 Ranking / Territory API（非官方旅團自用工具）。

---

## 核心工程亮點（Engineering Highlights）

- **高可靠性非同步資料管線**：[`services/beanfun_http.py`](services/beanfun_http.py) 與 [`services/ranking_api.py`](services/ranking_api.py) 統一控管 Semaphore 併發限流、指數退避重試與 Bounded LRU + TTL 快取，並以「快照品質門檻」（總榜成功且合併人數達標）阻擋 API 局部殘缺造成假轉服警報。
- **跨服實體比對（Entity Resolution）**：[`services/player_search_engine.py`](services/player_search_engine.py) 與 [`services/transfer_detect.py`](services/transfer_detect.py) 結合經驗值軌跡、討伐等級、職業相容性、因果時間窗與官方轉服／轉職活動期，追蹤角色改名與跨服移動，並將查詢結果的「正確／錯誤」回饋持久化至 `search_feedback` 資料表供準確率追蹤。
- **SQLite 長跑效能與鎖庫治理**：[`db/connection.py`](db/connection.py) 與 [`db/schema.py`](db/schema.py) 採用 WAL 模式、寫入連線（`asyncio.Lock` 串行化）與唯讀連線（URI `mode=ro`）分離、版本化 Schema Migration（v10）、`player_profile` denormalized 統計表、覆蓋索引，以及每日凌晨 04:15 時間盒分批資料瘦身，避免低 I/O 環境下發生 `database is locked`。
- **單例保護與 Fail-Closed 安全設計**：跨平台 OS 檔案鎖（[`.bot.lock`](db/singleton_lock.py)）＋資料庫層指令去重（[`services/cmd_dedupe.py`](services/cmd_dedupe.py)）防止雙開與重複回覆；必要模組掛載失敗拒絕半殘啟動；機密指令白名單採 **fail-closed**（未設定即全拒絕，並自動檢查討論串／論壇父頻道）。
- **完全解耦與自動化品質保證**：核心業務全部抽離至 `services/` 與 `db/`（不依賴 Discord 物件），提供 **30 支測試檔、221 個無外部依賴單元測試**（核心層 `services/` + `db/` 覆蓋率 **78%**），並透過 GitHub Actions 在 Python 3.10 / 3.12 上執行 `ruff`、`mypy`（核心層嚴格模式）與 `pytest --cov`。

---

## 系統架構

```mermaid
flowchart LR
    API["Beanfun Ranking / Territory API"] --> HTTP["BeanfunClient<br/>Semaphore / Retry / Bounded LRU Cache"]
    HTTP --> Ranking["RankingClient<br/>多服總榜 + 職業榜合併與品質判定"]
    Ranking --> Tracker["ExpTracker (10m Loop)"]

    Tracker -->|"asyncio.Lock 串行寫入"| DBW["SQLite WAL (RW)<br/>exp_history / player_profile / dedupe"]
    DBW -.->|"URI mode=ro"| DBR["SQLite (RO)<br/>重查詢專用連線"]

    DBR --> Search["PlayerSearchEngine<br/>改名與跨服實體比對"]
    DBR --> Alerts["Overspeed & Transfer<br/>異常偵測 + 去重"]
    DBW --> Maint["WarRoom 維護排程<br/>時間盒瘦身 + 每週健康摘要"]

    Search --> Cogs["Discord Cogs & Hybrid Commands<br/>fail-closed 白名單 + cmd_dedupe"]
    Alerts --> Cogs
    Maint --> Cogs
    Cogs --> Discord["Discord 戰情室與公開頻道"]
```

---

## 設計權衡（Design Trade-offs）

| 面向 | 設計選擇 | 背後考量與取捨 |
|------|----------|----------------|
| **儲存引擎** | SQLite（WAL + RW/RO 分離）而非獨立 PostgreSQL | 鎖定單機低維運與單檔備份；透過 `asyncio.Lock` 串行寫入、URI `mode=ro` 唯讀重查詢與 OS 檔案鎖（`.bot.lock`）確保單例一致性，明確取捨橫向多實例擴展。 |
| **查詢加速** | `player_profile` Denormalized 摘要表＋覆蓋索引 | 避免 `!尋人` 每次全表掃描歷史快照；以寫入端增量維護換取秒級查詢，並提供啟動就緒檢核與 `!重建履歷`／離線重建機制保持一致。 |
| **資料清理** | 凌晨時間盒分批刪除＋離線 `VACUUM` | 線上排程設時間盒與批次上限，避免長交易卡死每 10 分鐘快照寫入；需要全表重排的 `VACUUM` 抽離至離線 CLI（`cleanup_db.py`）執行。 |
| **轉服防誤報** | 快照品質門檻＋官方活動時間窗 | 單服總榜成功且人數達標才計入完整快照，搭配官方領域轉移／轉職時間窗收斂候選，避免外部 API 局部失敗造成假警報。 |

---

## 專案結構

| 路徑 | 職責 |
|------|------|
| [`bot.py`](bot.py) | 啟動生命週期、單例檔案鎖、共用 HTTP Session／DB 連線、指令去重、關鍵模組檢核 |
| [`cogs/`](cogs/) | Discord 指令與 `tasks.loop` 背景排程（11 個模組） |
| [`services/`](services/) | 與 Discord 解耦的核心領域邏輯（HTTP、排名、測速、轉服偵測、尋人引擎、保留視窗） |
| [`db/`](db/) | SQLite PRAGMA 調校、讀寫分離連線、版本化 Schema Migration（v10）與檔案鎖 |
| [`cleanup_db.py`](cleanup_db.py) | 離線資料瘦身、VACUUM、建索引與履歷重建工具（支援 `--dry-run`／`--for-search`） |
| [`game_data.py`](game_data.py) | `SERVER_MAP`、時空縫隙首領時段常數 |
| [`tests/`](tests/) | 30 支測試檔（221 個測試案例，無需連 Discord／官網） |
| [`Dockerfile`](Dockerfile) / [`compose.example.yaml`](compose.example.yaml) | 非 `root` 容器映像與 Docker Compose 部署範例 |

---

## 快速開始

### 需求
- Python **3.10+**（CI 驗證 3.10 與 3.12）
- Discord Bot 開啟 **Message Content Intent**（不需 Members Intent）

### 本機執行

```bash
pip install -r requirements.txt
cp .env.example .env   # Windows: copy .env.example .env
# 編輯 .env 填入 DISCORD_TOKEN 與頻道 ID
python bot.py
```

### Docker Compose

```bash
cp .env.example .env
cp compose.example.yaml compose.yaml
docker compose up -d --build
```

容器預設以非 `root` 使用者（`appuser`, UID 1000）執行，資料掛載於 `/data/prasia_data.db`。

---

## 功能與指令一覽

前綴為 `!`；`尋人`／`排名`／`測速` 另支援 Hybrid Slash Commands。

### 機密戰情指令（限 `ALLOWED_COMMAND_CHANNELS`，支援討論串／論壇父頻道）

| 指令 | 說明 |
|------|------|
| `!機密指令` | 機密操作手冊 |
| `!排名 [數量] [伺服器] [職業…]` | 即時經驗排名；可對應職業時僅打單一職業榜 |
| `!測速 [數量] [伺服器]` | 依 10 分鐘快照計算練功時速 |
| `!警報 開 [數量] [伺服器] [旅團名稱]` / `!警報 關` | 指定伺服器與旅團之自動超速警報（設定持久化至 DB） |
| `!尋人 [名稱] [伺服器?]` | 依經驗軌跡與官方轉移窗追蹤改名／跨服，附正確性回饋按鈕（寫入 `search_feedback`） |
| `!轉服掃描` / `!移民清單` / `!抓包` | 全庫因果時間窗特徵碰撞掃描 |
| `!測試轉移警報` | 驗證轉服警報頻道設定 |

### 公開與擁有者指令

| 權限 | 指令 | 說明 |
|------|------|------|
| 公開 | `!指令`、`!討伐`、`!稅收 [數量] [伺服器]`、`!時空` | 公開手冊、跨服討伐重排、據點鑽石／紅寶稅收、首領時段 |
| 公開 | `!鍊成 [階級]`、`!塔羅`、`!星座 [星座]`、`!測驗` | 四合一鍊成模擬、每日塔羅、科技紫微網星座快取、即時心理測驗 |
| 擁有者 | `!定時測驗` / `!測試開獎`、`!重建履歷 [全量]`、`!伺服器檢查` | 盲投控制、重建 `player_profile` denorm、對 `SERVER_MAP` 探活 |

### 自動背景排程

| 排程 | 頻率 | 行為 |
|------|------|------|
| 經驗快照 | 每 10 分鐘 | 抓各服總榜＋職業榜寫入 `exp_history`，失效尋人快取 |
| 超速巡檢 | 每 10 分鐘 | 針對指定伺服器與旅團巡檢，區間去重避免洗版 |
| 轉服偵測 | 每 10 分鐘 | 達品質門檻才觸發比對，並定期清理過期 `transfer_missing` 佇列 |
| Boss 提醒 | 每 1 分鐘 | 召喚前 10 分鐘內 `@everyone`，重啟錯過時於剩餘分鐘補送且 DB 去重 |
| 每日盲投 | 依設定時段 | 依 `QUIZ_POST_TIME`／`QUIZ_REVEAL_TIME` 發布與開獎，重啟自動復原投票 |
| DB 瘦身維護 | 每日 04:15 | 時間盒分批刪除保留窗外資料，錯開整點快照；不於線上執行 VACUUM |
| 健康摘要 | 每週日 09:00 | 彙報資料表筆數、最近快照、索引與 denorm 覆蓋狀態至戰情室 |

---

<details>
<summary><strong>環境變數與資料庫維運細節（點擊展開）</strong></summary>

### 環境變數摘要（完整說明見 [`.env.example`](.env.example)）

| 變數 | 必填 | 說明 |
|------|------|------|
| `DISCORD_TOKEN` | 是 | Discord Bot Token |
| `ALLOWED_COMMAND_CHANNELS` | 是 | 機密指令白名單頻道 ID（逗號分隔；**留空＝全拒絕**） |
| `EXP_ALERT_CHANNEL_ID` | 建議 | 超速警報頻道 ID |
| `TRANSFER_ALERT_CHANNEL_ID` | 選填 | 轉服／改名警報頻道 ID |
| `BOSS_REMINDER_CHANNEL_ID` | 建議 | 時空縫隙 Boss 提醒頻道 ID |
| `QUIZ_CHANNEL_ID` | 建議 | 每日盲投測驗頻道 ID |
| `WAR_ROOM_CHANNEL_ID` | 選填 | 戰情室日誌／錯誤／每週健康摘要頻道 |
| `DB_PATH` | 選填 | SQLite 路徑（預設 `prasia_data.db`，建議放本機 SSD） |
| `SKIP_DB_QUICK_CHECK` | 選填 | 設 `1` 略過啟動 `PRAGMA quick_check`（大庫／NAS 建議） |
| `RANKING_CACHE_TTL` | 選填 | Ranking API 成功快取秒數（預設 `45`；`0`＝關閉） |
| `SHOW_HOST_IN_PRESENCE` | 選填 | 設 `1` 時於 Discord 狀態列附加主機名與 PID（預設關閉） |

### 離線資料庫壓縮與索引維護

執行 `cleanup_db.py` 前請先停止 bot（偵測到 `.bot.lock` 佔用會拒絕執行）：

```bash
python cleanup_db.py --for-search --dry-run   # 預覽尋人導向瘦身範圍
python cleanup_db.py --for-search             # 刪除、VACUUM 並重建尋人索引與 player_profile
python cleanup_db.py --build-indexes          # 僅離線建立索引
python cleanup_db.py --wipe-history           # 清空歷史表含 transfer_missing（慎用）
```

> 低 I/O／NAS 環境維運建議：同一 `DB_PATH` 僅執行單一實例、將 `DB_PATH` 置於本機 SSD（NAS 僅作備份目標）、大庫啟用 `SKIP_DB_QUICK_CHECK=1`。

</details>

---

## 開發、測試與 CI

```bash
pip install -r requirements-dev.txt
ruff check .
python -X utf8 -m mypy services db bot.py cogs cleanup_db.py
pytest -q --cov=services --cov=db --cov-report=term-missing
```

GitHub Actions（[`.github/workflows/ci.yml`](.github/workflows/ci.yml)）於每次 Push / PR 自動在 Python **3.10** 與 **3.12** 執行上述全部檢查。

---

## 授權與免責聲明

本專案採用 [MIT License](LICENSE) 授權。本專案為非官方旅團輔助工具，與遊戲橘子／官方無關；所有戰況資料均來自官網公開 API，使用時請遵守 Discord 與遊戲服務條款。
