import express from 'express';
import crypto from 'crypto';
import fs from 'fs';
import path from 'path';
import os from 'os';
import { execFile } from 'child_process';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const DATA_DIR = path.join(__dirname, 'data');
const TASKS_PATH = path.join(DATA_DIR, 'tasks.json');
const BANNED_IPS_PATH = path.join(DATA_DIR, 'banned-ips.json');
const ENV_PATH = path.join(__dirname, '.env');
const SERVERHUB_TOKEN_PATH = path.resolve(__dirname, '..', 'ServerHub', 'data', 'control_token.txt');

if (!fs.existsSync(DATA_DIR)) {
  fs.mkdirSync(DATA_DIR, { recursive: true });
}

function loadEnv() {
  const env = {};
  if (!fs.existsSync(ENV_PATH)) return env;
  const lines = fs.readFileSync(ENV_PATH, 'utf8').replace(/^\uFEFF/, '').split(/\r?\n/);
  for (const line of lines) {
    if (!line || line.startsWith('#')) continue;
    const idx = line.indexOf('=');
    if (idx > 0) {
      env[line.slice(0, idx).trim()] = line.slice(idx + 1).trim();
    }
  }
  return env;
}

const ENV = loadEnv();
const PEER_HOST = ENV.PEER_HOST || '0.0.0.0';
const PEER_PORT = Number(ENV.PEER_PORT || 8770);
const PEER_TOKEN = ENV.PEER_TOKEN || '';
const PEER_WEB_PASSWORD = ENV.PEER_WEB_PASSWORD || PEER_TOKEN;
const PEER_NODE_NAME = ENV.PEER_NODE_NAME || os.hostname();
const WORKSPACES_ROOT = path.resolve(ENV.PEER_WORKSPACES_ROOT || path.resolve(__dirname, '..'));
const SESSION_SECRET = crypto.createHash('sha256').update(`agp:${PEER_TOKEN}`).digest('hex');

const SESSION_COOKIE = 'agp_session';
const SESSION_TTL_MS = 24 * 60 * 60 * 1000;
const LOCKOUT_MAX_ATTEMPTS = 3;
const LOCKOUT_WINDOW_MS = 60 * 60 * 1000;
const failedAttempts = new Map();

// --- Strict Ban & Auth Helpers ---
function getClientIp(req) {
  const cfIp = req.headers['cf-connecting-ip'];
  if (typeof cfIp === 'string' && cfIp.trim()) return cfIp.trim();
  return req.ip || req.socket?.remoteAddress || 'unknown';
}

function loadBannedIps() {
  if (!fs.existsSync(BANNED_IPS_PATH)) return [];
  try {
    return JSON.parse(fs.readFileSync(BANNED_IPS_PATH, 'utf8'));
  } catch {
    return [];
  }
}

function saveBannedIps(list) {
  fs.writeFileSync(BANNED_IPS_PATH, JSON.stringify(list, null, 2), 'utf8');
}

function isIpPermanentlyBanned(ip) {
  return loadBannedIps().some((entry) => entry.ip === ip);
}

function banIpPermanently(ip, reason) {
  const list = loadBannedIps();
  if (!list.some((entry) => entry.ip === ip)) {
    list.push({ ip, reason, bannedAt: new Date().toISOString() });
    saveBannedIps(list);
  }
}

function recordFailure(ip, reason) {
  const now = Date.now();
  const rec = failedAttempts.get(ip);
  const next = !rec || rec.resetAt <= now
    ? { count: 1, resetAt: now + LOCKOUT_WINDOW_MS }
    : { count: rec.count + 1, resetAt: rec.resetAt };
  failedAttempts.set(ip, next);
  if (next.count >= LOCKOUT_MAX_ATTEMPTS) {
    banIpPermanently(ip, reason);
    failedAttempts.delete(ip);
  }
  return next.count;
}

