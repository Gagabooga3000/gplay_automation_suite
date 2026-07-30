import 'dotenv/config';

import { arg, dolphinFetch, ensureDolphinAuth, printJson } from './dolphin-common.mjs';

const localApi = arg('local-api', process.env.DOLPHIN_LOCAL_API || 'http://127.0.0.1:3001/v1.0');
const profileId = String(arg('id', arg('uuid', process.env.DOLPHIN_PROFILE_ID || ''))).trim();
const token = arg('token', process.env.DOLPHIN_API_TOKEN || '');

if (!/^\d{3,}$/.test(profileId)) {
  console.error('[ERROR] A valid numeric Dolphin profile ID is required (--id=...).');
  process.exit(1);
}

try {
  await ensureDolphinAuth(localApi, token);
  printJson(await dolphinFetch(localApi, `/browser_profiles/${profileId}/stop`, { method: 'GET', timeoutMs: 30_000 }));
  console.log('[OK] Dolphin profile stop requested.');
} catch (error) {
  console.error('[ERROR] Could not stop Dolphin profile:', error.message);
  if (error.response) printJson(error.response);
  process.exit(1);
}
