from __future__ import annotations

import json
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk
from typing import Any, Optional
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
PEERS_FILE = ROOT / "peers.json"


def load_peers() -> list[dict[str, str]]:
    if not PEERS_FILE.exists():
        return []
    try:
        data = json.loads(PEERS_FILE.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_peers(peers: list[dict[str, str]]) -> None:
    PEERS_FILE.write_text(json.dumps(peers, ensure_ascii=False, indent=2), encoding="utf-8")


def peer_request(peer: dict[str, str], method: str, path: str, body: Optional[dict[str, Any]] = None, timeout: int = 10) -> Any:
    base = peer["url"].rstrip("/")
    headers = {"Authorization": f"Bearer {peer['token']}"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fmt_bytes(num_bytes: float) -> str:
    val = float(max(0.0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit in ("GB", "TB") else f"{val:.0f} {unit}"
        val /= 1024.0
    return f"{val:.1f} TB"


def fmt_uptime(seconds: int) -> str:
    sec = max(0, int(seconds))
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}天 {hours:02d}:{mins:02d}:{secs:02d}"
    return f"{hours:02d}:{mins:02d}:{secs:02d}"


class MasterHubApp:
    """主機端多子機管理程式（類似 ServerHub）"""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Antigravity-MasterHub — 多子機遠端管理中心")
        self.root.geometry("1180x780")
        self.root.minsize(960, 660)
        self.root.configure(bg="#11161F")

        self.peers: list[dict[str, str]] = load_peers()
        self.selected_idx: Optional[int] = 0 if self.peers else None
        self.current_projects: Optional[dict[str, Any]] = None
        self._metrics_fetching: bool = False
        self._metrics_interval_ms: int = 1500
        self._tasks_fetching: bool = False
        self._tasks_cache: list[dict[str, Any]] = []
        self._tasks_sig: str = ""

        self._setup_styles()
        self._build_ui()
        self._refresh_peer_list()
        if self.selected_idx is not None:
            self.peer_listbox.selection_set(0)
            self.refresh_selected_peer()
        self.root.after(800, self._poll_metrics_loop)

    def _setup_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background="#11161F", foreground="#E6EDF3", font=("Microsoft JhengHei UI", 10))
        style.configure("TFrame", background="#11161F")
        style.configure("Card.TFrame", background="#18202C")
        style.configure("ResBox.TFrame", background="#111823")
        style.configure("Card.TLabel", background="#18202C", foreground="#E6EDF3")
        style.configure("ResTitle.TLabel", background="#111823", foreground="#E6EDF3", font=("Microsoft JhengHei UI", 9, "bold"))
        style.configure("ResSub.TLabel", background="#111823", foreground="#9AA5B4", font=("Consolas", 9))
        style.configure("Muted.TLabel", background="#18202C", foreground="#9AA5B4", font=("Microsoft JhengHei UI", 9))
        style.configure("TButton", background="#243045", foreground="#E6EDF3", padding=(10, 6), borderwidth=0)
        style.map("TButton", background=[("active", "#334155")])
        style.configure("Primary.TButton", background="#10B981", foreground="#052E16", font=("Microsoft JhengHei UI", 9, "bold"))
        style.map("Primary.TButton", background=[("active", "#059669")])
        style.configure("Danger.TButton", background="#EF4444", foreground="#FFFFFF")
        style.configure("Treeview", background="#0B0F17", fieldbackground="#0B0F17", foreground="#E6EDF3", rowheight=26, borderwidth=0)
        style.configure("Treeview.Heading", background="#1E293B", foreground="#E6EDF3", font=("Microsoft JhengHei UI", 9, "bold"))
        for name, color in [("Green", "#10B981"), ("Amber", "#F59E0B"), ("Red", "#EF4444")]:
            style.configure(
                f"{name}.Horizontal.TProgressbar",
                troughcolor="#0B0F17",
                background=color,
                bordercolor="#0B0F17",
                lightcolor=color,
                darkcolor=color,
                thickness=10,
            )

    def _build_ui(self) -> None:
        top = ttk.Frame(self.root, padding=(14, 12))
        top.pack(fill=tk.X)
        ttk.Label(top, text="Antigravity-MasterHub", font=("Microsoft JhengHei UI", 14, "bold")).pack(side=tk.LEFT)
        ttk.Button(top, text="＋ 匯入配對檔 (.json)", style="Primary.TButton", command=self._import_pairing_file).pack(side=tk.RIGHT)
        ttk.Button(top, text="手動新增子機", command=self._add_peer_manual).pack(side=tk.RIGHT, padx=(0, 8))
        ttk.Button(top, text="↻ 重新整理全部", command=self.refresh_selected_peer).pack(side=tk.RIGHT, padx=(0, 8))

        body = ttk.Frame(self.root, padding=(14, 0, 14, 14))
        body.pack(fill=tk.BOTH, expand=True)

        # Left sidebar: Paired Peers
        left = ttk.Frame(body, width=260)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        left.pack_propagate(False)
        ttk.Label(left, text="已配對子機清單", font=("Microsoft JhengHei UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.peer_listbox = tk.Listbox(left, bg="#18202C", fg="#E6EDF3", selectbackground="#10B981", selectforeground="#052E16", font=("Microsoft JhengHei UI", 10), borderwidth=0, highlightthickness=1, highlightbackground="#243045")
        self.peer_listbox.pack(fill=tk.BOTH, expand=True)
        self.peer_listbox.bind("<<ListboxSelect>>", self._on_select_peer)
        ttk.Button(left, text="移除選取子機", style="Danger.TButton", command=self._remove_selected_peer).pack(fill=tk.X, pady=(8, 0))

        # Right panel
        right = ttk.Frame(body)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Info card
        info_card = ttk.Frame(right, style="Card.TFrame", padding=12)
        info_card.pack(fill=tk.X, pady=(0, 10))
        self.lbl_peer_title = ttk.Label(info_card, text="尚未選擇子機", style="Card.TLabel", font=("Microsoft JhengHei UI", 12, "bold"))
        self.lbl_peer_title.pack(anchor="w")
        self.lbl_peer_meta = ttk.Label(info_card, text="請點擊右上角「匯入配對檔 (.json)」加入子機", style="Muted.TLabel")
        self.lbl_peer_meta.pack(anchor="w", pady=(2, 0))

        # Hardware Resources card
        res_card = ttk.Frame(right, style="Card.TFrame", padding=12)
        res_card.pack(fill=tk.X, pady=(0, 10))
        res_hdr = ttk.Frame(res_card, style="Card.TFrame")
        res_hdr.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(res_hdr, text="子機硬體資源即時監控", style="Card.TLabel", font=("Microsoft JhengHei UI", 10, "bold")).pack(side=tk.LEFT)
        self.cmb_metrics_interval = ttk.Combobox(res_hdr, state="readonly", width=8, values=["1 秒", "1.5 秒", "2 秒", "暫停"])
        self.cmb_metrics_interval.set("1.5 秒")
        self.cmb_metrics_interval.pack(side=tk.RIGHT)
        self.cmb_metrics_interval.bind("<<ComboboxSelected>>", self._on_metrics_interval_change)
        ttk.Label(res_hdr, text="更新頻率：", style="Muted.TLabel").pack(side=tk.RIGHT, padx=(8, 2))
        self.lbl_metrics_status = ttk.Label(res_hdr, text="等待連線...", style="Muted.TLabel")
        self.lbl_metrics_status.pack(side=tk.RIGHT, padx=(0, 10))

        res_grid = ttk.Frame(res_card, style="Card.TFrame")
        res_grid.pack(fill=tk.X)
        for col in range(3):
            res_grid.columnconfigure(col, weight=1, uniform="res")

        def make_res_box(col_idx: int, title_init: str, sub_init: str) -> tuple[ttk.Label, ttk.Progressbar, ttk.Label]:
            pad = (0, 8) if col_idx < 2 else (0, 0)
            box = ttk.Frame(res_grid, style="ResBox.TFrame", padding=(10, 8))
            box.grid(row=0, column=col_idx, sticky="nsew", padx=pad)
            lbl_t = ttk.Label(box, text=title_init, style="ResTitle.TLabel")
            lbl_t.pack(anchor="w")
            pb = ttk.Progressbar(box, style="Green.Horizontal.TProgressbar", mode="determinate", maximum=100, value=0)
            pb.pack(fill=tk.X, pady=(5, 4))
            lbl_s = ttk.Label(box, text=sub_init, style="ResSub.TLabel")
            lbl_s.pack(anchor="w")
            return lbl_t, pb, lbl_s

        self.lbl_cpu, self.pb_cpu, self.lbl_cpu_sub = make_res_box(0, "CPU：--%", "-- 核心")
        self.lbl_mem, self.pb_mem, self.lbl_mem_sub = make_res_box(1, "記憶體：--%", "-- / -- GB")
        self.lbl_disk, self.pb_disk, self.lbl_disk_sub = make_res_box(2, "磁碟：--%", "-- / -- GB")

        # ServerHub Services Control
        svc_card = ttk.Frame(right, style="Card.TFrame", padding=12)
        svc_card.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        svc_hdr = ttk.Frame(svc_card, style="Card.TFrame")
        svc_hdr.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(svc_hdr, text="子機 ServerHub 服務控制", style="Card.TLabel", font=("Microsoft JhengHei UI", 10, "bold")).pack(side=tk.LEFT)
        ttk.Button(svc_hdr, text="複製網址", command=self._copy_svc_url).pack(side=tk.RIGHT)
        ttk.Button(svc_hdr, text="↻ 重啟", command=lambda: self._control_service("restart")).pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(svc_hdr, text="■ 停止", style="Danger.TButton", command=lambda: self._control_service("stop")).pack(side=tk.RIGHT, padx=(0, 6))
        ttk.Button(svc_hdr, text="▶ 啟動", style="Primary.TButton", command=lambda: self._control_service("start")).pack(side=tk.RIGHT, padx=(0, 6))

        self.svc_tree = ttk.Treeview(svc_card, columns=("id", "name", "status", "port", "url"), show="headings", height=4)
        for col, title, w in [("id", "服務 ID", 150), ("name", "名稱", 200), ("status", "狀態", 80), ("port", "Port", 60), ("url", "公網 Tunnel 網址", 260)]:
            self.svc_tree.heading(col, text=title)
            self.svc_tree.column(col, width=w)
        self.svc_tree.pack(fill=tk.BOTH, expand=True)

        # Bottom split: Workspaces + Dispatch & Task Monitor
        bottom = ttk.Frame(right)
        bottom.pack(fill=tk.BOTH, expand=True)

        proj_card = ttk.Frame(bottom, style="Card.TFrame", padding=12, width=280)
        proj_card.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 8))
        proj_card.pack_propagate(False)
        proj_hdr = ttk.Frame(proj_card, style="Card.TFrame")
        proj_hdr.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(proj_hdr, text="子機專案資料夾", style="Card.TLabel", font=("Microsoft JhengHei UI", 10, "bold")).pack(side=tk.LEFT)
        ttk.Button(proj_hdr, text="⬇ 下載 (.zip)", style="Primary.TButton", command=self._download_project_archive).pack(side=tk.RIGHT)
        self.proj_list = tk.Listbox(proj_card, bg="#0B0F17", fg="#E6EDF3", font=("Consolas", 9), borderwidth=0)
        self.proj_list.pack(fill=tk.BOTH, expand=True)

        task_card = ttk.Frame(bottom, style="Card.TFrame", padding=12)
        task_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ttk.Label(task_card, text="遠端派發指令給子機 Antigravity", style="Card.TLabel", font=("Microsoft JhengHei UI", 10, "bold")).pack(anchor="w", pady=(0, 6))

        ws_row = ttk.Frame(task_card, style="Card.TFrame")
        ws_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(ws_row, text="目標專案：", style="Muted.TLabel").pack(side=tk.LEFT)
        self.cmb_workspace = ttk.Combobox(ws_row, state="readonly", width=22)
        self.cmb_workspace.pack(side=tk.LEFT, padx=(4, 8))
        ttk.Button(ws_row, text="🚀 派發 agent_prompt", style="Primary.TButton", command=self._dispatch_prompt).pack(side=tk.RIGHT)

        self.txt_prompt = scrolledtext.ScrolledText(task_card, height=3, bg="#0B0F17", fg="#E6EDF3", font=("Microsoft JhengHei UI", 9), borderwidth=0)
        self.txt_prompt.pack(fill=tk.X, pady=(0, 8))

        task_hdr = ttk.Frame(task_card, style="Card.TFrame")
        task_hdr.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(task_hdr, text="派發任務與執行狀態", style="Card.TLabel", font=("Microsoft JhengHei UI", 10, "bold")).pack(side=tk.LEFT)
        self.lbl_task_counts = ttk.Label(task_hdr, text="", style="Muted.TLabel")
        self.lbl_task_counts.pack(side=tk.LEFT, padx=(10, 0))
        ttk.Button(task_hdr, text="查看詳情", command=self._show_selected_task_detail).pack(side=tk.RIGHT)
        ttk.Button(task_hdr, text="↻", width=3, command=self._fetch_tasks_once).pack(side=tk.RIGHT, padx=(0, 6))

        self.task_tree = ttk.Treeview(task_card, columns=("id", "type", "status", "summary", "time"), show="headings", height=5)
        for col, title, w in [("id", "任務 ID", 105), ("type", "類型", 90), ("status", "狀態", 75), ("summary", "內容摘要", 240), ("time", "建立時間", 75)]:
            self.task_tree.heading(col, text=title)
            self.task_tree.column(col, width=w)
        self.task_tree.pack(fill=tk.BOTH, expand=True)
        self.task_tree.bind("<Double-1>", lambda _e: self._show_selected_task_detail())

        self.lbl_task_res = ttk.Label(task_card, text="提示：雙擊任務列可檢視完整指令與執行結果", style="Muted.TLabel")
        self.lbl_task_res.pack(anchor="w", pady=(4, 0))

    def _current_peer(self) -> Optional[dict[str, str]]:
        if self.selected_idx is None or not (0 <= self.selected_idx < len(self.peers)):
            return None
        return self.peers[self.selected_idx]

    def _refresh_peer_list(self) -> None:
        self.peer_listbox.delete(0, tk.END)
        for p in self.peers:
            self.peer_listbox.insert(tk.END, f"{p.get('nodeName', 'Peer')} ({p.get('url', '')})")

    def _on_select_peer(self, _evt: Any = None) -> None:
        sel = self.peer_listbox.curselection()
        if not sel:
            return
        self.selected_idx = sel[0]
        self.refresh_selected_peer()

    def _import_pairing_file(self) -> None:
        fp = filedialog.askopenfilename(title="選擇子機配對資料檔 (.json)", filetypes=[("JSON files", "*.json")])
        if not fp:
            return
        try:
            data = json.loads(Path(fp).read_text(encoding="utf-8-sig"))
            if not data.get("url") or not data.get("token"):
                raise ValueError("無效的配對資料檔格式（缺少 url 或 token）")
            entry = {
                "nodeName": str(data.get("nodeName") or "Peer"),
                "url": str(data["url"]).rstrip("/"),
                "token": str(data["token"]),
            }
            self.peers = [p for p in self.peers if p["url"] != entry["url"]]
            self.peers.insert(0, entry)
            save_peers(self.peers)
            self.selected_idx = 0
            self._refresh_peer_list()
            self.peer_listbox.selection_set(0)
            self.refresh_selected_peer()
            messagebox.showinfo("匯入成功", f"已成功配對子機：{entry['nodeName']}")
        except Exception as exc:
            messagebox.showerror("匯入失敗", str(exc))

    def _add_peer_manual(self) -> None:
        url = simpledialog.askstring("手動新增子機", "請輸入子機 URL（例如 http://100.122.122.122:8770）：", parent=self.root)
        if not url:
            return
        token = simpledialog.askstring("手動新增子機", "請輸入子機 PEER_TOKEN：", show="*", parent=self.root)
        if not token:
            return
        name = simpledialog.askstring("手動新增子機", "請輸入子機顯示名稱：", initialvalue="Worker", parent=self.root) or "Worker"
        self.peers.insert(0, {"nodeName": name, "url": url.strip().rstrip("/"), "token": token.strip()})
        save_peers(self.peers)
        self.selected_idx = 0
        self._refresh_peer_list()
        self.peer_listbox.selection_set(0)
        self.refresh_selected_peer()

    def _remove_selected_peer(self) -> None:
        if self.selected_idx is None:
            return
        self.peers.pop(self.selected_idx)
        save_peers(self.peers)
        self.selected_idx = 0 if self.peers else None
        self._refresh_peer_list()
        if self.selected_idx is not None:
            self.peer_listbox.selection_set(0)
            self.refresh_selected_peer()

    def refresh_selected_peer(self) -> None:
        peer = self._current_peer()
        if not peer:
            return
        self.lbl_peer_title.config(text=f"{peer['nodeName']} — 連線中...")
        self.lbl_peer_meta.config(text=peer["url"])

        def worker() -> None:
            try:
                data = peer_request(peer, "GET", "/api/projects")
                self.root.after(0, lambda: self._render_peer_data(peer, data))
            except Exception as exc:
                self.root.after(0, lambda: self._render_peer_error(peer, str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        self._fetch_metrics_once()
        self._fetch_tasks_once()

    def _on_metrics_interval_change(self, _evt: Any = None) -> None:
        mapping = {"1 秒": 1000, "1.5 秒": 1500, "2 秒": 2000, "暫停": 0}
        val = self.cmb_metrics_interval.get()
        self._metrics_interval_ms = mapping.get(val, 1500)
        if self._metrics_interval_ms == 0:
            self.lbl_metrics_status.config(text="已暫停更新")
        else:
            self._fetch_metrics_once()
            self._fetch_tasks_once()

    def _poll_metrics_loop(self) -> None:
        if self._metrics_interval_ms > 0:
            self._fetch_metrics_once()
            self._fetch_tasks_once()
        delay = self._metrics_interval_ms if self._metrics_interval_ms > 0 else 1500
        self.root.after(delay, self._poll_metrics_loop)

    def _fetch_metrics_once(self) -> None:
        peer = self._current_peer()
        if not peer or self._metrics_fetching:
            return
        self._metrics_fetching = True
        target_url = peer["url"]

        def worker() -> None:
            try:
                data = peer_request(peer, "GET", "/api/metrics", timeout=3)
                self.root.after(0, lambda: self._render_metrics(target_url, data))
            except urllib.error.HTTPError as exc:
                msg = "子機尚未支援 /api/metrics" if exc.code == 404 else f"HTTP {exc.code}"
                self.root.after(0, lambda: self._render_metrics_error(target_url, msg))
            except Exception:
                self.root.after(0, lambda: self._render_metrics_error(target_url, "無法連線"))
            finally:
                self.root.after(0, self._clear_metrics_fetching)

        threading.Thread(target=worker, daemon=True).start()

    def _clear_metrics_fetching(self) -> None:
        self._metrics_fetching = False

    def _bar_style_for(self, pct: float) -> str:
        if pct >= 85:
            return "Red.Horizontal.TProgressbar"
        if pct >= 65:
            return "Amber.Horizontal.TProgressbar"
        return "Green.Horizontal.TProgressbar"

    def _render_metrics(self, target_url: str, data: dict[str, Any]) -> None:
        cur = self._current_peer()
        if not cur or cur["url"] != target_url:
            return
        m = data.get("metrics") or {}
        cpu = m.get("cpu") or {}
        mem = m.get("memory") or {}
        disk = m.get("disk") or {}

        cpu_pct = float(cpu.get("percent") or 0.0)
        cpu_cores = cpu.get("cores", "-")
        self.lbl_cpu.config(text=f"CPU：{cpu_pct:.1f}%")
        self.pb_cpu.configure(value=min(100.0, max(0.0, cpu_pct)), style=self._bar_style_for(cpu_pct))
        self.lbl_cpu_sub.config(text=f"{cpu_cores} 核心")

        mem_pct = float(mem.get("usedPercent") or 0.0)
        mem_used = fmt_bytes(mem.get("usedBytes") or 0)
        mem_total = fmt_bytes(mem.get("totalBytes") or 0)
        self.lbl_mem.config(text=f"記憶體：{mem_pct:.1f}%")
        self.pb_mem.configure(value=min(100.0, max(0.0, mem_pct)), style=self._bar_style_for(mem_pct))
        self.lbl_mem_sub.config(text=f"{mem_used} / {mem_total}")

        if disk:
            disk_pct = float(disk.get("usedPercent") or 0.0)
            disk_used = fmt_bytes(disk.get("usedBytes") or 0)
            disk_total = fmt_bytes(disk.get("totalBytes") or 0)
            self.lbl_disk.config(text=f"磁碟：{disk_pct:.1f}%")
            self.pb_disk.configure(value=min(100.0, max(0.0, disk_pct)), style=self._bar_style_for(disk_pct))
            self.lbl_disk_sub.config(text=f"{disk_used} / {disk_total}")
        else:
            self.lbl_disk.config(text="磁碟：--%")
            self.pb_disk.configure(value=0)
            self.lbl_disk_sub.config(text="無法取得")

        up_str = fmt_uptime(int(m.get("uptimeSec") or 0))
        now_str = time.strftime("%H:%M:%S")
        self.lbl_metrics_status.config(text=f"運行 {up_str} · 更新 {now_str}")

    def _render_metrics_error(self, target_url: str, err: str) -> None:
        cur = self._current_peer()
        if not cur or cur["url"] != target_url:
            return
        self.lbl_metrics_status.config(text=f"監控異常：{err}")

    def _render_peer_error(self, peer: dict[str, str], err: str) -> None:
        self.lbl_peer_title.config(text=f"🔴 {peer['nodeName']}（離線或驗證失敗）")
        self.lbl_peer_meta.config(text=f"{peer['url']} · 錯誤：{err}")

    def _render_peer_data(self, peer: dict[str, str], data: dict[str, Any]) -> None:
        self.current_projects = data
        node = data.get("nodeName", peer["nodeName"])
        self.lbl_peer_title.config(text=f"🟢 {node}（已連線）")
        self.lbl_peer_meta.config(text=f"{peer['url']} · 工作區：{data.get('workspacesRoot', '')}")

        for item in self.svc_tree.get_children():
            self.svc_tree.delete(item)
        for s in data.get("allManagedServices", []):
            state = "運行中" if s.get("running") else "已停止"
            self.svc_tree.insert("", tk.END, values=(s.get("id"), s.get("name"), state, s.get("port"), s.get("tunnelUrl") or "-"))

        self.proj_list.delete(0, tk.END)
        ws_names: list[str] = [""]
        for w in data.get("workspaces", []):
            self.proj_list.insert(tk.END, f"[{w.get('kind')}] {w.get('name')}")
            ws_names.append(w.get("name", ""))
        self.cmb_workspace["values"] = ws_names
        if not self.cmb_workspace.get() and len(ws_names) > 1:
            self.cmb_workspace.current(1)

    def _selected_service_id(self) -> Optional[str]:
        sel = self.svc_tree.selection()
        if not sel:
            messagebox.showwarning("請先選擇服務", "請在列表中點選一個要控制的服務。")
            return None
        vals = self.svc_tree.item(sel[0], "values")
        return str(vals[0])

    def _control_service(self, action: str) -> None:
        peer = self._current_peer()
        sid = self._selected_service_id()
        if not peer or not sid:
            return

        def worker() -> None:
            try:
                peer_request(peer, "POST", f"/api/hub/servers/{sid}/{action}", {})
                self.root.after(1200, self.refresh_selected_peer)
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("操作失敗", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _copy_svc_url(self) -> None:
        sel = self.svc_tree.selection()
        if not sel:
            return
        url = str(self.svc_tree.item(sel[0], "values")[4])
        if url and url != "-":
            self.root.clipboard_clear()
            self.root.clipboard_append(url)
            messagebox.showinfo("已複製", f"已複製網址：\n{url}")

    def _download_project_archive(self) -> None:
        peer = self._current_peer()
        sel = self.proj_list.curselection()
        if not peer or not sel:
            messagebox.showwarning("請先選擇專案", "請先在左側專案清單點選要打包下載的專案。")
            return
        raw_item = self.proj_list.get(sel[0])
        proj_name = raw_item.split("]", 1)[1].strip() if "]" in raw_item else raw_item.strip()
        save_path = filedialog.asksaveasfilename(
            title=f"儲存 {proj_name} 專案包",
            initialfile=f"{proj_name}-export.zip",
            defaultextension=".zip",
            filetypes=[("ZIP archive", "*.zip")],
        )
        if not save_path:
            return

        def worker() -> None:
            try:
                from urllib.parse import quote
                url = f"{peer['url'].rstrip('/')}/api/projects/{quote(proj_name)}/archive"
                req = urllib.request.Request(url, headers={"Authorization": f"Bearer {peer['token']}"})
                with urllib.request.urlopen(req, timeout=120) as resp:
                    Path(save_path).write_bytes(resp.read())
                self.root.after(0, lambda: messagebox.showinfo("下載完成", f"已匯出專案包（已自動排除私密檔案）：\n{save_path}"))
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("下載失敗", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _dispatch_prompt(self) -> None:
        peer = self._current_peer()
        if not peer:
            return
        prompt = self.txt_prompt.get("1.0", tk.END).strip()
        if not prompt:
            return
        ws = self.cmb_workspace.get().strip()

        def worker() -> None:
            try:
                res = peer_request(peer, "POST", "/api/tasks", {
                    "task_type": "agent_prompt",
                    "workspace": ws,
                    "prompt": prompt,
                    "source_host": "MasterHub",
                })
                tid = res.get("task", {}).get("id", "")
                self.root.after(0, lambda: self.lbl_task_res.config(text=f"已派發任務：{tid} (queued)"))
                self.root.after(150, self._fetch_tasks_once)
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("派發失敗", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _fetch_tasks_once(self) -> None:
        peer = self._current_peer()
        if not peer or self._tasks_fetching:
            return
        self._tasks_fetching = True
        target_url = peer["url"]

        def worker() -> None:
            try:
                data = peer_request(peer, "GET", "/api/tasks?limit=30", timeout=4)
                self.root.after(0, lambda: self._render_tasks(target_url, data))
            except Exception:
                pass
            finally:
                self.root.after(0, self._clear_tasks_fetching)

        threading.Thread(target=worker, daemon=True).start()

    def _clear_tasks_fetching(self) -> None:
        self._tasks_fetching = False

    def _render_tasks(self, target_url: str, data: dict[str, Any]) -> None:
        cur = self._current_peer()
        if not cur or cur["url"] != target_url:
            return
        tasks = data.get("tasks") or []
        counts = data.get("counts") or {}
        q_cnt = counts.get("queued", sum(1 for t in tasks if t.get("status") == "queued"))
        r_cnt = counts.get("running", sum(1 for t in tasks if t.get("status") == "running"))
        c_cnt = counts.get("completed", sum(1 for t in tasks if t.get("status") == "completed"))
        f_cnt = counts.get("failed", sum(1 for t in tasks if t.get("status") == "failed"))
        self.lbl_task_counts.config(text=f"排隊 {q_cnt} · 執行 {r_cnt} · 完成 {c_cnt} · 失敗 {f_cnt}")

        sig = json.dumps([(t.get("id"), t.get("status"), t.get("finishedAt")) for t in tasks], ensure_ascii=False)
        if sig == self._tasks_sig:
            return
        self._tasks_sig = sig
        self._tasks_cache = tasks

        sel_ids = {str(self.task_tree.item(iid, "values")[0]) for iid in self.task_tree.selection() if self.task_tree.item(iid, "values")}
        for item in self.task_tree.get_children():
            self.task_tree.delete(item)

        status_map = {
            "queued": "⏳ 排隊中",
            "running": "▶ 執行中",
            "completed": "✅ 已完成",
            "failed": "❌ 失敗",
        }
        for t in tasks:
            tid = str(t.get("id") or "")
            ttype = str(t.get("taskType") or "")
            st = status_map.get(str(t.get("status") or ""), str(t.get("status") or ""))
            raw_text = str(t.get("prompt") or t.get("command") or t.get("path") or "").replace("\r", " ").replace("\n", " ").strip()
            ws = str(t.get("workspace") or "").strip()
            summary = f"[{ws}] {raw_text}" if ws else raw_text
            if len(summary) > 55:
                summary = summary[:52] + "..."
            created = str(t.get("createdAt") or "")
            time_str = created[11:19] if len(created) >= 19 else created
            iid = self.task_tree.insert("", tk.END, values=(tid, ttype, st, summary, time_str))
            if tid in sel_ids:
                self.task_tree.selection_add(iid)

    def _show_selected_task_detail(self) -> None:
        sel = self.task_tree.selection()
        if not sel:
            messagebox.showwarning("請先選擇任務", "請在任務列表中點選一筆任務。")
            return
        tid = str(self.task_tree.item(sel[0], "values")[0])
        task = next((t for t in self._tasks_cache if t.get("id") == tid), None)
        if not task:
            return

        win = tk.Toplevel(self.root)
        win.title(f"任務詳情 — {tid}")
        win.geometry("760x560")
        win.configure(bg="#11161F")

        txt = scrolledtext.ScrolledText(win, bg="#0B0F17", fg="#E6EDF3", font=("Consolas", 10), borderwidth=0, wrap=tk.WORD)
        txt.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

        parts = [
            f"任務 ID：{task.get('id', '')}",
            f"類型：{task.get('taskType', '')}    狀態：{task.get('status', '')}",
            f"來源主機：{task.get('sourceHost', '')}    工作區：{task.get('workspace', '') or '(根目錄)'}",
            f"建立時間：{task.get('createdAt', '')}",
            f"開始時間：{task.get('startedAt', '-')}",
            f"完成時間：{task.get('finishedAt', '-')}",
            "",
            "=== 指令 / 內容 ===",
            str(task.get("prompt") or task.get("command") or task.get("path") or "(無)"),
        ]
        if task.get("result"):
            parts.extend(["", "=== 回傳結果 (result) ===", str(task.get("result"))])
        if task.get("stdout"):
            parts.extend(["", "=== 標準輸出 (stdout) ===", str(task.get("stdout"))])
        if task.get("stderr"):
            parts.extend(["", "=== 錯誤輸出 (stderr) ===", str(task.get("stderr"))])
        if task.get("error"):
            parts.extend(["", "=== 錯誤訊息 (error) ===", str(task.get("error"))])
        if task.get("artifacts"):
            parts.extend(["", "=== 產物檔案 (artifacts) ===", ", ".join(map(str, task.get("artifacts") or []))])

        txt.insert("1.0", "\n".join(parts))
        txt.configure(state="disabled")


def main() -> None:
    root = tk.Tk()
    MasterHubApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