function timingSafeEqualsStr(aStr, bStr) {
  if (!aStr || !bStr) return false;
  const a = Buffer.from(aStr);
  const b = Buffer.from(bStr);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

function signSessionCookie() {
  const exp = Date.now() + SESSION_TTL_MS;
  const payload = Buffer.from(JSON.stringify({ exp })).toString('base64url');
  const sig = crypto.createHmac('sha256', SESSION_SECRET).update(payload).digest('base64url');
  return `${payload}.${sig}`;
}

function verifySessionCookie(token) {
  if (!token || !token.includes('.')) return false;
  const [payload, sig] = token.split('.');
  const expected = crypto.createHmac('sha256', SESSION_SECRET).update(payload).digest('base64url');
  if (!timingSafeEqualsStr(sig, expected)) return false;
  try {
    const data = JSON.parse(Buffer.from(payload, 'base64url').toString('utf8'));
    return typeof data.exp === 'number' && data.exp > Date.now();
  } catch {
    return false;
  }
}

function parseCookies(header = '') {
  const out = {};
  for (const part of header.split(';')) {
    const idx = part.indexOf('=');
    if (idx > 0) {
      out[part.slice(0, idx).trim()] = decodeURIComponent(part.slice(idx + 1).trim());
    }
  }
  return out;
}

function isRequestAuthenticated(req) {
  const bearer = req.headers.authorization?.startsWith('Bearer ') ? req.headers.authorization.slice(7).trim() : '';
  const xToken = String(req.headers['x-peer-token'] || '').trim();
  const provided = bearer || xToken;
  if (provided && timingSafeEqualsStr(provided, PEER_TOKEN)) {
    return true;
  }
  const cookies = parseCookies(req.headers.cookie);
  return verifySessionCookie(cookies[SESSION_COOKIE]);
}

function isServerHubLocalRequest(req) {
  if (req.headers['cf-connecting-ip'] || req.headers['x-forwarded-for']) {
    return false;
  }
  const remote = req.socket?.remoteAddress || '';
  if (remote !== '127.0.0.1' && remote !== '::1' && remote !== '::ffff:127.0.0.1') {
    return false;
  }
  if (!fs.existsSync(SERVERHUB_TOKEN_PATH)) return false;
  const expected = fs.readFileSync(SERVERHUB_TOKEN_PATH, 'utf8').replace(/^\uFEFF/, '').trim();
  const provided = String(req.headers['x-hub-token'] || '').trim();
  return timingSafeEqualsStr(expected, provided);
}

// --- Task Store & Waiters ---
function loadTasks() {
  if (!fs.existsSync(TASKS_PATH)) return [];
  try {
    return JSON.parse(fs.readFileSync(TASKS_PATH, 'utf8'));
  } catch {
    return [];
  }
}

function saveTasks(tasks) {
  const trimmed = tasks.slice(0, 200);
  fs.writeFileSync(TASKS_PATH, JSON.stringify(trimmed, null, 2), 'utf8');
}

const taskWaiters = new Set();
function notifyWaiters() {
  for (const resolve of taskWaiters) {
    resolve();
  }
  taskWaiters.clear();
}

function resolveSafeWorkspace(subPath = '') {
  const target = path.resolve(WORKSPACES_ROOT, subPath || '.');
  const rel = path.relative(WORKSPACES_ROOT, target);
  if (rel.startsWith('..') || path.isAbsolute(rel)) {
    throw new Error(`路徑超出允許的工作區根目錄: ${WORKSPACES_ROOT}`);
  }
  return target;
}

async function sendCallback(callbackUrl, task) {
  if (!callbackUrl) return;
  try {
    await fetch(callbackUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(task),
    });
  } catch {
    // Ignore callback network errors
  }
}

function executeShellTask(task, timeoutSec = 60) {
  return new Promise((resolve) => {
    const start = Date.now();
    const cwd = resolveSafeWorkspace(task.workspace || '');
    execFile(
      'powershell.exe',
      ['-NoProfile', '-Command', task.command],
      { cwd, timeout: timeoutSec * 1000, maxBuffer: 2 * 1024 * 1024 },
      (err, stdout, stderr) => {
        const tasks = loadTasks();
        const idx = tasks.findIndex((t) => t.id === task.id);
        const updated = {
          ...(idx >= 0 ? tasks[idx] : task),
          status: err ? 'failed' : 'completed',
          exitCode: err ? (typeof err.code === 'number' ? err.code : 1) : 0,
          stdout: String(stdout || '').slice(0, 32000),
          stderr: String(stderr || (err ? err.message : '')).slice(0, 16000),
          durationMs: Date.now() - start,
          finishedAt: new Date().toISOString(),
        };
        if (idx >= 0) tasks[idx] = updated;
        else tasks.unshift(updated);
        saveTasks(tasks);
        sendCallback(updated.callbackUrl, updated);
        resolve(updated);
      }
    );
  });
}

