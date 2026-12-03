# Antigravity-Peer 跨機連動協議與呼叫格式對照表

本文件供**主機端（另一台電腦的 Antigravity）**直接閱讀並呼叫本機客端（`Antigravity-Peer`）執行指令與接收成果。

---

## 1. 連線與身分驗證（預設 VPN 內網模式）

| 項目 | 設定值 |
| :--- | :--- |
| **預設模式** | VPN 內網直連（Tailscale，不開啟公網 Tunnel） |
| **本機監聽位址** | `0.0.0.0:8770` |
| **主機端連線位址（Tailscale）** | `http://100.122.122.122:8770` |
| **驗證 Header** | `Authorization: Bearer <PEER_TOKEN>` 或 `X-Peer-Token: <PEER_TOKEN>` |
| **嚴格封鎖規則（ServerHub 保護）** | 1 小時內 Token 錯誤達 **3 次**即**永久封鎖來源 IP（HTTP 403）**，僅限本機 `ServerHub` GUI 或 `hub_ctl.py unban` 解鎖。 |

---

## 2. API 端點總覽對照表

| 方法 | 路徑 | 驗證 | 用途說明 |
| :--- | :--- | :---: | :--- |
| `GET` | `/api/health` | 免驗證 | 健康檢查（回傳 `{"status":"ok","service":"antigravity-peer","mode":"vpn"}`） |
| `GET` | `/api/status` | 必須 | 取得工作區根目錄、VPN IP、運行中服務與各狀態任務數量 |
| `GET` | `/api/projects` | 必須 | **回報本子機負責的專案資料夾、ServerHub 運行中服務與進行中遠端任務** |
| `GET` | `/api/projects/:name/archive` | 必須 | **打包指定專案為 `.zip` 傳回主機（自動排除 `.env`、Token、帳密檔與 `node_modules`/`.venv`/`world` 等）** |
| `GET` | `/api/protocol` | 必須 | 取得本協議文件全文（JSON `{ ok, markdown }`） |
| `POST` | `/api/tasks` | 必須 | **主機端派發指令／任務給本機客端執行** |
| `GET` | `/api/tasks` | 必須 | 列出最近 50 筆任務紀錄 |
| `GET` | `/api/tasks/:id` | 必須 | 查詢指定任務的執行狀態與回傳成果 |
| `GET` | `/api/tasks/wait` | 必須 | 本機 Agent 長輪詢等待 `agent_prompt` 任務 |
| `POST` | `/api/tasks/:id/complete` | 必須 | 本機 Agent 回報 `agent_prompt` 任務成果（並觸發 `callback_url`） |

---

## 3. `POST /api/tasks` 任務類型與 JSON 格式對照

所有任務請求皆為 `Content-Type: application/json`，通用欄位如下：

| 欄位 | 型別 | 必填 | 預設值 | 說明 |
| :--- | :--- | :---: | :--- | :--- |
| `task_type` | `string` | 是 | `"shell"` | `"shell"` \| `"agent_prompt"` \| `"file_read"` \| `"file_write"` |
| `workspace` | `string` | 否 | `""` | 相對於 `PEER_WORKSPACES_ROOT` 的子目錄（例如 `"minecraft"`），嚴禁 `..` 跳出根目錄 |
| `source_host` | `string` | 否 | `"remote-antigravity"` | 呼叫端識別名稱（方便追蹤來源電腦） |
| `callback_url` | `string` | 否 | `""` | 非同步任務完成時，自動 `POST` 任務結果 JSON 至此 URL |
| `sync` | `boolean` | 否 | `true` | `shell` 專用：`true` 同步等待完成後回傳；`false` 立即回傳 `202` 並於背景執行 |
| `timeout_sec` | `number` | 否 | `60` | `shell` 逾時秒數（範圍 `5` ~ `300`） |

### 3.1 `shell` — 執行本機終端指令
```json
{
  "task_type": "shell",
  "workspace": "minecraft",
  "command": "node -v; dir",
  "sync": true,
  "timeout_sec": 30,
  "source_host": "host-pc-01"
}
```
**成功回應（HTTP 200）：**
```json
{
  "ok": true,
  "task": {
    "id": "task-a1b2c3d4",
    "taskType": "shell",
    "status": "completed",
    "exitCode": 0,
    "stdout": "v24.19.0\r\n...",
    "stderr": "",
    "durationMs": 412,
    "finishedAt": "2026-11-30T07:05:00.000Z"
  }
}
```

### 3.2 `agent_prompt` — 派發自然語言任務給本機 Antigravity Agent
```json
{
  "task_type": "agent_prompt",
  "workspace": "minecraft",
  "prompt": "檢查伺服器日誌是否有錯誤並回報",
  "callback_url": "http://100.x.x.x:9000/callback",
  "source_host": "host-pc-01"
}
```
**回應（HTTP 202 Accepted）：** 回傳 `"status": "queued"` 與 `task.id`，主機端可輪詢 `GET /api/tasks/:id` 或等待 `callback_url` 推播。

### 3.3 `file_read` / `file_write` — 跨機安全讀寫工作區檔案
```json
// file_read
{ "task_type": "file_read", "path": "minecraft/dashboard/dashboard-config.json" }

// file_write
{ "task_type": "file_write", "path": "minecraft/notes.txt", "content": "Hello from host" }
```

---

## 4. 主機端快速呼叫範例（Python / curl）

### Python 範例
```python
import json, urllib.request

PEER_URL = "http://100.122.122.122:8770"
PEER_TOKEN = "<PEER_TOKEN>"

req = urllib.request.Request(
    f"{PEER_URL}/api/tasks",
    data=json.dumps({
        "task_type": "shell",
        "workspace": "minecraft",
        "command": "Get-ChildItem -Name",
        "sync": True,
    }).encode("utf-8"),
    headers={
        "Authorization": f"Bearer {PEER_TOKEN}",
        "Content-Type": "application/json",
    },
    method="POST",
)
with urllib.request.urlopen(req, timeout=30) as resp:
    print(json.loads(resp.read().decode("utf-8")))
```

### curl 範例
```bash
curl -X POST http://100.122.122.122:8770/api/tasks \
  -H "Authorization: Bearer <PEER_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"task_type":"shell","workspace":"minecraft","command":"node -v","sync":true}'
```
