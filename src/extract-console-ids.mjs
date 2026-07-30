/**
 * Read developerId/appId from an already-open Octo/Dolphin Play Console tab.
 * Usage: node src/extract-console-ids.mjs --config=automation_config.json
 * Prints JSON: {"ok":true,"developerId":"...","appId":"...","url":"..."}
 */
import 'dotenv/config';

import {
  arg,
  browserProvider,
  connectToBrowser,
  discoverCdpUrl,
  loadJson,
  normalizeConfig,
} from './common.mjs';

function extractIds(url) {
  const text = String(url || '');
  const match = text.match(/developers\/(\d+)\/app\/(\d+)/i);
  if (!match) return null;
  return { developerId: match[1], appId: match[2], url: text };
}

async function main() {
  const configPath = arg('config', 'automation_config.json');
  const raw = loadJson(configPath);
  const config = normalizeConfig(raw, configPath);
  const logger = {
    info: () => {},
    warn: (...args) => console.error('[WARN]', ...args),
    ok: () => {},
    error: (...args) => console.error('[ERROR]', ...args),
  };

  const provider = browserProvider(config);
  const cdpUrl = await discoverCdpUrl(config, logger);
  if (!cdpUrl) {
    console.log(JSON.stringify({
      ok: false,
      error: `${provider}: профиль не открыт или нет CDP. Сначала нажмите «1. Открыть профиль».`,
    }));
    process.exitCode = 2;
    return;
  }

  const { browser, context, page } = await connectToBrowser(cdpUrl, config);
  try {
    const pages = context.pages().filter(item => !item.isClosed());
    let found = extractIds(page.url());
    if (!found) {
      for (const item of pages) {
        found = extractIds(item.url());
        if (found) break;
      }
    }
    if (!found) {
      // Try console home — user may still be on account chooser / apps list.
      for (const item of pages) {
        const url = item.url();
        if (!/play\.google\.com\/console/i.test(url)) continue;
        const html = await item.content().catch(() => '');
        const match = html.match(/developers\/(\d+)\/app\/(\d+)/i);
        if (match) {
          found = { developerId: match[1], appId: match[2], url };
          break;
        }
      }
    }
    if (!found) {
      console.log(JSON.stringify({
        ok: false,
        error: 'В открытом профиле нет вкладки Play Console с app. Откройте нужное приложение в Console и повторите.',
        pages: pages.map(item => item.url()).slice(0, 8),
      }));
      process.exitCode = 3;
      return;
    }
    console.log(JSON.stringify({ ok: true, ...found, provider }));
  } finally {
    await browser.disconnect().catch(() => {});
  }
}

main().catch(error => {
  console.log(JSON.stringify({ ok: false, error: error?.message || String(error) }));
  process.exitCode = 1;
});