function getNetworkInfo() {
  const interfaces = os.networkInterfaces();
  let tailscaleIp = null;
  const lanIps = [];
  for (const [name, addrs] of Object.entries(interfaces)) {
    if (!addrs) continue;
    for (const addr of addrs) {
      if (addr.family === 'IPv4' && !addr.internal) {
        const parts = addr.address.split('.').map(Number);
        const isTs = name.toLowerCase().includes('tailscale') || (parts[0] === 100 && parts[1] >= 64 && parts[1] <= 127);
        if (isTs) tailscaleIp = addr.address;
        else lanIps.push(addr.address);
      }
    }
  }
  return { tailscaleIp, lanIps, hostname: os.hostname() };
}

function scanWorkspaceProjects() {
  if (!fs.existsSync(WORKSPACES_ROOT)) return [];
  return fs.readdirSync(WORKSPACES_ROOT, { withFileTypes: true })
    .filter((d) => d.isDirectory() && !d.name.startsWith('.'))
    .map((d) => {
      const full = path.join(WORKSPACES_ROOT, d.name);
      const stat = fs.statSync(full);
      const hasManifest = fs.existsSync(path.join(full, 'server_manifest.json')) || fs.existsSync(path.join(full, 'dashboard', 'server_manifest.json'));
      const hasPkg = fs.existsSync(path.join(full, 'package.json'));
      const hasPy = fs.existsSync(path.join(full, 'requirements.txt')) || fs.existsSync(path.join(full, 'app.py'));
      let kind = 'folder';
      if (fs.existsSync(path.join(full, 'server', 'server.properties'))) kind = 'minecraft-server';
      else if (hasManifest) kind = 'server-package';
      else if (hasPkg) kind = 'node-project';
      else if (hasPy) kind = 'python-project';
      return {
        name: d.name,
        path: full,
        kind,
        updatedAt: stat.mtime.toISOString(),
      };
    })
    .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
}

async function getServerHubManagedServices() {
  if (!fs.existsSync(SERVERHUB_TOKEN_PATH)) return [];
  try {
    const tok = fs.readFileSync(SERVERHUB_TOKEN_PATH, 'utf8').replace(/^\uFEFF/, '').trim();
    const res = await fetch('http://127.0.0.1:8799/api/servers', {
      headers: { 'X-Hub-Token': tok },
    });
    if (!res.ok) return [];
    const data = await res.json();
    return (data.servers || []).map((s) => ({
      id: s.id,
      name: s.name,
      running: Boolean(s.running),
      port: s.port,
      pid: s.pid,
      tunnelUrl: s.tunnel_url || '',
      description: s.description || '',
    }));
  } catch {
    return [];
  }
}

// --- Express Setup ---
const app = express();
app.set('trust proxy', 1);
app.use(express.json({ limit: '5mb' }));
app.use(express.static(path.join(__dirname, 'public')));

// --- Public Health & ServerHub Internal Ban Endpoints ---
app.get('/api/health', (req, res) => {
  res.json({ status: 'ok', service: 'antigravity-peer', mode: 'vpn' });
});

app.get('/api/internal/bans', (req, res) => {
  if (!isServerHubLocalRequest(req)) {
    return res.status(403).json({ ok: false, error: '僅限本機 ServerHub 存取' });
  }
  res.json({ ok: true, bans: loadBannedIps() });
});

app.post('/api/internal/bans/unban', (req, res) => {
  if (!isServerHubLocalRequest(req)) {
    return res.status(403).json({ ok: false, error: '僅限本機 ServerHub 存取' });
  }
  const targetIp = String(req.body?.ip || '').trim();
  if (!targetIp) {
    return res.status(400).json({ ok: false, error: '請指定要解鎖的 IP（或 all）' });
  }
  if (targetIp === 'all') {
    saveBannedIps([]);
    failedAttempts.clear();
    return res.json({ ok: true, remaining: [] });
  }
  const next = loadBannedIps().filter((entry) => entry.ip !== targetIp);
  saveBannedIps(next);
  failedAttempts.delete(targetIp);
  res.json({ ok: true, remaining: next });
});

// --- Web Auth Endpoints (with ServerHub Strict Lockout) ---
app.get('/api/auth/me', (req, res) => {
  res.json({ authenticated: isRequestAuthenticated(req) });
});

