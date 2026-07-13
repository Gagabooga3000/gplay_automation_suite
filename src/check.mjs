import 'dotenv/config';
import fs from 'node:fs';

import { loadJson, normalizeConfig, validateConfig } from './common.mjs';

const configPath = process.argv.find(value => value.startsWith('--config='))?.slice(9) || 'automation_config.json';
let failed = false;
console.log(`[OK] Node.js ${process.version}`);
for (const file of ['app.py', 'src/run.mjs', 'src/common.mjs', 'src/actions.mjs', 'src/sections.mjs', configPath]) {
  if (fs.existsSync(file)) console.log(`[OK] ${file}`);
  else { console.error(`[ERROR] Missing ${file}`); failed = true; }
}
try {
  const config = normalizeConfig(loadJson(configPath), configPath);
  const result = validateConfig(config);
  console.log('[OK] Automation config is valid.');
  for (const warning of result.warnings) console.warn(`[WARN] ${warning}`);
} catch (error) {
  console.error(`[ERROR] ${error.message}`);
  failed = true;
}
if (!process.env.OCTO_CDP_URL) console.warn('[WARN] OCTO_CDP_URL is empty; start an Octo profile before automation.');
process.exitCode = failed ? 1 : 0;

