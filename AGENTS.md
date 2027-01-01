# AGENTS.md

## 專案

自建 HTTPDNS：以 JSON API 提供 DNS 解析。`GET /v1/resolve` 需要 Bearer token；預設上游 DNS 只能由維運者在 `unbound/unbound.conf` 設定，單次請求可用 `dns=<IP>` 指定其他 DNS server。部署方式為 Docker Compose：單一 `api` container（FastAPI + Unbound，以 supervisor 管理），`api` 僅發佈到 host 的 `127.0.0.1:8000`，目前沒有 TLS 終止層（明文 HTTP）。`api` container 以 root 執行，以直接寫入 root-owned 的 `./data/api`。

## 目錄

- `docker-compose.yml`、`.env.example`：部署設定；`.env` 由部署者自行建立，不進 git
- `unbound/unbound.conf`：上游、ECS、快取、存取控制（唯讀掛入 `api` container）
- `api/Dockerfile`、`api/supervisord.conf`、`api/requirements.txt`、`api/app/`：FastAPI、Unbound 與 token CLI 的單一 image
- `data/api/clients.json`：token hash，由 CLI 建立
- `data/` 是唯一執行期資料目錄，不進 git；沒有 named volume

## 常用指令

```bash
# 設定與啟動（.env 為選用，未設定時使用 compose 預設值）
cp .env.example .env
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f --tail=100 api
docker compose port api 8000

# API token 管理（在 api 容器內執行）
docker compose exec -T api python -m app.cli add-client --name phone
docker compose exec -T api python -m app.cli list [--json]
docker compose exec -T api python -m app.cli rotate --name phone
docker compose exec -T api python -m app.cli disable --name phone
docker compose exec -T api python -m app.cli enable --name phone

# 上游設定
docker compose exec -T api unbound-checkconf
docker compose restart api
```

## 不變條件

- API 只有 `GET /v1/resolve` 與 `GET /healthz`；不要暴露 `/docs`、`/redoc`、`openapi.json`。
- Token 只接受 `Authorization: Bearer <token>`；不可放進 query string。`clients.json` 只存 SHA-256，明文 token 只在建立或 rotate 時顯示一次。
- 預設上游只能從 `unbound/unbound.conf` 的 `forward-zone` 設定。`GET /v1/resolve` 的 `dns` 參數只接受 IP literal（IPv4／IPv6），port 固定 53，該次查詢直接送往指定 IP（不經 Unbound cache）；不要讓 `dns` 接受 hostname、port 或 DoT URL，也不要新增 `upstream=`／`server=` 參數。
- `dns` 參數在 `HDNS_ALLOW_PRIVATE_DNS=0`（預設）時必須拒絕 private／loopback／link-local／multicast／reserved／unspecified IP；只有設為 `1` 才允許內網 DNS。
- 不發布 Unbound 的 53 埠；Unbound 只綁 container 內的 `127.0.0.1:53`，`access-control` 僅允許 loopback（`127.0.0.0/8`）。
- API host port 固定為 `127.0.0.1:8000:8000`，不要改成 `0.0.0.0` 直接對外；外部存取走 nginx 或 SSH tunnel／VPN。
- 不使用包含 Unbound 的獨立 service；Unbound 與 FastAPI 同在 `api` container，由 `supervisord.conf` 管理；`HDNS_UNBOUND_HOST` 固定為 `127.0.0.1`。
- 持久化資料只放 `./data`；不要改用 named volume。`api` 容器以 root 執行（`api/Dockerfile` 不設 `USER`），`data/api` 不需特定 owner；不要無故加回非 root UID，否則 root-owned `./data/api` 會無法寫入，若改回非 root 需同步處理資料權限與文件。
- 不記錄 token 或 client IP；不要開啟 uvicorn access log。
- `api` container 的 Docker log 使用 `json-file`，`max-size: "10m"`、`max-file: "3"`；不要改成無上限。
- Compose 維持 `no-new-privileges`，不加 `privileged`、Docker socket 或 host network；目前資源上限為 1 CPU／512MB。
- `HDNS_TTL_MIN`／`HDNS_TTL_MAX` 應與 Unbound 的 `cache-min-ttl`／`cache-max-ttl` 保持一致。
- `.env`、`data/` 不得 commit；不要把 `.env` 或 `clients.json` 加入版控。
- 變更環境變數時，同步更新 `docker-compose.yml`、`.env.example` 與 `api/app/config.py`。
- 保持現有錯誤格式 `{"detail": "..."}` 與 HTTP 狀態碼約定（400/401/429/502/503/504）。
- `api` 僅在本機介面提供明文 HTTP；外部需經 nginx 或其他 TLS 入口。不要信任 `X-Forwarded-For`，ECS 只使用查詢參數 `client_ip`。不要假設請求經過 TLS 終止層；若日後加入 TLS 入口（README 有 nginx 範例），需同步更新安全邊界與文件。
- `HTTPDNS_DOMAIN` 已不再使用；不要重新引入 Caddy。

## 驗證

目前沒有自動化測試。修改後至少執行：

```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose port api 8000
docker compose exec -T api id
docker compose exec -T api unbound-checkconf
curl -sS "http://127.0.0.1:8000/healthz"
curl -sS -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:8000/v1/resolve?host=example.com"
curl -sS "http://127.0.0.1:8000/v1/resolve?host=example.com&dns=8.8.8.8" \
  -H "Authorization: Bearer <token>"
curl -sS -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:8000/v1/resolve?host=example.com&dns=10.0.0.53" \
  -H "Authorization: Bearer <token>"
```

`api` 目錄在 Windows 或沒有 Docker/Python 的環境無法完整驗證；不要在未實際執行的情況下宣稱已通過建置或部署測試。

已知行為差異：缺少 `host` 參數時 FastAPI 回 422（`host` 在程式內宣告為必填 Query）；錯誤表只列出 400 類錯誤。修改此行為時需同步調整 API 規格。
