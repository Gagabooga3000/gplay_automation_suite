/**
 * Load unpacked onboarding extension (if possible) and open its onboard page
 * with the CRM token — no dependency on localhost content scripts.
 *
 * Usage:
 *   node src/push-onboard-cdp.mjs --cdp=http://127.0.0.1:PORT --path=C:\...\dolphin-onboarding --token=BASE64
 */
import crypto from 'crypto';
import path from 'path';
import { chromium } from 'playwright';

function arg(name, fallback = '') {
  const prefix = `--${name}=`;
  const hit = process.argv.find((item) => item.startsWith(prefix));
  return hit ? hit.slice(prefix.length) : fallback;
}

/** Chromium unpacked extension id: SHA256(path) → first 16 bytes as a–p alphabet. */
function unpackedExtensionId(filePath) {
  const hash = crypto.createHash('sha256').update(filePath, 'utf8').digest();
  let id = '';
  for (let i = 0; i < 16; i += 1) {
    id += String.fromCharCode(97 + (hash[i] >> 4));
    id += String.fromCharCode(97 + (hash[i] & 0x0f));
  }
  return id;
}

function candidatePaths(extPath) {
  const resolved = path.resolve(extPath);
  const set = new Set([
    extPath,
    resolved,
    resolved.replace(/\//g, '\\'),
    resolved.replace(/\\/g, '/'),
    resolved.toLowerCase(),
    resolved.toLowerCase().replace(/\//g, '\\'),
  ]);
  return [...set].filter(Boolean);
}

function guessExtensionId(extPath) {
  for (const candidate of candidatePaths(extPath)) {
    return unpackedExtensionId(candidate);
  }
  return unpackedExtensionId(path.resolve(extPath));
}

async function findExtensionIdFromTargets(session) {
  try {
    const { targetInfos } = await session.send('Target.getTargets');
    const ids = [];
    for (const target of targetInfos || []) {
      const url = String(target.url || '');
      const match = url.match(/^chrome-extension:\/\/([a-p]{32})\//i);
      if (!match) {
        continue;
      }
      const id = match[1].toLowerCase();
      if (/onboard|sidepanel|background/i.test(url) || target.type === 'service_worker') {
        ids.unshift(id);
      } else {
        ids.push(id);
      }
    }
    return ids[0] || '';
  } catch {
    return '';
  }
}

const cdp = String(arg('cdp', process.env.CDP_URL || '')).trim();
const extPath = String(arg('path', process.env.EXTENSION_PATH || '')).trim();
const token = String(arg('token', process.env.ONBOARD_TOKEN || '')).trim();

if (!cdp || !extPath || !token) {
  console.error(JSON.stringify({ ok: false, error: 'Need --cdp, --path and --token' }));
  process.exit(2);
}

try {
  const browser = await chromium.connectOverCDP(cdp);
  const session = await browser.newBrowserCDPSession();
  let extensionId = '';
  let loadNote = '';

  try {
    const result = await session.send('Extensions.loadUnpacked', { path: path.resolve(extPath) });
    extensionId = result?.id || result?.extensionId || '';
    loadNote = extensionId ? 'loadUnpacked' : 'loadUnpacked-no-id';
  } catch (error) {
    loadNote = error?.message || String(error);
    if (!/already|exists|duplicate/i.test(loadNote)) {
      // Keep going — extension may already be on the profile.
    }
  }

  if (!extensionId) {
    extensionId = await findExtensionIdFromTargets(session);
  }
  if (!extensionId) {
    // Try every path spelling Chromium might have hashed.
    for (const candidate of candidatePaths(extPath)) {
      extensionId = unpackedExtensionId(candidate);
      break;
    }
  }
  if (!extensionId) {
    extensionId = guessExtensionId(extPath);
  }

  const onboardUrl = `chrome-extension://${extensionId}/onboard.html?farmchel-onboard=${encodeURIComponent(token)}`;
  const context = browser.contexts()[0] || (await browser.newContext());
  const page = await context.newPage();
  let statusText = '';
  try {
    await page.goto(onboardUrl, { waitUntil: 'domcontentloaded', timeout: 25000 });
    try {
      await page.waitForFunction(
        () => {
          const text = document.querySelector('#status')?.textContent || '';
          return /загружен|Не удалось|Нет токена|нет Bearer|не удалось разобрать|В токене нет/i.test(text);
        },
        { timeout: 20000 },
      );
    } catch {
      /* keep whatever status we have */
    }
    statusText = await page
      .locator('#status')
      .textContent()
      .catch(() => '');
  } catch (error) {
    console.error(
      JSON.stringify({
        ok: false,
        error: error?.message || String(error),
        extensionId,
        loadNote,
        onboardUrl,
      }),
    );
    await browser.close().catch(() => {});
    process.exit(1);
  }

  const text = (statusText || '').trim();
  const looksOk = /загружен/i.test(text);
  const looksErr = /Не удалось|Нет токена|нет Bearer|не удалось разобрать|В токене нет/i.test(text);
  console.log(
    JSON.stringify({
      ok: looksOk || !looksErr,
      extensionId,
      loadNote,
      status: text.slice(0, 200),
      onboardUrl,
    }),
  );
  await browser.close().catch(() => {});
  process.exit(looksOk || !looksErr ? 0 : 1);
} catch (error) {
  console.error(JSON.stringify({ ok: false, error: error?.message || String(error) }));
  process.exit(1);
}
