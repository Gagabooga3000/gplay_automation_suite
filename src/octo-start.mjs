import 'dotenv/config';
import path from 'node:path';

import { arg, bool, octoFetch, printJson, updateEnvValue } from './octo-common.mjs';

const localApi = arg('local-api', process.env.OCTO_LOCAL_API || 'http://127.0.0.1:58888');
const uuid = String(arg('uuid', process.env.OCTO_PROFILE_UUID || '')).replaceAll('-', '').trim();
const headless = bool(arg('headless', process.env.OCTO_HEADLESS), false);
const onlyLocal = bool(arg('only-local', process.env.OCTO_ONLY_LOCAL), true);
const writeEnv = bool(arg('write-env', process.env.WRITE_CDP_TO_ENV), true);
const autoRestart = bool(arg('auto-restart', process.env.OCTO_AUTO_RESTART), true);
const requestedPort = arg('debug-port', 'true');

function extractEndpoint(profile) {
  return profile?.ws_endpoint || profile?.wsEndpoint || (profile?.debug_port ? `http://127.0.0.1:${profile.debug_port}` : '');
}

async function stopProfile() {
  await octoFetch(localApi, '/api/profiles/stop', {
    method: 'POST',
    body: JSON.stringify({ uuid }),
    timeoutMs: 30_000,
  });
}

async function startProfile() {
  return octoFetch(localApi, '/api/profiles/start', {
    method: 'POST',
    body: JSON.stringify({ uuid, headless, debug_port: debugPort, only_local: onlyLocal, flags: [], timeout: 120 }),
    timeoutMs: 125_000,
  });
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

if (!/^[0-9a-f]{32}$/i.test(uuid)) {
  console.error('[ERROR] A valid 32-character Octo profile UUID is required.');
  process.exit(1);
}
if (!headless && !onlyLocal) {
  console.error('[ERROR] Octo requires only_local=true in visible mode.');
  process.exit(1);
}

let debugPort = true;
if (requestedPort !== 'true') {
  debugPort = Number(requestedPort);
  if (!Number.isInteger(debugPort) || debugPort < 1024 || debugPort > 65534) {
    console.error('[ERROR] --debug-port must be true or a port from 1024 to 65534.');
    process.exit(1);
  }
}

try {
  const payload = await octoFetch(localApi, '/api/profiles/active', { method: 'GET', timeoutMs: 10_000 }).catch(() => []);
  const profiles = Array.isArray(payload) ? payload : payload?.data || [];
  const active = profiles.find(item => String(item.uuid || '').replaceAll('-', '').toLowerCase() === uuid.toLowerCase());
  let endpoint = '';

  if (active) {
    endpoint = extractEndpoint(active);
    if (!endpoint) {
      if (!autoRestart) {
        console.error('[ERROR] Profile is already active without a debug endpoint. Stop it and start it again, or rerun with --auto-restart=true.');
        process.exit(2);
      }
      console.log('[INFO] Profile is active without a debug endpoint. Stopping and restarting with debug_port...');
      await stopProfile();
      await sleep(1500);
      console.log('[INFO] Starting Octo profile...');
      const restarted = await startProfile();
      endpoint = extractEndpoint(restarted);
      printJson(restarted);
    } else {
      console.log('[OK] Octo profile is already active.');
      printJson(active);
    }
  } else {
    console.log('[INFO] Starting Octo profile...');
    const started = await startProfile();
    endpoint = extractEndpoint(started);
    printJson(started);
  }

  if (!endpoint) throw new Error('Octo did not return ws_endpoint or debug_port');
  console.log(`[OK] CDP endpoint: ${endpoint}`);
  if (writeEnv) {
    const envFile = path.resolve('.env');
    updateEnvValue(envFile, 'BROWSER_PROVIDER', 'octo');
    updateEnvValue(envFile, 'OCTO_CDP_URL', endpoint);
    updateEnvValue(envFile, 'OCTO_PROFILE_UUID', uuid);
    // Keep Dolphin keys untouched — discoverCdpUrl isolates providers per job.
    console.log('[OK] .env updated for this Octo profile only', { uuid });
  }
} catch (error) {
  console.error('[ERROR] Could not start Octo profile:', error.message);
  if (error.response) printJson(error.response);
  process.exit(1);
}

