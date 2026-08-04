/**
 * Load an unpacked extension into a running Chromium (Octo/Dolphin) via CDP.
 * Usage: node src/load-extension-cdp.mjs --cdp=http://127.0.0.1:PORT --path=C:\...\dolphin-onboarding
 */
import { chromium } from 'playwright';

function arg(name, fallback = '') {
  const prefix = `--${name}=`;
  const hit = process.argv.find((item) => item.startsWith(prefix));
  return hit ? hit.slice(prefix.length) : fallback;
}

const cdp = String(arg('cdp', process.env.CDP_URL || '')).trim();
const extPath = String(arg('path', process.env.EXTENSION_PATH || '')).trim();

if (!cdp || !extPath) {
  console.error(JSON.stringify({ ok: false, error: 'Need --cdp and --path' }));
  process.exit(2);
}

try {
  const browser = await chromium.connectOverCDP(cdp);
  const session = await browser.newBrowserCDPSession();
  let extensionId = '';
  try {
    const result = await session.send('Extensions.loadUnpacked', { path: extPath });
    extensionId = result?.id || result?.extensionId || '';
  } catch (error) {
    // Already loaded / unsupported — not always fatal
    const message = error?.message || String(error);
    if (!/already|exists|duplicate/i.test(message)) {
      console.error(JSON.stringify({ ok: false, error: message }));
      await browser.close().catch(() => {});
      process.exit(1);
    }
  }
  console.log(JSON.stringify({ ok: true, extensionId: extensionId || null }));
  await browser.close().catch(() => {});
  process.exit(0);
} catch (error) {
  console.error(JSON.stringify({ ok: false, error: error?.message || String(error) }));
  process.exit(1);
}
