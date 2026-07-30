import 'dotenv/config';
import fs from 'node:fs';
import path from 'node:path';

import {
  arg,
  bool,
  dolphinBase,
  dolphinFetch,
  endpointAlive,
  ensureDolphinAuth,
  extractDolphinEndpoint,
  printJson,
  updateEnvValue,
} from './dolphin-common.mjs';

const localApi = arg('local-api', process.env.DOLPHIN_LOCAL_API || 'http://127.0.0.1:3001/v1.0');
const profileId = String(arg('id', arg('uuid', process.env.DOLPHIN_PROFILE_ID || ''))).trim();
const headless = bool(arg('headless', process.env.DOLPHIN_HEADLESS), false);
const writeEnv = bool(arg('write-env', process.env.WRITE_CDP_TO_ENV), true);
// When true: always stop+start even if a trusted CDP for THIS profile exists.
const autoRestart = bool(arg('auto-restart', process.env.DOLPHIN_AUTO_RESTART), false);
const token = arg('token', process.env.DOLPHIN_API_TOKEN || '');
const envFile = path.resolve('.env');

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

function isAlreadyRunning(payload) {
  const text = JSON.stringify(payload || {}).toLowerCase();
  return /already running|already started|e_browser_run_duplicate|duplicate/.test(text);
}

function readEnvValue(file, key) {
  if (!fs.existsSync(file)) return '';
  const match = fs.readFileSync(file, 'utf8').match(new RegExp(`^${key}=(.*)$`, 'm'));
  return match ? String(match[1] || '').trim() : '';
}

function clearCdp(reason) {
  console.warn(`[WARN] ${reason}`);
  // Wipe process env so parent-passed / dotenv leftovers cannot fake a binding.
  process.env.DOLPHIN_CDP_URL = '';
  if (!writeEnv) return;
  updateEnvValue(envFile, 'DOLPHIN_CDP_URL', '');
  updateEnvValue(envFile, 'OCTO_CDP_URL', '');
  updateEnvValue(envFile, 'DOLPHIN_PROFILE_ID', '');
}

/**
 * Trusted CDP = written to .env FILE for THIS profile id (from a real start response).
 * Never trust process.env.DOLPHIN_PROFILE_ID alone — the parent always sets it to the
 * *wanted* id, which previously rebound a stale CDP from another console.
 */
function trustedBindingFor(wantedId) {
  const fileId = readEnvValue(envFile, 'DOLPHIN_PROFILE_ID');
  const fileEndpoint = readEnvValue(envFile, 'DOLPHIN_CDP_URL');
  if (!fileId || !fileEndpoint || fileId !== wantedId) {
    return { ok: false, fileId, fileEndpoint };
  }
  return { ok: true, fileId, fileEndpoint };
}

async function startProfile() {
  const query = new URLSearchParams({ automation: '1' });
  if (headless) query.set('headless', '1');
  return dolphinFetch(localApi, `/browser_profiles/${profileId}/start?${query}`, {
    method: 'GET',
    timeoutMs: 125_000,
    allowError: true,
  });
}

async function stopProfile() {
  return dolphinFetch(localApi, `/browser_profiles/${profileId}/stop`, {
    method: 'GET',
    timeoutMs: 45_000,
    allowError: true,
  });
}

function saveEndpoint(endpoint) {
  if (!writeEnv) return;
  updateEnvValue(envFile, 'BROWSER_PROVIDER', 'dolphin');
  updateEnvValue(envFile, 'DOLPHIN_CDP_URL', endpoint);
  updateEnvValue(envFile, 'DOLPHIN_PROFILE_ID', profileId);
  process.env.DOLPHIN_CDP_URL = endpoint;
  process.env.DOLPHIN_PROFILE_ID = profileId;
  // Do NOT mirror into OCTO_CDP_URL — that poisons later Octo runs.
  console.log('[OK] .env updated for this Dolphin profile only', { profileId });
}

function finishOk(endpoint, source) {
  console.log(`[OK] CDP endpoint: ${endpoint}`);
  console.log(`[OK] Bound to Dolphin profile ID: ${profileId} (source: ${source})`);
  saveEndpoint(endpoint);
  process.exitCode = 0;
}