app.post('/api/auth/login', (req, res) => {
  const ip = getClientIp(req);
  if (isIpPermanentlyBanned(ip)) {
    return res.status(403).json({ ok: false, error: '此 IP 已被永久封鎖，僅限於本機 ServerHub 解鎖' });
  }

  const token = String(req.body?.token || '').trim();
  const validWeb = PEER_WEB_PASSWORD && timingSafeEqualsStr(token, PEER_WEB_PASSWORD);
  const validApi = PEER_TOKEN && timingSafeEqualsStr(token, PEER_TOKEN);
  if (!validWeb && !validApi) {
    const count = recordFailure(ip, 'Antigravity-Peer 驗證網頁密碼連續錯誤 3 次');
    const left = Math.max(0, LOCKOUT_MAX_ATTEMPTS - count);
    return res.status(left > 0 ? 401 : 403).json({
      ok: false,
      error: left > 0 ? `密碼錯誤（剩餘 ${left} 次機會）` : '錯誤次數已達上限，此 IP 已被永久封鎖（僅限 ServerHub 解鎖）',
    });
  }

  failedAttempts.delete(ip);
  res.cookie(SESSION_COOKIE, signSessionCookie(), {
    httpOnly: true,
    sameSite: 'lax',
    maxAge: SESSION_TTL_MS,
    path: '/',
  });
  res.json({ ok: true });
});

app.post('/api/auth/logout', (req, res) => {
  res.clearCookie(SESSION_COOKIE, { path: '/' });
  res.json({ ok: true });
});

// --- Strict Auth Middleware for All Peer APIs ---
app.use('/api', (req, res, next) => {
  const ip = getClientIp(req);
  if (isIpPermanentlyBanned(ip)) {
    return res.status(403).json({ ok: false, error: '此 IP 已被永久封鎖，僅限於本機 ServerHub 解鎖' });
  }
  if (!isRequestAuthenticated(req)) {
    const hasAttempt = Boolean(req.headers.authorization || req.headers['x-peer-token']);
    if (hasAttempt) {
      const count = recordFailure(ip, 'Antigravity-Peer API Token 連續錯誤 3 次');
      const left = Math.max(0, LOCKOUT_MAX_ATTEMPTS - count);
      return res.status(left > 0 ? 401 : 403).json({
        ok: false,
        error: left > 0 ? `未授權：Token 錯誤（剩餘 ${left} 次機會）` : '錯誤次數已達上限，此 IP 已被永久封鎖（僅限 ServerHub 解鎖）',
      });
    }
    return res.status(401).json({ ok: false, error: '未授權，請提供有效的 Bearer Token 或登入網頁' });
  }
  next();
});

// --- Peer Info & Protocol Endpoints ---
app.get('/api/projects', async (req, res) => {
  const tasks = loadTasks();
  const [services, workspaces] = await Promise.all([
    getServerHubManagedServices(),
    Promise.resolve(scanWorkspaceProjects()),
  ]);
  const activeTasks = tasks.filter((t) => t.status === 'running' || t.status === 'queued');
  res.json({
    ok: true,
    nodeName: ENV.PEER_NODE_NAME || os.hostname(),
    workspacesRoot: WORKSPACES_ROOT,
    runningServices: services.filter((s) => s.running),
    allManagedServices: services,
    activeTasks,
    workspaces,
  });
});

const ARCHIVE_EXCLUDES = [
  '.env',
  '.env.*',
  '*token*',
  '*secret*',
  '*credential*',
  '*password*',
  'users.json',
  'banned-ips.json',
  'peers.json',
  'dashboard-config.json',
  'serviceAccountKey.json',
  'google-services.json',
  'keystore.properties',
  '*.key',
  '*.pem',
  '*.pfx',
  '*.jks',
  'node_modules',
  '.venv',
  'venv',
  '__pycache__',
  'runtime',
  'world',
  'world_nether',
  'world_the_end',
  'backups',
  'bridge_data',
  'logs',
  'client-mods',
  'data',
  'libraries',
  'versions',
  'cache',
  '.paper',
  '*.exe',
  'paper-*.jar',
  '.git',
];

