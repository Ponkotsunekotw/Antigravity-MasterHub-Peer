# Antigravity-MasterHub-Peer

跨主機／子機的遠端管理與 AI 任務派發系統，讓主控端電腦能透過 Tailscale VPN 即時監控子機資源、控制子機服務，並派發任務給子機上的 AI Agent 執行。

## 技術方案
- **主控端（Antigravity-MasterHub/）**：Python 3 + Tkinter 原生桌面 GUI（無須額外 pip 套件），支援非同步輪詢、子機硬體監控、ServerHub 服務控制、專案打包下載與任務狀態即時追蹤。
- **子機端（Antigravity-Peer/）**：Node.js HTTP 伺服器（預設 Port 8770），提供 Bearer Token 認證、專案列表、Archive .zip 打包下載、gent_prompt 任務佇列（queued → unning → completed / ailed）與 wait_for_peer_task.py 靜默監聽器。

## 安裝與使用
### 1. 子機端（Antigravity-Peer）
`ash
cd Antigravity-Peer
npm install
node server.js
`
在子機端啟動任務監聽器：
`ash
python wait_for_peer_task.py
`

### 2. 主控端（Antigravity-MasterHub）
雙擊 launch_masterhub.vbs（或 launch_masterhub.bat / python app.py），匯入子機配對檔或手動輸入子機 Tailscale URL（如 http://100.x.x.x:8770）與 PEER_TOKEN。

## 與作者其他專案聯動
- **[ServerHub](https://github.com/Ponkotsunekotw/ServerHub)**：Antigravity-Peer 透過讀取 ServerHub/data/control_token.txt 讓主控端直接啟停子機上的所有託管服務。
- **[Antigravity-Bridge](https://github.com/Ponkotsunekotw/Antigravity-Bridge)**：可搭配手機端遠端指揮，由主控端 AI 轉派任務給子機執行。

## 給其他 AI 助手的協作指南
- 派發任務給子機：POST http://<peer-ip>:8770/api/tasks（Body：{"task_type": "agent_prompt", "prompt": "..."}，Header 帶 Authorization: Bearer <PEER_TOKEN>）。
- 查詢任務狀態：GET /api/tasks/<task_id> 或 GET /api/tasks?limit=10。
- **機密規範**：peers.json、.env 與任何含 -key 的檔案嚴禁推送至 GitHub；新建機密檔案一律命名含 -key。
