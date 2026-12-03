# Antigravity-MasterHub（主機端多子機管理程式）

可將此資料夾直接複製到您的**主機電腦**使用（純 Python 3 + Tkinter，無須安裝額外套件）。

## 快速配對與使用步驟
1. 確保主機與子機已連線至同一個 **Tailscale VPN**。
2. 在瀏覽器開啟子機的驗證網頁（例如 `http://100.122.122.122:8770`），輸入子機 `.env` 內手動設定的 `PEER_WEB_PASSWORD`（嚴格模式：錯誤 3 次永久封鎖）。
3. 登入後點擊「**⬇ 下載配對資料檔**」取得 `peer-pairing-*.json`。
4. 在主機電腦雙擊 `launch_masterhub.vbs`（或 `launch_masterhub.bat`）開啟 MasterHub，點擊右上角「**＋ 匯入配對檔 (.json)**」選擇剛下載的檔案，即可：
   - 查看每台子機的專案資料夾與 `ServerHub` 運行中服務
   - 一鍵啟動 / 停止 / 重啟子機服務與複製 Tunnel 網址
   - 派發 `agent_prompt` 任務給子機的 Antigravity 執行
