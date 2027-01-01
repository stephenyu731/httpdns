# HTTPDNS

自建 HTTPDNS：以 JSON API 提供 DNS 解析。API 需要 Bearer token 認證；預設上游 DNS 由維運者在 `unbound/unbound.conf` 設定，單次請求可用 `dns` 參數指定其他 DNS IP。服務以 Docker Compose 部署為單一 container（FastAPI + Unbound），API 僅發佈在 host 的 `127.0.0.1:8000`，所有執行期資料放在 `./data`。

> 本專案定義的是自有的 JSON API，不保證與阿里雲、騰訊雲等廠商的 HTTPDNS SDK 或 URL 格式相容。
>
> 目前沒有 TLS 終止層，API 以明文 HTTP 提供服務，Bearer token 會以明文傳輸。請只在可信任網路或 VPN 使用，或自行在前面加上 TLS 反向代理。

## 架構

```text
Client（本機）或 nginx 反向代理
      │ HTTP 127.0.0.1:8000（Authorization: Bearer <token>）
      ▼
┌────────────────────────────────────┐
│ api container                      │
│  ┌──────────────────────────────┐  │
│  │ FastAPI :8000                │  │  認證、參數驗證、速率限制
│  └──────────────┬───────────────┘  │
│                 │ 127.0.0.1:53     │
│  ┌──────────────▼───────────────┐  │
│  │ unbound（僅 container loopback）│  │  快取、ECS 轉發
│  └──────────────┬───────────────┘  │
└─────────────────┼──────────────────┘
                  ▼
forward-zone "." → 維運者指定的上游 DNS
```

- `api`：唯一服務，host `127.0.0.1:8000` 映射到容器 8000；提供 `GET /healthz` 與 `GET /v1/resolve`。
- `unbound`：與 API 在同一個 container 內，只監聽 `127.0.0.1:53`；不發佈到 host。
- 上游位址與分流規則只在 `unbound/unbound.conf` 設定。

## 快速開始

需要 Docker Engine 與 Docker Compose plugin，不需要網域或 TLS 憑證。

```bash
# 1) 設定上游（.env 為選用，未設定時使用 compose 預設值）
cp .env.example .env
$EDITOR unbound/unbound.conf       # 設定 forward-addr

# 2) 建立並啟動
docker compose config
docker compose up -d --build
docker compose ps

# 3) 建立 API 用戶端；token 只顯示一次
docker compose exec -T api python -m app.cli add-client --name phone

# 4) 驗證
curl -sS "http://127.0.0.1:8000/healthz"
curl -sS "http://127.0.0.1:8000/v1/resolve?host=example.com&type=A" \
  -H "Authorization: Bearer <token>"
```

預設只允許 host 本機存取 `127.0.0.1:8000`；外部 client 需透過 SSH tunnel、VPN，或依下方範例加上 nginx 反向代理。

## 使用 nginx 作為 TLS 入口（選用）

`api` 容器以 root 執行，因此可直接寫入 root-owned 的 `./data/api`，不需要手動 `chown`。若要在前面加上 nginx，最小設定如下（假設 nginx 在 host、憑證路徑請自行替換）：

```nginx
server {
    listen 80;
    server_name hdns.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    server_name hdns.example.com;

    ssl_certificate     /etc/ssl/hdns.example.com/fullchain.pem;
    ssl_certificate_key /etc/ssl/hdns.example.com/privkey.pem;

    access_log off;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

- Compose 預設已把 API 綁在 `127.0.0.1:8000`，host nginx 可直接 `proxy_pass http://127.0.0.1:8000;`；若 nginx 是另一個容器，讓它加入同一個 Compose network，並改用 `proxy_pass http://api:8000;`。
- `X-Forwarded-For` 以 `$remote_addr` 覆寫，避免保留 client 偽造的內容；`Authorization` 預設會轉發。API 目前不使用 `X-Forwarded-For`，ECS 只來自查詢參數 `client_ip`。
- nginx 若在 CDN 後面，請先設定 `real_ip` 再使用 `$remote_addr`。
- `access_log off` 是為了維持不記錄 client IP；若需要 access log，請自行遮蔽 IP 與 query。
- 若只是內網 HTTP 測試，可移除 TLS 與 80 redirect，只保留 `listen 80` 的 proxy 區塊。

## 設定

`.env.example`：

```dotenv
HDNS_DNS_TIMEOUT=5.0
HDNS_RATE_LIMIT_PER_MIN=120
HDNS_TTL_MIN=30
HDNS_TTL_MAX=3600
# 是否允許 API 的 dns 參數指定內網／loopback IP（0=否，1=是）
HDNS_ALLOW_PRIVATE_DNS=0
```

