const $ = (s) => document.querySelector(s);

function openAuth() {
  const d = $('#auth-dialog');
  if (!d.open) d.showModal();
}

$('#auth-dialog').addEventListener('cancel', (e) => e.preventDefault());

$('#auth-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const err = $('#auth-err');
  err.hidden = true;
  try {
    const res = await fetch('/api/auth/login', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: $('#token-input').value.trim() }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || '驗證失敗');
    $('#token-input').value = '';
    $('#auth-dialog').close();
    loadAll();
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  }
});

$('#btn-logout').addEventListener('click', async () => {
  await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' });
  openAuth();
});

$('#btn-refresh').addEventListener('click', loadAll);

async function loadAll() {
  try {
    const [stRes, projRes, tRes, pRes] = await Promise.all([
      fetch('/api/status', { credentials: 'same-origin' }),
      fetch('/api/projects', { credentials: 'same-origin' }),
      fetch('/api/tasks', { credentials: 'same-origin' }),
      fetch('/api/protocol', { credentials: 'same-origin' }),
    ]);
    if (stRes.status === 401 || stRes.status === 403) {
      openAuth();
      return;
    }
    const st = await stRes.json();
    const tsIp = st.network?.tailscaleIp ? `http://${st.network.tailscaleIp}:${st.port}` : `http://localhost:${st.port}`;
    $('#net-info').textContent = `節點：${st.nodeName} · VPN 內網位址：${tsIp} · 工作區：${st.workspacesRoot}`;

    const projData = await projRes.json();
    const pList = $('#projects-list');
    pList.replaceChildren();
    (projData.allManagedServices || []).forEach((s) => {
      const div = document.createElement('div');
      div.className = 'task-item';
      const hdr = document.createElement('div');
      hdr.textContent = `${s.running ? '🟢 [運行中]' : '⚪ [已停止]'} ${s.name} (${s.id}) · Port ${s.port}`;
      const sub = document.createElement('div');
      sub.style.color = 'var(--muted)';
      sub.textContent = s.description || '';
      div.append(hdr, sub);
      pList.appendChild(div);
    });
    (projData.workspaces || []).forEach((w) => {
      const div = document.createElement('div');
      div.className = 'task-item';
      const hdr = document.createElement('div');
      hdr.textContent = `📁 ${w.name} (${w.kind})`;
      const sub = document.createElement('div');
      sub.style.color = 'var(--muted)';
      sub.textContent = w.path;
      div.append(hdr, sub);
      pList.appendChild(div);
    });

    const tData = await tRes.json();
    const list = $('#tasks-list');
    list.replaceChildren();
    if (!tData.tasks || tData.tasks.length === 0) {
      const empty = document.createElement('div');
      empty.style.color = 'var(--muted)';
      empty.style.fontSize = '13px';
      empty.textContent = '尚無遠端指令紀錄';
      list.appendChild(empty);
    } else {
      tData.tasks.slice(0, 15).forEach((t) => {
        const div = document.createElement('div');
        div.className = 'task-item';
        const hdr = document.createElement('div');
        hdr.textContent = `[${t.status}] ${t.id} (${t.taskType}) · 來源：${t.sourceHost}`;
        const body = document.createElement('div');
        body.style.color = 'var(--muted)';
        body.textContent = t.command || t.prompt || t.path || '';
        div.append(hdr, body);
        list.appendChild(div);
      });
    }

    const pData = await pRes.json();
    $('#protocol-box').textContent = pData.markdown || '';
  } catch {
    openAuth();
  }
}

(async () => {
  const me = await fetch('/api/auth/me', { credentials: 'same-origin' }).then((r) => r.json()).catch(() => ({ authenticated: false }));
  if (me.authenticated) {
    loadAll();
  } else {
    openAuth();
  }
})();