app.get('/api/projects/:name/archive', (req, res) => {
  const projName = path.basename(req.params.name || '');
  if (!projName) {
    return res.status(400).json({ ok: false, error: '請指定專案名稱' });
  }
  let targetDir;
  try {
    targetDir = resolveSafeWorkspace(projName);
  } catch (err) {
    return res.status(400).json({ ok: false, error: err.message });
  }
  if (!fs.existsSync(targetDir) || !fs.statSync(targetDir).isDirectory()) {
    return res.status(404).json({ ok: false, error: `找不到專案資料夾：${projName}` });
  }

  const tmpZip = path.join(os.tmpdir(), `agp-export-${crypto.randomBytes(6).toString('hex')}.zip`);
  const excludeArgs = ARCHIVE_EXCLUDES.flatMap((pat) => ['--exclude', pat]);
  execFile(
    'tar.exe',
    ['-a', '-cf', tmpZip, ...excludeArgs, '-C', WORKSPACES_ROOT, projName],
    { timeout: 120000 },
    (err) => {
      if (err || !fs.existsSync(tmpZip)) {
        return res.status(500).json({ ok: false, error: `打包失敗：${err?.message || '未知錯誤'}` });
      }
      res.download(tmpZip, `${projName}-export.zip`, () => {
        fs.unlink(tmpZip, () => {});
      });
    }
  );
});

function sampleCpuTimes() {
  const cpus = os.cpus();
  let idle = 0;
  let total = 0;
  for (const cpu of cpus) {
    const t = cpu.times;
    idle += t.idle;
    total += t.user + t.nice + t.sys + t.idle + t.irq;
  }
  return { idle, total, count: cpus.length, model: cpus[0]?.model || '' };
}

let prevCpuSample = sampleCpuTimes();
let latestCpuPercent = 0;

setInterval(() => {
  const curr = sampleCpuTimes();
  const totalDiff = curr.total - prevCpuSample.total;
  const idleDiff = curr.idle - prevCpuSample.idle;
  if (totalDiff > 0) {
    latestCpuPercent = Number((((totalDiff - idleDiff) / totalDiff) * 100).toFixed(1));
  }
  prevCpuSample = curr;
}, 1000).unref();

function getDiskMetrics(targetPath) {
  try {
    const st = fs.statfsSync(targetPath);
    const totalBytes = st.blocks * st.bsize;
    const freeBytes = st.bfree * st.bsize;
    const usedBytes = Math.max(0, totalBytes - freeBytes);
    const usedPercent = totalBytes > 0 ? Number(((usedBytes / totalBytes) * 100).toFixed(1)) : 0;
    return { path: targetPath, totalBytes, usedBytes, freeBytes, usedPercent };
  } catch {
    return null;
  }
}

function getHardwareMetrics() {
  const totalMem = os.totalmem();
  const freeMem = os.freemem();
  const usedMem = Math.max(0, totalMem - freeMem);
  const memPercent = totalMem > 0 ? Number(((usedMem / totalMem) * 100).toFixed(1)) : 0;
  const cpus = os.cpus();

  return {
    cpu: {
      percent: latestCpuPercent,
      cores: cpus.length,
      model: cpus[0]?.model || '',
    },
    memory: {
      totalBytes: totalMem,
      usedBytes: usedMem,
      freeBytes: freeMem,
      usedPercent: memPercent,
    },
    disk: getDiskMetrics(WORKSPACES_ROOT),
    uptimeSec: Math.floor(os.uptime()),
    processUptimeSec: Math.floor(process.uptime()),
    platform: os.platform(),
    arch: os.arch(),
    timestamp: Date.now(),
  };
}

app.get('/api/metrics', (req, res) => {
  res.json({
    ok: true,
    nodeName: ENV.PEER_NODE_NAME || os.hostname(),
    metrics: getHardwareMetrics(),
  });
});

app.get('/api/status', async (req, res) => {
  const tasks = loadTasks();
  const services = await getServerHubManagedServices();
  res.json({
    ok: true,
    service: 'antigravity-peer',
    nodeName: ENV.PEER_NODE_NAME || os.hostname(),
    mode: 'vpn',
    workspacesRoot: WORKSPACES_ROOT,
    network: getNetworkInfo(),
    port: PEER_PORT,
    runningServices: services.filter((s) => s.running),
    activeTasks: tasks.filter((t) => t.status === 'running' || t.status === 'queued'),
    taskCounts: {
      total: tasks.length,
      queued: tasks.filter((t) => t.status === 'queued').length,
      running: tasks.filter((t) => t.status === 'running').length,
      completed: tasks.filter((t) => t.status === 'completed').length,
      failed: tasks.filter((t) => t.status === 'failed').length,
    },
  });
});