- `HDNS_DNS_TIMEOUT`：查詢 DNS 上游的逾時秒數，預設 `5.0`；可在 `.env` 覆寫，修改後執行 `docker compose up -d` 重建 container 才會生效。UDP 與 TC 後的 TCP fallback 各自套用此 timeout，最壞情況約為兩倍。
- `HDNS_RATE_LIMIT_PER_MIN`：每個 client 每分鐘上限；設為 `0` 表示不限。
- `HDNS_TTL_MIN`／`HDNS_TTL_MAX`：回傳 TTL 的上下界；應與 `unbound.conf` 的 `cache-min-ttl`／`cache-max-ttl` 一致。
- `HDNS_ALLOW_PRIVATE_DNS`：`0` 時拒絕 `dns` 參數指定 private／loopback／link-local／multicast／reserved IP；設為 `1` 才允許（可用於內網 DNS）。

### 上游 DNS

在 `unbound/unbound.conf` 的 `forward-zone` 設定，例如：

```ini
forward-zone:
    name: "."
    forward-addr: 1.1.1.1
    forward-addr: 1.0.0.1
```

DoT 寫法：

```ini
forward-zone:
    name: "."
    forward-tls-upstream: yes
    forward-addr: 1.1.1.1@853#cloudflare-dns.com
    forward-addr: 1.0.0.1@853#cloudflare-dns.com
```

修改後執行：

```bash
docker compose exec -T api unbound-checkconf
docker compose restart api
```

`unbound.conf` 以唯讀方式掛載進 container；重新啟動 container 會同時重啟 API 與 Unbound。若要只重啟 Unbound，可在 container 內執行 `supervisorctl restart unbound`。

`unbound.conf` 的 `forward-addr` 只能是 IP 位址。未帶 `dns` 參數時，所有查詢都走這裡指定的預設上游並使用 Unbound cache；帶 `dns=<IP>` 時，該次查詢直接送往指定的 DNS IP（port 53），不經過 Unbound 的 forward-zone 或 cache。詳見下方 API 章節。

## API

Base URL（host 本機）：`http://127.0.0.1:8000`；若經 nginx TLS 入口則為 `https://<domain>`。

### `GET /healthz`

健康檢查，不需 token。回傳 `{"status": "ok"}`。

### `GET /v1/resolve`

需要標頭：

```http
Authorization: Bearer hdns_...
```

查詢參數：

| 參數 | 必填 | 說明 |
|---|---|---|
| `host` | 是 | 域名；支援 Unicode／punycode，不可為 IP 字面值，長度 ≤ 253 |
| `type` | 否 | `A`（預設）、`AAAA`、`CNAME`、`TXT`、`MX`、`NS`、`SRV`、`PTR`、`CAA` |
| `client_ip` | 否 | 使用者端 IP，用於 ECS；未帶時不送 ECS |
| `dns` | 否 | 指定查詢的 DNS server IP（IPv4／IPv6 literal，port 固定 53）；未帶時走 Unbound 預設上游。非公開 IP 預設拒絕，需 `HDNS_ALLOW_PRIVATE_DNS=1` |

指定上游範例：

```bash
curl -sS "http://127.0.0.1:8000/v1/resolve?host=example.com&type=A&dns=8.8.8.8" \
  -H "Authorization: Bearer $TOKEN"
```

指定 `dns` 時，該次查詢直接送往指定 IP，**不經過 Unbound cache**，但仍套用 ECS option（若有 `client_ip`）與 TTL 上下限。`dns` 不接受 hostname、`ip:port` 或 DoT URL。

成功回應範例：

```json
{
  "host": "example.com",
  "type": "A",
  "rcode": "NOERROR",
  "ttl": 300,
  "ips": ["93.184.216.34"],
  "records": [
    {
      "name": "example.com",
      "type": "A",
      "ttl": 300,
      "data": "93.184.216.34"
    }
  ]
}
```

- `rcode` 只會是 `NOERROR` 或 `NXDOMAIN`。
- `ttl` 由答案的最小 TTL（negative answer 使用 SOA minimum）計算，並夾在 `HDNS_TTL_MIN`～`HDNS_TTL_MAX`。
- `ips` 只在 `type` 為 `A`／`AAAA` 時包含同型別記錄。
- `records` 保留完整 answer（含 CNAME）。
- API 不採用 `X-Forwarded-For`；ECS 只來自查詢參數 `client_ip`。

錯誤格式為 `{"detail": "..."}`：

| HTTP | 情境 |
|---|---|
| 400 | `host` 不合法、IP literal、`type` 不支援、`client_ip` 格式錯誤、`dns` 不是 IP literal（`invalid dns server`）或為不允許的 IP（`dns server not allowed`） |
| 401 | 缺少 Bearer token、token 無效或已停用 |
| 429 | 超過速率限制，附 `Retry-After: 60` |
| 502 | 上游回 SERVFAIL／REFUSED／FORMERR，或 DNS 查詢失敗 |
| 503 | `clients.json` 尚未建立或無法解析 |
| 504 | 查詢 DNS 上游逾時 |

