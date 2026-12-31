# Docker 開發環境

一個指令啟動資料庫、migration、後端、前端：

```bash
docker compose --profile full up
```

| 服務 | 網址 |
|------|------|
| 前端 | <http://localhost:5173> |
| 後端 GraphQL | <http://localhost:8000/graphql> |
| PostgreSQL | `localhost:5432` |

第一次啟動要 build image，會花幾分鐘。

> 這是**開發用**的設定（程式碼掛進容器、支援 hot reload），不是正式環境的部署方式。
> 部署還需要處理密鑰、`DEBUG=False`、HTTPS、`adapter-node` 等，不在這份文件的範圍。

## 兩種用法

`docker-compose.yml` 用 [profiles](https://docs.docker.com/compose/how-tos/profiles/) 把服務分成兩組：

```bash
docker compose up -d                 # 只啟動資料庫，後端與前端在本機執行
docker compose --profile full up     # 啟動全部
```

學 GraphQL 時常要下中斷點、改程式、看 SQL log，在本機直接執行比較方便，所以原本的流程保留。
Docker 版適合「先跑起來看看」，或不想在本機安裝 Python 與 Node 的時候。

兩種用法共用同一個資料庫（同一個 volume），可以交替使用。但**不要同時啟動**：
Docker 版的後端與前端會占用 8000 和 5173，本機的就啟動不了。

## 啟動順序

服務之間有先後關係，用 `healthcheck` 和 `depends_on` 的 `condition` 表達：

```
postgres-db ──(可以連線)──▶ migrate ──(成功結束)──▶ backend ──(/health 正常)──▶ frontend
```

| 服務 | 等什麼 | 為什麼 |
|------|--------|--------|
| `migrate` | 資料庫 `service_healthy` | 容器啟動了不代表資料庫可以連線，要等 `pg_isready` 成功 |
| `backend` | `migrate` 的 `service_completed_successfully` | 資料表一律由 alembic 建立，建完才啟動後端 |
| `frontend` | 後端 `service_healthy` | 前端伺服器（SSR）要連得到後端 |

`migrate` 執行 `alembic upgrade head` 後就結束，`docker compose ps -a` 會看到它是 `Exited (0)`，這是正常的。

## 容器之間怎麼連線

最容易搞錯的是「誰連誰、用什麼網址」：

| 誰 | 連到 | 網址 | 設定在哪裡 |
|----|------|------|-----------|
| 瀏覽器 | 後端 | `http://localhost:8000/graphql` | `frontend/.env` 的 `VITE_GRAPHQL_ENDPOINT` |
| 前端容器（SSR） | 後端 | `http://backend:8000/graphql` | `docker-compose.yml` 的 `SSR_GRAPHQL_ENDPOINT` |
| 後端容器 | 資料庫 | `postgres-db:5432` | `docker-compose.yml` 的 `DB_HOST` |

- 瀏覽器跑在你的電腦上，不在 Docker 的網路裡，所以用 `localhost` 加上對外開放的 port。
- 容器裡的 `localhost` 是容器自己。容器之間要用 compose 的**服務名稱**（`backend`、`postgres-db`）。
- `backend/.env` 裡的 `DB_HOST=localhost` 是給本機執行用的；compose 用環境變數把它蓋掉
  （pydantic-settings 的規則是環境變數優先於 `.env` 檔）。

## 常用指令

```bash
# 背景執行
docker compose --profile full up -d

# 看 log
docker compose --profile full logs -f backend

# 灌測試資料
docker compose --profile full exec backend python /scripts/seed-data.py

# 在容器裡跑測試
docker compose --profile full exec backend pytest

# 停止（保留資料）
docker compose --profile full down

# 停止並刪除資料庫的資料與前端的 node_modules
docker compose --profile full down -v

# 改了 requirements.txt 或 package.json 之後要重新 build
docker compose --profile full build
```

## Hot reload

`./backend` 和 `./frontend` 掛進容器，改檔案後：

- 後端：`uvicorn --reload` 偵測到變動自動重啟
- 前端：vite 的 HMR 直接更新瀏覽器

前端有三個目錄用 volume 留在容器這一側，不寫回主機：

| 目錄 | 原因 |
|------|------|
| `node_modules` | 含有依作業系統編譯的套件，主機和容器不能共用 |
| `.houdini`、`.svelte-kit` | 產生出來的檔案，避免和本機執行時的版本互相覆蓋 |

所以新增 npm 套件後要重新 build image（或 `docker compose --profile full down -v` 後重來），
光改主機上的 `package.json` 容器裡不會自動安裝。

## 限制：後端只能跑一個

訂閱（Subscription）的事件存在後端程序的記憶體裡，多個 worker 或多個容器之間收不到彼此的事件。
所以 `backend` 不能 `--scale`，`uvicorn` 也不能加 `--workers`。
要擴充得改用 Redis 之類的外部 Pub/Sub，見 [Subscription 指南](./subscription-guide.md) 的「限制與擴展方案」。

## 疑難排解

**port 已被占用（`address already in use`）**
本機已經有服務在用 5432、8000 或 5173，先把它們停掉。

**`migrate` 失敗：`relation "..." already exists`**
資料庫的資料表不是 alembic 建的（例如以前用 `DEBUG=True` 啟動後端時由 `create_all` 建立），
所以沒有版本紀錄。這是開發資料的話，最簡單的做法是清掉重來：

```bash
docker compose --profile full down -v
docker compose --profile full up
```

**前端改了 schema 相關的東西沒有反應**
後端的 GraphQL schema 有變動時，要重新匯出 `frontend/schema.graphql`。
後端容器裡看不到 `frontend/` 目錄，這個指令要在本機執行（不需要資料庫）：

```bash
cd backend && python3 ../scripts/export-schema.py
```
