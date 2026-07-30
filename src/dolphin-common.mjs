import fs from 'node:fs';
import http from 'node:http';

export function arg(name, fallback = undefined) {
  const direct = `--${name}`;
  const prefix = `${direct}=`;
  const hit = process.argv.find(value => value === direct || value.startsWith(prefix));
  if (!hit) return fallback;
  return hit === direct ? 'true' : hit.slice(prefix.length);
}

export function bool(value, fallback = false) {
  if (value === undefined || value === null || value === '') return fallback;
  return ['1', 'true', 'yes', 'y', 'on'].includes(String(value).toLowerCase());
}

export function dolphinBase(localApi) {
  let base = String(localApi || process.env.DOLPHIN_LOCAL_API || 'http://127.0.0.1:3001/v1.0').replace(/\/+$/, '');
  base = base.replace(/\/browser_profiles(?:\/.*)?$/i, '');
  if (!/\/v\d+(?:\.\d+)?$/i.test(base)) base = `${base}/v1.0`;
  return base;
}

export async function dolphinFetch(localApi, endpoint, options = {}) {
  const url = `${dolphinBase(localApi)}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;
  const timeoutMs = Number(options.timeoutMs || 60_000);
  const allowError = Boolean(options.allowError);
  const { allowError: _ignore, timeoutMs: _t, ...fetchOptions } = options;

  let timedOut = false;
  let timer;
  const timeoutPromise = new Promise((_, reject) => {
    timer = setTimeout(() => {
      timedOut = true;
      reject(new Error(`Dolphin Local API timed out after ${timeoutMs} ms`));
    }, timeoutMs);
  });

  try {
    const response = await Promise.race([
      fetch(url, {
        ...fetchOptions,
        headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...(fetchOptions.headers || {}) },
      }),
      timeoutPromise,
    ]);
    const text = await response.text();
    let body;
    try { body = text ? JSON.parse(text) : {}; } catch { body = { raw: text }; }
    if (!response.ok) {
      if (allowError && body && typeof body === 'object') {
        return { ...body, __httpStatus: response.status };
      }
      const error = new Error(`HTTP ${response.status} ${response.statusText}`);
      error.response = body;
      error.status = response.status;
      throw error;
    }
    return body;
  } catch (error) {
    if (timedOut) throw error;
    throw error;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

export async function ensureDolphinAuth(localApi, token) {
  const value = String(token || process.env.DOLPHIN_API_TOKEN || '').trim();
  if (!value) return { skipped: true };
  return dolphinFetch(localApi, '/auth/login-with-token', {
    method: 'POST',
    body: JSON.stringify({ token: value }),
    timeoutMs: 20_000,
  });
}

export function extractDolphinEndpoint(payload) {
  const automation = payload?.automation || payload?.data?.automation || {};
  const port = automation.port || payload?.port;
  const wsEndpoint = automation.wsEndpoint || automation.ws_endpoint || payload?.wsEndpoint || '';
  if (port && wsEndpoint) {
    const path = String(wsEndpoint).startsWith('/') ? wsEndpoint : `/${wsEndpoint}`;
    return `ws://127.0.0.1:${port}${path}`;
  }
  if (port) return `http://127.0.0.1:${port}`;
  return '';
}

/** Probe CDP without AbortSignal.timeout (avoids UV_HANDLE_CLOSING crash on Windows). */
export function endpointAlive(endpoint, timeoutMs = 2500) {
  const value = String(endpoint || '').trim();
  if (!value) return Promise.resolve(false);

  let httpUrl = value;
  if (value.startsWith('ws://') || value.startsWith('wss://')) {
    httpUrl = value
      .replace(/^ws:/i, 'http:')
      .replace(/^wss:/i, 'https:')
      .replace(/\/devtools\/browser\/.*$/i, '/json/version');
  } else {
    httpUrl = `${value.replace(/\/+$/, '')}/json/version`;
  }

  let parsed;
  try {
    parsed = new URL(httpUrl);
  } catch {
    return Promise.resolve(false);
  }

  return new Promise(resolve => {
    const req = http.get(
      {
        hostname: parsed.hostname,
        port: parsed.port || 80,
        path: `${parsed.pathname}${parsed.search || ''}`,
        timeout: timeoutMs,
      },
      res => {
        res.resume();
        resolve(res.statusCode >= 200 && res.statusCode < 500);
      },
    );
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });
    req.on('error', () => resolve(false));
  });
}

export function updateEnvValue(file, key, value) {
  let content = fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : '';
  const line = `${key}=${value}`;
  const pattern = new RegExp(`^${key}=.*$`, 'm');
  content = pattern.test(content)
    ? content.replace(pattern, line)
    : `${content}${content && !content.endsWith('\n') ? '\n' : ''}${line}\n`;
  fs.writeFileSync(file, content, 'utf8');
}

export function printJson(value) {
  console.log(JSON.stringify(value, null, 2));
}
