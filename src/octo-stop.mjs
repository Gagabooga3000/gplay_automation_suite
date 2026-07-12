import 'dotenv/config';
import { arg, octoFetch, printJson } from './octo-common.mjs';

const localApi = arg('local-api', process.env.OCTO_LOCAL_API || 'http://127.0.0.1:58888');
const uuid = String(arg('uuid', process.env.OCTO_PROFILE_UUID || '')).replaceAll('-', '').trim();
if (!/^[0-9a-f]{32}$/i.test(uuid)) {
  console.error('[ERROR] A valid Octo UUID is required.');
  process.exit(1);
}
try {
  printJson(await octoFetch(localApi, '/api/profiles/stop', { method: 'POST', body: JSON.stringify({ uuid }) }));
} catch (error) {
  console.error('[ERROR] Could not stop Octo profile:', error.message);
  if (error.response) printJson(error.response);
  process.exit(1);
}

