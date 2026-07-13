import 'dotenv/config';
import { arg, octoFetch, printJson } from './octo-common.mjs';

const localApi = arg('local-api', process.env.OCTO_LOCAL_API || 'http://127.0.0.1:58888');
try {
  printJson(await octoFetch(localApi, '/api/profiles/active', { method: 'GET', timeoutMs: 10_000 }));
} catch (error) {
  console.error('[ERROR] Octo Local API unavailable:', error.message);
  if (error.response) printJson(error.response);
  process.exit(1);
}

