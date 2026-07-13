import fs from 'node:fs';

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

export async function octoFetch(localApi, endpoint, options = {}) {
  const url = `${String(localApi).replace(/\/+$/, '')}${endpoint}`;
  const timeoutMs = Number(options.timeoutMs || 45_000);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(url, {
      ...options,
      signal: controller.signal,
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    });
    const text = await response.text();
    let body;
    try { body = text ? JSON.parse(text) : {}; } catch { body = { raw: text }; }
    if (!response.ok) {
      const error = new Error(`HTTP ${response.status} ${response.statusText}`);
      error.response = body;
      throw error;
    }
    return body;
  } catch (error) {
    if (error?.name === 'AbortError') throw new Error(`Octo Local API timed out after ${timeoutMs} ms`);
    throw error;
  } finally {
    clearTimeout(timer);
  }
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

