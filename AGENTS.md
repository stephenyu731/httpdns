# AGENTS.md

## 專案

自建 HTTPDNS：以 JSON API 提供 DNS 解析。`GET /v1/resolve` 需要 Bearer token，上游 DNS 只能由維運者在 `unbound/unbound.conf` 設定。部署方式為 Docker Compose：`api`（FastAPI）→ `unbound`；`api` 直接發佈到 host 的 8000 埠，目前沒有 TLS 終止層（明文 HTTP）。`api` 容器目前以 root 執行，以直接寫入 root-owned 的 `./data/api`。

## 目錄

- `docker-compose.yml`、`.env.example`：部署設定；`.env` 由部署者自行建立，不進 git
- `unbound/Dockerfile`、`unbound/unbound.conf`：上游、ECS、快取、存取控制
- `api/Dockerfile`、`api/requirements.txt`、`api/app/`：FastAPI 服務與 token CLI
- `data/api/clients.json`：token hash，由 CLI 建立
- `data/` 是唯一執行期資料目錄，不進 git；沒有 named volume

## 常用指令

```bash
# 設定與啟動（.env 為選用，未設定時使用 compose 預設值）
cp .env.example .env
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f --tail=100 api unbound
docker compose port api 8000

# API token 管理（在 api 容器內執行）
docker compose exec -T api python -m app.cli add-client --name phone
docker compose exec -T api python -m app.cli list [--json]
docker compose exec -T api python -m app.cli rotate --name phone
docker compose exec -T api python -m app.cli disable --name phone
docker compose exec -T api python -m app.cli enable --name phone

# 上游設定
docker compose run --rm unbound unbound-checkconf
docker compose restart unbound
```

## 不變條件

- API 只有 `GET /v1/resolve` 與 `GET /healthz`；不要暴露 `/docs`、`/redoc`、`openapi.json`。
- Token 只接受 `Authorization: Bearer <token>`；不可放進 query string。`clients.json` 只存 SHA-256，明文 token 只在建立或 rotate 時顯示一次。
- 上游只能從 `unbound/unbound.conf` 的 `forward-zone` 設定；不要新增 `upstream=`、`dns=` 或 `server=` 參數。
- 不發布 Unbound 的 53 埠；`access-control` 的網段必須與 compose 的 subnet 一致。
- 持久化資料只放 `./data`；不要改用 named volume。`api` 容器以 root 執行（`api/Dockerfile` 不設 `USER`），`data/api` 不需特定 owner；不要無故加回非 root UID，否則 root-owned `./data/api` 會無法寫入，若改回非 root 需同步處理資料權限與文件。
- 不記錄 token 或 client IP；不要開啟 uvicorn access log。
- `api` 與 `unbound` 的 Docker log 使用 `json-file`，`max-size: "10m"`、`max-file: "3"`；不要改成無上限。
- `HDNS_TTL_MIN`／`HDNS_TTL_MAX` 應與 Unbound 的 `cache-min-ttl`／`cache-max-ttl` 保持一致。
- `.env`、`data/` 不得 commit；不要把 `.env` 或 `clients.json` 加入版控。
- 變更環境變數時，同步更新 `docker-compose.yml`、`.env.example` 與 `api/app/config.py`。
- 保持現有錯誤格式 `{"detail": "..."}` 與 HTTP 狀態碼約定（400/401/429/502/503/504）。
- `api` 直接以明文 HTTP 對外；不要信任 `X-Forwarded-For`，ECS 只使用查詢參數 `client_ip`。不要假設請求經過 TLS 終止層；若日後加入 TLS 入口（README 有 nginx 範例），需同步更新安全邊界與文件。
- `HTTPDNS_DOMAIN` 已不再使用；不要重新引入 Caddy。

## 驗證

目前沒有自動化測試。修改後至少執行：

```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose port api 8000
docker compose exec -T api id
curl -sS "http://127.0.0.1:8000/healthz"
curl -sS -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:8000/v1/resolve?host=example.com"
```

`api` 目錄在 Windows 或沒有 Docker/Python 的環境無法完整驗證；不要在未實際執行的情況下宣稱已通過建置或部署測試。

已知行為差異：缺少 `host` 參數時 FastAPI 回 422（`host` 在程式內宣告為必填 Query）；錯誤表只列出 400 類錯誤。修改此行為時需同步調整 API 規格。