app.get('/api/pairing-file', (req, res) => {
  const net = getNetworkInfo();
  const baseUrl = net.tailscaleIp
    ? `http://${net.tailscaleIp}:${PEER_PORT}`
    : (net.lanIps[0] ? `http://${net.lanIps[0]}:${PEER_PORT}` : `http://127.0.0.1:${PEER_PORT}`);
  const payload = {
    schema: 'antigravity-peer-pairing-v1',
    nodeName: PEER_NODE_NAME,
    url: baseUrl,
    token: PEER_TOKEN,
    mode: 'vpn',
    exportedAt: new Date().toISOString(),
  };
  const filename = `peer-pairing-${PEER_NODE_NAME.replace(/[^A-Za-z0-9_-]/g, '_')}.json`;
  res.setHeader('Content-Disposition', `attachment; filename="${filename}"`);
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.send(JSON.stringify(payload, null, 2));
});

app.post('/api/hub/servers/:id/:action', async (req, res) => {
  const { id, action } = req.params;
  if (!['start', 'stop', 'restart'].includes(action)) {
    return res.status(400).json({ ok: false, error: '不支援的操作（僅限 start / stop / restart）' });
  }
  if (!fs.existsSync(SERVERHUB_TOKEN_PATH)) {
    return res.status(503).json({ ok: false, error: '找不到 ServerHub Control Token' });
  }
  try {
    const tok = fs.readFileSync(SERVERHUB_TOKEN_PATH, 'utf8').replace(/^\uFEFF/, '').trim();
    const hubRes = await fetch(`http://127.0.0.1:8799/api/servers/${encodeURIComponent(id)}/${action}`, {
      method: 'POST',
      headers: { 'X-Hub-Token': tok, 'Content-Type': 'application/json' },
      body: JSON.stringify(req.body || {}),
    });
    const data = await hubRes.json().catch(() => ({}));
    res.status(hubRes.status).json({ ok: hubRes.ok, ...data });
  } catch (err) {
    res.status(502).json({ ok: false, error: `無法連線至本機 ServerHub: ${err.message}` });
  }
});

app.get('/api/protocol', (req, res) => {
  const mdPath = path.join(__dirname, 'PROTOCOL.md');
  res.json({
    ok: true,
    markdown: fs.existsSync(mdPath) ? fs.readFileSync(mdPath, 'utf8') : '',
  });
});

// --- Task Dispatch & Execution Endpoints ---
function buildTaskCounts(tasks) {
  return {
    total: tasks.length,
    queued: tasks.filter((t) => t.status === 'queued').length,
    running: tasks.filter((t) => t.status === 'running').length,
    completed: tasks.filter((t) => t.status === 'completed').length,
    failed: tasks.filter((t) => t.status === 'failed').length,
  };
}

function claimQueuedAgentTasks() {
  const tasks = loadTasks();
  const claimed = [];
  const now = new Date().toISOString();
  let changed = false;
  for (let i = 0; i < tasks.length; i += 1) {
    if (tasks[i].status === 'queued' && tasks[i].taskType === 'agent_prompt') {
      tasks[i] = { ...tasks[i], status: 'running', startedAt: now };
      claimed.push(tasks[i]);
      changed = true;
    }
  }
  if (changed) {
    saveTasks(tasks);
  }
  return claimed;
}

app.get('/api/tasks', (req, res) => {
  const limit = Math.min(200, Math.max(1, Number(req.query.limit || 50)));
  const statusFilter = String(req.query.status || '').trim();
  const allTasks = loadTasks();
  const filtered = statusFilter ? allTasks.filter((t) => t.status === statusFilter) : allTasks;
  res.json({
    ok: true,
    counts: buildTaskCounts(allTasks),
    tasks: filtered.slice(0, limit),
  });
});

app.get('/api/tasks/wait', async (req, res) => {
  const timeoutMs = Math.min(30000, Math.max(1000, Number(req.query.timeout || 20) * 1000));
  let claimed = claimQueuedAgentTasks();
  if (claimed.length > 0) {
    return res.json({ ok: true, tasks: claimed });
  }
  await new Promise((resolve) => {
    const timer = setTimeout(() => {
      taskWaiters.delete(onWake);
      resolve();
    }, timeoutMs);
    const onWake = () => {
      clearTimeout(timer);
      resolve();
    };
    taskWaiters.add(onWake);
  });
  claimed = claimQueuedAgentTasks();
  res.json({ ok: true, tasks: claimed });
});

