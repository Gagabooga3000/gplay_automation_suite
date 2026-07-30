process.on('unhandledRejection', error => console.error('[UNHANDLED]', error));
process.on('uncaughtException', error => console.error('[UNCAUGHT]', error));

import 'dotenv/config';
import path from 'node:path';

import {
  arg,
  bool,
  browserPreflight,
  captureDiagnostics,
  connectToBrowser,
  createLogger,
  createRunArtifacts,
  discoverCdpUrl,
  ensureDir,
  loadJson,
  normalizeConfig,
  stamp,
  validateConfig,
} from './common.mjs';
import * as sections from './sections.mjs';

const ordered = [
  ['privacyPolicy', sections.privacyPolicy],
  ['appAccess', sections.appAccess],
  ['ads', sections.ads],
  ['contentRating', sections.contentRating],
  ['targetAudience', sections.targetAudience],
  ['dataSafety', sections.dataSafety],
  ['governmentApps', sections.governmentApps],
  ['financialFeatures', sections.financialFeatures],
  ['advertisingId', sections.advertisingId],
  ['health', sections.health],
  ['storeSettings', sections.storeSettings],
  ['storeListing', sections.storeListing],
  ['releaseUpload', sections.releaseUpload],
];

const nonRetryableCodes = new Set([
  'CONFIG_INVALID',
  'CONFIG_INVALID_JSON',
  'CONFIG_NOT_FOUND',
  'CDP_URL_MISSING',
  'CDP_CONNECT_FAILED',
  'PLAY_CONSOLE_AUTH',
  'PLAY_CONSOLE_NETWORK',
  'DATA_SAFETY_EXPLICIT_MAP_REQUIRED',
  'SUBMIT_CONFIRMATION_REQUIRED',
  'UPLOAD_FILE_MISSING',
  'SECTION_LOCKED',
  'CONTENT_RATING_QUESTIONNAIRE_NOT_OPEN',
]);

async function runSection(name, handler, page, ctx) {
  const attempts = ctx.config.sectionRetries + 1;
  let lastError;
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    ctx.logger.info('Run section', { section: name, attempt, attempts });
    ctx.logger.section(name, 'running', { attempt });
    try {
      await handler(page, ctx);
      ctx.logger.ok('Section done', { section: name, attempt });
      ctx.logger.section(name, 'done', { attempt });
      return;
    } catch (error) {
      lastError = error;
      await captureDiagnostics(page, ctx.runDir, ctx.artifacts, `${name}_attempt_${attempt}`, error, ctx.logger);
      const canRetry = attempt < attempts && !nonRetryableCodes.has(error?.code);
      ctx.logger.section(name, canRetry ? 'retrying' : 'failed', { attempt, code: error?.code, error: error?.message });
      if (!canRetry) break;
      ctx.logger.warn('Retry section after recoverable failure', {
        section: name,
        nextAttempt: attempt + 1,
        delayMs: ctx.config.sectionRetryDelayMs,
      });
      await page.keyboard.press('Escape').catch(() => {});
      await page.waitForTimeout(ctx.config.sectionRetryDelayMs);
    }
  }
  throw lastError;
}

async function main() {
  const configPath = arg('config', 'automation_config.json');
  const raw = loadJson(configPath);
  const config = normalizeConfig(raw, configPath);
  const dryOverride = arg('dry-run');
  if (dryOverride !== undefined) config.dryRun = bool(dryOverride, true);
  const preflightOnly = bool(arg('preflight-only', false), false);
  const confirmSubmit = bool(arg('confirm-submit', false), false);

  const runDir = path.resolve('logs', `${stamp()}_${config.dryRun ? 'dry_run' : 'run'}`);
  ensureDir(runDir);
  const logger = createLogger(runDir);
  const artifacts = createRunArtifacts(runDir);
  const ctx = { config, logger, artifacts, runDir, confirmSubmit };
  let page;
  let browser;

  logger.info('Starting Google Play Automation Suite', {
    configPath: config.__configPath,
    dryRun: config.dryRun,
    developerId: config.developerId,
    appId: config.appId,
    retries: config.sectionRetries,
  });

  try {
    const validation = validateConfig(config, { preflightOnly });
    for (const warning of validation.warnings) logger.warn(warning);

    const cdpUrl = await discoverCdpUrl(config, logger);
    const connected = await connectToBrowser(cdpUrl, config);
    browser = connected.browser;
    page = connected.page;
    await artifacts.screenshot(page, 'start', config.screenshots, false);
    await browserPreflight(page, config, logger, artifacts);
    if (preflightOnly) {
      logger.ok('Preflight-only finished');
      logger.finish('done', { preflightOnly: true, runDir });
      return;
    }

    for (const [name, handler] of ordered) {
      if (!config.sections[name]) {
        logger.info('Skip section', { section: name });
        logger.section(name, 'skipped');
        continue;
      }
      try {
        await runSection(name, handler, page, ctx);
      } catch (error) {
        logger.error('Section failed', { section: name, code: error?.code, error: error?.message });
        if (config.stopOnError) throw error;
      }
    }

    if (config.sections.submitForReview || config.release.submit) {
      await runSection('submitForReview', sections.submitForReview, page, ctx);
    }
    logger.ok('Run finished', { runDir });
    logger.finish('done', { runDir });
  } catch (error) {
    if (page && !page.isClosed()) {
      await captureDiagnostics(page, runDir, artifacts, 'run_failed', error, logger);
    } else {
      logger.error('Run failed', { code: error?.code, error: error?.message });
    }
    logger.finish('failed', { code: error?.code, error: error?.message, runDir });
    process.exitCode = 1;
  } finally {
    // Disconnect CDP only. NEVER browser.close() — иначе Dolphin/Octo профиль закроется.
    try {
      if (browser) browser.disconnect();
    } catch {
      // ignore
    }
  }
}

await main();
// Exit after disconnect so the desktop UI never waits forever.
// External Dolphin/Octo profile stays open.
process.exit(process.exitCode || 0);