function finishFail(message, code = 1) {
  console.error(`[ERROR] ${message}`);
  process.exitCode = code;
}

async function stopAndStartFresh(reason) {
  console.warn(`[WARN] ${reason}`);
  clearCdp(`Сброс CDP перед stop+start профиля ${profileId}`);
  printJson(await stopProfile());
  await sleep(2500);
  const started = await startProfile();
  printJson(started);

  if (isAlreadyRunning(started) || (started?.__httpStatus >= 400 && isAlreadyRunning(started))) {
    throw new Error(
      `Profile ${profileId} still reported as running after stop. `
      + 'Закройте его вручную в Dolphin (Стоп) и повторите.',
    );
  }
  if (started?.__httpStatus && started.__httpStatus >= 400) {
    throw new Error(started?.error || started?.message || `HTTP ${started.__httpStatus}`);
  }
  if (started?.success === false) {
    throw new Error(started?.error || started?.message || 'Dolphin start failed');
  }
  const endpoint = extractDolphinEndpoint(started);
  if (!endpoint) throw new Error('Dolphin did not return automation.port / wsEndpoint');
  finishOk(endpoint, 'stop+start');
}

if (!/^\d{3,}$/.test(profileId)) {
  finishFail('A valid numeric Dolphin profile ID is required (--id=...).');
} else {
  try {
    // Parent always injects DOLPHIN_PROFILE_ID=<wanted>. That must NOT authorize attach.
    // Identity comes only from the .env FILE binding written after a real start.
    const prior = trustedBindingFor(profileId);
    if (!prior.ok) {
      const fileId = readEnvValue(envFile, 'DOLPHIN_PROFILE_ID');
      if (fileId && fileId !== profileId) {
        clearCdp(
          `Смена профиля: в .env был ${fileId}, нужен ${profileId}. `
          + 'Старый CDP очищен — к чужой консоли не подключаемся.',
        );
      } else {
        // Drop any inherited process.env CDP that is not file-trusted for this id.
        process.env.DOLPHIN_CDP_URL = '';
      }
    }

    try {
      await ensureDolphinAuth(localApi, token);
    } catch (authError) {
      console.warn('[WARN] Dolphin auth failed, trying start anyway:', authError.message);
    }

    if (autoRestart) {
      await stopAndStartFresh(`--auto-restart=true: принудительный перезапуск профиля ${profileId}`);
    } else {
      console.log(`[INFO] Starting Dolphin profile ${profileId} via ${dolphinBase(localApi)} ...`);
      let started = await startProfile();
      printJson(started);

      if (isAlreadyRunning(started) || (started?.__httpStatus >= 400 && isAlreadyRunning(started))) {
        const binding = trustedBindingFor(profileId);
        if (binding.ok && await endpointAlive(binding.fileEndpoint)) {
          console.log(`[OK] Profile ${profileId} already open — attaching to FILE-trusted CDP`);
          finishOk(binding.fileEndpoint, 'trusted-attach');
        } else {
          // Critical: never attach a leftover CDP from another console / zombie port.
          await stopAndStartFresh(
            `Профиль ${profileId} уже запущен, но нет trusted CDP именно для него `
            + `(fileId=${binding.fileId || '—'}). Делаю stop+start этого профиля.`,
          );
        }
      } else {
        if (started?.__httpStatus && started.__httpStatus >= 400) {
          throw new Error(started?.error || started?.message || `HTTP ${started.__httpStatus}`);
        }
        if (started?.success === false) {
          throw new Error(started?.error || started?.message || 'Dolphin start failed');
        }
        const endpoint = extractDolphinEndpoint(started);
        if (!endpoint) throw new Error('Dolphin did not return automation.port / wsEndpoint');
        // Only accept CDP from THIS start response — never from stale .env.
        finishOk(endpoint, 'start-response');
      }
    }
  } catch (error) {
    console.error('[ERROR] Could not start Dolphin profile:', error.message);
    if (error.response) printJson(error.response);
    process.exitCode = 1;
  }
}