app.get('/api/tasks/:id', (req, res) => {
  const task = loadTasks().find((t) => t.id === req.params.id);
  if (!task) return res.status(404).json({ ok: false, error: '找不到任務 ID' });
  res.json({ ok: true, task });
});

app.post('/api/tasks', async (req, res) => {
  const {
    task_type = 'shell',
    command = '',
    prompt = '',
    workspace = '',
    path: filePath = '',
    content = '',
    callback_url = '',
    sync = true,
    timeout_sec = 60,
    source_host = 'remote-antigravity',
  } = req.body || {};

  const id = `task-${crypto.randomBytes(4).toString('hex')}`;
  const baseTask = {
    id,
    taskType: task_type,
    sourceHost: String(source_host),
    workspace: String(workspace || ''),
    callbackUrl: String(callback_url || ''),
    createdAt: new Date().toISOString(),
  };

  try {
    if (task_type === 'shell') {
      if (!String(command).trim()) {
        return res.status(400).json({ ok: false, error: 'shell 任務必須提供 command' });
      }
      const task = { ...baseTask, command: String(command), status: 'running' };
      const tasks = loadTasks();
      tasks.unshift(task);
      saveTasks(tasks);

      if (sync) {
        const done = await executeShellTask(task, Math.min(300, Math.max(5, Number(timeout_sec))));
        return res.json({ ok: done.status === 'completed', task: done });
      }
      executeShellTask(task, Math.min(300, Math.max(5, Number(timeout_sec))));
      return res.status(202).json({ ok: true, task });
    }

    if (task_type === 'agent_prompt') {
      if (!String(prompt).trim()) {
        return res.status(400).json({ ok: false, error: 'agent_prompt 任務必須提供 prompt' });
      }
      const task = { ...baseTask, prompt: String(prompt), status: 'queued' };
      const tasks = loadTasks();
      tasks.unshift(task);
      saveTasks(tasks);
      notifyWaiters();
      return res.status(202).json({ ok: true, task });
    }

    if (task_type === 'file_read') {
      const target = resolveSafeWorkspace(String(filePath));
      if (!fs.existsSync(target) || !fs.statSync(target).isFile()) {
        return res.status(404).json({ ok: false, error: '找不到檔案' });
      }
      const text = fs.readFileSync(target, 'utf8');
      const done = {
        ...baseTask,
        path: String(filePath),
        status: 'completed',
        result: text.slice(0, 100000),
        finishedAt: new Date().toISOString(),
      };
      const tasks = loadTasks();
      tasks.unshift(done);
      saveTasks(tasks);
      return res.json({ ok: true, task: done });
    }

    if (task_type === 'file_write') {
      const target = resolveSafeWorkspace(String(filePath));
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, String(content), 'utf8');
      const done = {
        ...baseTask,
        path: String(filePath),
        status: 'completed',
        result: `已寫入 ${Buffer.byteLength(String(content), 'utf8')} bytes`,
        finishedAt: new Date().toISOString(),
      };
      const tasks = loadTasks();
      tasks.unshift(done);
      saveTasks(tasks);
      return res.json({ ok: true, task: done });
    }

    return res.status(400).json({ ok: false, error: `不支援的 task_type: ${task_type}` });
  } catch (err) {
    return res.status(400).json({ ok: false, error: err.message });
  }
});

app.post('/api/tasks/:id/complete', async (req, res) => {
  const tasks = loadTasks();
  const idx = tasks.findIndex((t) => t.id === req.params.id);
  if (idx < 0) return res.status(404).json({ ok: false, error: '找不到任務 ID' });

  const { status = 'completed', result = '', error = '', artifacts = [] } = req.body || {};
  tasks[idx] = {
    ...tasks[idx],
    status: status === 'failed' ? 'failed' : 'completed',
    result: String(result),
    error: String(error),
    artifacts: Array.isArray(artifacts) ? artifacts : [],
    finishedAt: new Date().toISOString(),
  };
  saveTasks(tasks);
  await sendCallback(tasks[idx].callbackUrl, tasks[idx]);
  res.json({ ok: true, task: tasks[idx] });
});

app.listen(PEER_PORT, PEER_HOST, () => {
  console.log(`Antigravity-Peer listening on http://${PEER_HOST}:${PEER_PORT} (VPN mode)`);
});