## Token 管理

`data/api/clients.json` 只儲存 token 的 SHA-256；明文 token 只在建立或 `rotate` 時輸出一次。

```bash
docker compose exec -T api python -m app.cli add-client --name phone --note "iPhone"
docker compose exec -T api python -m app.cli list
docker compose exec -T api python -m app.cli list --json
docker compose exec -T api python -m app.cli rotate --name phone
docker compose exec -T api python -m app.cli disable --name phone
docker compose exec -T api python -m app.cli enable --name phone
```

`clients.json` 更新後 api 依檔案 mtime 自動重新載入，不需重啟。若 api 回 `503 token store not initialised`，先執行 `add-client`。

## 資料與備份

```text
data/
└── api/clients.json      # token hash（CLI 建立）
```

- `./data` 是唯一持久化目錄；所有 volume 都是 bind mount，沒有 named volume。
- `api` 容器以 root 執行，`./data/api` 不需特定 owner；CLI 建立的 `clients.json` 會由 root 擁有（權限 `0600`）。
- `.env` 與 `data/` 不進 git。
- 備份：`tar czf "httpdns-data-$(date +%F).tgz" data/`。備份含 token hash，請視同機密保管；備份需以可讀取 `data/` 的權限執行（目前通常為 root）。

## Client 注意事項

- token 放 `Authorization` header，不要放進 URL 或原始碼；使用平台安全儲存。
- API 目前是明文 HTTP；token 等於密碼，請勿在不可信任網路直接傳送。
- 依回應的 `ttl` 快取 `ips`；收到 5xx 時 fallback 到系統 DNS 或重試，不要把 5xx 寫入負快取。
- 若 request 使用 `dns` 參數，client 端 cache key 必須包含該值（例如 `(host, type, dns)`），避免把不同上游的結果混用。
- 連線到解析出的 IP 時，TLS SNI 與 HTTP `Host` 仍須使用原域名。
- `client_ip` 只用於產生 ECS option，不會讓 DNS 查詢從使用者端網路發出；上游不一定支援 ECS。

## 維運與安全

- API 預設僅綁 host `127.0.0.1:8000`，不對外開放；外部存取請用 nginx 或 SSH tunnel／VPN。不要開放 53／853，也不要把 Unbound 的 53 發佈到 host。
- Unbound 只綁 container 內的 `127.0.0.1:53`；`unbound.conf` 的 `access-control` 僅允許 loopback（`127.0.0.0/8`），其餘 refuse。
- API 沒有 TLS；若需對公網提供服務，請自行加上可信的 TLS 入口（見上方 nginx 範例）。
- `dns` 參數讓 token 持有者指定查詢目的地；任意公開 IP 可能被用於濫用第三方 DNS 或掃描，請保護 token 並依需求限制 outbound 53。預設不允許 private／loopback／link-local 等位址，只有 `HDNS_ALLOW_PRIVATE_DNS=1` 才開放內網 DNS。
- `api` 容器目前以 root 執行（`api/Dockerfile` 未設定 `USER`），這是為了讓部署時可直接寫入 root-owned 的 `./data/api`；請限制 8000 的對外暴露並保護 host 上的 `./data`。
- Docker 發佈 port 會改寫 iptables，可能繞過 host 防火牆（例如 UFW）；請同時檢查雲端安全群組。
- 已關閉 uvicorn access log；應用的結構化日誌不含 token 與 client IP。
- Docker log 以 `json-file` 輪替：單檔上限 10MB、最多保留 3 檔（約 30MB）；API 與 Unbound 的 log 都導到同一 container 的 stdout/stderr，由 Docker 管理，不在 `./data`。
- Compose 已設定 `no-new-privileges`，並限制 container 為 1 CPU／512MB 記憶體；不要加入 `privileged`、Docker socket 或 host network。
- 定期更新映像與依賴；更新前先備份 `data/`。
- 上游設定或 compose 變更後，執行 `docker compose config` 檢查設定。

## 驗證

目前沒有自動化測試。變更後至少確認：

- `docker compose config` 通過
- `docker compose up -d --build` 後只有 `api` 一個服務 running，且為 healthy
- `docker compose port api 8000` 顯示 `127.0.0.1:8000`；`docker compose ps` 不會出現 53 的 port 映射
- `docker compose exec -T api id` 顯示 `uid=0(root)`
- `http://127.0.0.1:8000/healthz` 回 `{"status":"ok"}`
- 帶 token 查詢回 200；未帶 token 回 401
- 帶 `dns=8.8.8.8` 查詢回 200；`dns=not-an-ip` 回 400；預設 `dns=10.0.0.53` 回 400
- 修改上游後 `docker compose exec -T api unbound-checkconf` 通過
