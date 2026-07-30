import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { chromium } from 'playwright';

export const DEFAULT_TIMEOUT = 8_000;
export const NAVIGATION_TIMEOUT = 75_000;

export function arg(name, fallback = undefined) {
  const direct = `--${name}`;
  const prefix = `${direct}=`;
  const item = process.argv.find(value => value === direct || value.startsWith(prefix));
  if (!item) return fallback;
  return item === direct ? 'true' : item.slice(prefix.length);
}

export function bool(value, fallback = false) {
  if (value === undefined || value === null || value === '') return fallback;
  return ['1', 'true', 'yes', 'y', 'on'].includes(String(value).trim().toLowerCase());
}

export function numberValue(value, fallback, min = -Infinity, max = Infinity) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? Math.min(max, Math.max(min, parsed)) : fallback;
}

export function escapeRegex(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function textRx(value, exact = true) {
  return new RegExp(exact ? `^\\s*${escapeRegex(value)}\\s*$` : escapeRegex(value), 'i');
}

export function safeName(input) {
  return String(input || 'item')
    .replace(/[^\p{L}\p{N}._-]+/gu, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 100) || 'item';
}

export function stamp() {
  const value = new Date();
  const pad = number => String(number).padStart(2, '0');
  return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}_${pad(value.getHours())}-${pad(value.getMinutes())}-${pad(value.getSeconds())}`;
}

export function ensureDir(directory) {
  fs.mkdirSync(directory, { recursive: true });
}

export function loadJson(file) {
  const absolute = path.resolve(file);
  let raw;
  try {
    raw = fs.readFileSync(absolute, 'utf8').replace(/^\uFEFF/, '');
  } catch (error) {
    throw makeError(`Config file cannot be read: ${absolute}`, 'CONFIG_NOT_FOUND', { cause: error?.message });
  }
  try {
    return JSON.parse(raw);
  } catch (error) {
    throw makeError(`Config contains invalid JSON: ${absolute}`, 'CONFIG_INVALID_JSON', { cause: error?.message });
  }
}

function clone(value) {
  return JSON.parse(JSON.stringify(value ?? {}));
}

export function normalizeConfig(input, configPath = 'automation_config.json') {
  const config = clone(input);
  const configDir = path.dirname(path.resolve(configPath));
  config.developerId = String(config.developerId || '').trim();
  config.appId = String(config.appId || '').trim();
  config.dryRun = config.dryRun !== false;
  config.authWaitMs = numberValue(config.authWaitMs, 180_000, 30_000, 900_000);
  config.screenshots = config.screenshots !== false;
  config.actionScreenshots = config.actionScreenshots === true;
  config.stopOnError = config.stopOnError !== false;
  config.sectionRetries = numberValue(config.sectionRetries, 2, 0, 5);
  config.sectionRetryDelayMs = numberValue(config.sectionRetryDelayMs, 1_200, 200, 30_000);
  config.confirmBeforeLegalSubmit = config.confirmBeforeLegalSubmit !== false;

  config.sections = {
    privacyPolicy: true,
    appAccess: true,
    ads: true,
    contentRating: true,
    targetAudience: true,
    dataSafety: true,
    governmentApps: true,
    financialFeatures: true,
    advertisingId: true,
    health: true,
    storeSettings: true,
    storeListing: true,
    releaseUpload: false,
    submitForReview: false,
    ...(config.sections || {}),
  };

  config.privacyPolicy = {
    ...(config.privacyPolicy || {}),
    url: config.privacyPolicy?.url ?? config.privacyPolicyUrl ?? '',
  };
  const legacyLogin = config.appAccess?.login || {};
  config.appAccess = {
    ...(config.appAccess || {}),
    requiresLogin: config.appAccess?.requiresLogin === true,
    username: config.appAccess?.username ?? legacyLogin.username ?? '',
    password: config.appAccess?.password ?? legacyLogin.password ?? '',
    instructions: config.appAccess?.instructions ?? legacyLogin.instructions ?? '',
  };
  config.ads = { containsAds: false, ...(config.ads || {}) };
  config.contentRating = {
    category: 'All Other App Types',
    email: config.contactEmail || '',
    answers: {},
    ...(config.contentRating || {}),
  };
  if (config.contentRating.allAnswersNo === undefined) {
    config.contentRating.allAnswersNo = config.contentRating.genericAllNo !== false;
  }
  config.targetAudience = {
    ageGroups: ['18 and over'],
    appealsToChildren: false,
    restrictMinors: false,
    ...(config.targetAudience || {}),
  };
  config.dataSafety = { skip: false, collectsOrSharesData: false, ...(config.dataSafety || {}) };
  config.governmentApps = { isGovernmentApp: false, ...(config.governmentApps || {}) };
  config.financialFeatures = { hasFinancialFeatures: false, selectedFeatures: [], ...(config.financialFeatures || {}) };
  config.advertisingId = { usesAdvertisingId: false, ...(config.advertisingId || {}) };
  config.health = { hasHealthFeatures: false, selectedFeatures: [], ...(config.health || {}) };
  config.storeSettings = {
    category: config.storeCategory || 'Tools',
    contactEmail: config.contactEmail || '',
    website: '',
    phone: '',
    ...(config.storeSettings || {}),
  };
  config.storeListing = {
    appName: '',
    shortDescription: '',
    fullDescription: '',
    iconPath: '',
    featureGraphicPath: '',
    phoneScreenshots: [],
    sevenInchScreenshots: [],
    tenInchScreenshots: [],
    ...(config.storeListing || {}),
  };
  if (!config.storeListing.phoneScreenshots?.length && config.storeListing.screenshots?.length) {
    config.storeListing.phoneScreenshots = config.storeListing.screenshots;
  }
  config.release = {
    track: 'internal-testing',
    aabPath: '',
    releaseName: '',
    releaseNotes: '',
    saveRelease: false,
    submit: false,
    ...(config.release || {}),
  };

  const resolveFile = value => {
    const text = String(value || '').trim();
    return text ? path.resolve(configDir, text) : '';
  };
  const resolveFiles = values => (Array.isArray(values) ? values : values ? [values] : []).map(resolveFile).filter(Boolean);
  config.storeListing.iconPath = resolveFile(config.storeListing.iconPath);
  config.storeListing.featureGraphicPath = resolveFile(config.storeListing.featureGraphicPath);
  config.storeListing.phoneScreenshots = resolveFiles(config.storeListing.phoneScreenshots);
  config.storeListing.sevenInchScreenshots = resolveFiles(config.storeListing.sevenInchScreenshots);
  config.storeListing.tenInchScreenshots = resolveFiles(config.storeListing.tenInchScreenshots);
  const assetFolder = config.storeListing.iconPath ? path.dirname(config.storeListing.iconPath) : '';
  if (assetFolder && fs.existsSync(assetFolder) && !config.storeListing.phoneScreenshots.length) {
    const discovered = fs.readdirSync(assetFolder)
      .filter(name => /^(screenshot|phone|screen|store)[-_0-9]*.*\.(png|jpe?g|webp)$/i.test(name))
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }))
      .map(name => path.join(assetFolder, name));
    config.storeListing.phoneScreenshots = discovered;
    config.storeListing.screenshots = discovered;
  }
  config.release.aabPath = resolveFile(config.release.aabPath);
  config.uuid = String(config.uuid || config.profileId || '').trim();
  config.profile = String(config.profile || '').trim();
  // Lock provider for this job so leftover .env cannot change Octo↔Dolphin mid-run.
  config.browserProvider = browserProvider(config);
  config.__configPath = path.resolve(configPath);
  return config;
}

function validEmail(value) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(value || '').trim());
}

function required(errors, condition, message) {
  if (!condition) errors.push(message);
}

function validateFiles(errors, label, values) {
  for (const file of values.filter(Boolean)) {
    if (!fs.existsSync(file)) errors.push(`${label} does not exist: ${file}`);
  }
}

export function validateConfig(config, options = {}) {
  const errors = [];
  const warnings = [];
  required(errors, /^\d+$/.test(config.developerId), 'developerId must contain digits from a Play Console URL');
  required(errors, /^\d+$/.test(config.appId), 'appId must contain digits from a Play Console URL');
  if (options.preflightOnly) {
    if (errors.length) throw makeError(`Configuration validation failed:\n- ${errors.join('\n- ')}`, 'CONFIG_INVALID', { errors, warnings });
    return { warnings };
  }

  if (config.sections.privacyPolicy) {
    required(errors, /^https?:\/\//i.test(config.privacyPolicy.url), 'Privacy policy URL must start with http:// or https://');
  }
  if (config.sections.appAccess && config.appAccess.requiresLogin) {
    required(errors, Boolean(config.appAccess.instructions), 'App Access instructions are required when special access is enabled');
  }
  if (config.sections.contentRating) {
    required(errors, validEmail(config.contentRating.email || config.storeSettings.contactEmail), 'A valid Content Rating email is required');
    required(errors, Boolean(config.contentRating.category), 'Content Rating category is required');
  }
  if (config.sections.targetAudience) {
    required(errors, Array.isArray(config.targetAudience.ageGroups) && config.targetAudience.ageGroups.length > 0, 'Select at least one target audience age group');
  }
  if (config.sections.dataSafety && !config.dataSafety.skip && !config.dataSafety.collectsOrSharesData) {
    warnings.push('Data Safety is enabled without collected data; the runner will answer "No" automatically');
  }
  if (config.sections.dataSafety && !config.dataSafety.skip && config.dataSafety.collectsOrSharesData) {
    required(
      errors,
      Boolean(config.dataSafety.answers && Object.keys(config.dataSafety.answers).length),
      'Data Safety collectsOrSharesData=true requires explicit dataSafety.answers; automatic guessing is disabled',
    );
  }
  if (config.sections.storeSettings) {
    required(errors, Boolean(config.storeSettings.category), 'Store category is required');
    required(errors, validEmail(config.storeSettings.contactEmail), 'A valid Store contact email is required');
  }
  if (config.sections.storeListing) {
    const listing = config.storeListing;
    required(
      errors,
      listing.appName.length > 0 && listing.appName.length <= 30,
      `App name must contain 1–30 characters (got ${listing.appName.length})`,
    );
    required(
      errors,
      listing.shortDescription.length > 0 && listing.shortDescription.length <= 80,
      `Short description must contain 1–80 characters (got ${listing.shortDescription.length})`,
    );
    required(
      errors,
      listing.fullDescription.length > 0 && listing.fullDescription.length <= 4_000,
      `Full description must contain 1–4000 characters (got ${listing.fullDescription.length})`,
    );
    validateFiles(errors, 'App icon', [listing.iconPath]);
    validateFiles(errors, 'Feature graphic', [listing.featureGraphicPath]);
    validateFiles(errors, 'Phone screenshot', listing.phoneScreenshots);
    validateFiles(errors, '7-inch screenshot', listing.sevenInchScreenshots);
    validateFiles(errors, '10-inch screenshot', listing.tenInchScreenshots);
    if (!listing.iconPath) warnings.push('Store Listing icon path is empty');
    if (!listing.featureGraphicPath) warnings.push('Store Listing feature graphic path is empty');
    if (!listing.phoneScreenshots.length) warnings.push('Store Listing phone screenshots are empty');
  }
  if (config.sections.releaseUpload) {
    required(errors, Boolean(config.release.aabPath), 'AAB path is required for release upload');
    validateFiles(errors, 'AAB', [config.release.aabPath]);
  }
  if (errors.length) throw makeError(`Configuration validation failed:\n- ${errors.join('\n- ')}`, 'CONFIG_INVALID', { errors, warnings });
  return { warnings };
}

export function redact(value) {
  const text = String(value ?? '');
  if (/^[^\s@]+@[^\s@]+$/.test(text)) return text.replace(/^(.{2}).*(@.*)$/, '$1***$2');
  if (text.length > 120) return `${text.slice(0, 117)}...`;
  return text;
}

function sanitizeData(value, key = '') {
  if (value === null || value === undefined) return value;
  if (/password|token|secret|cookie/i.test(key)) return '[REDACTED]';
  if (Array.isArray(value)) return value.map(item => sanitizeData(item));
  if (typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([childKey, item]) => [childKey, sanitizeData(item, childKey)]));
  }
  return typeof value === 'string' ? redact(value) : value;
}

export function createLogger(runDir) {
  ensureDir(runDir);
  const logFile = path.join(runDir, 'run.log');
  const jsonlFile = path.join(runDir, 'events.jsonl');
  const summaryFile = path.join(runDir, 'summary.json');
  const summary = { startedAt: new Date().toISOString(), sections: {}, status: 'running' };

  function line(level, message, data) {
    const safeData = data ? sanitizeData(data) : null;
    const timestamp = new Date().toISOString();
    const rendered = `[${timestamp}] [${level}] ${message}`;
    const suffix = safeData ? ` ${JSON.stringify(safeData)}` : '';
    console.log(rendered + suffix);
    fs.appendFileSync(logFile, rendered + suffix + '\n', 'utf8');
    fs.appendFileSync(jsonlFile, JSON.stringify({ ts: timestamp, level, msg: message, data: safeData }) + '\n', 'utf8');
  }

  function saveSummary() {
    fs.writeFileSync(summaryFile, JSON.stringify(summary, null, 2), 'utf8');
  }

  return {
    info: (message, data) => line('INFO', message, data),
    ok: (message, data) => line('OK', message, data),
    warn: (message, data) => line('WARN', message, data),
    error: (message, data) => line('ERROR', message, data),
    section(name, status, details = {}) {
      summary.sections[name] = { status, at: new Date().toISOString(), ...sanitizeData(details) };
      saveSummary();
    },
    finish(status, details = {}) {
      summary.status = status;
      summary.finishedAt = new Date().toISOString();
      Object.assign(summary, sanitizeData(details));
      saveSummary();
    },
    logFile,
    jsonlFile,
    summaryFile,
  };
}

export function makeError(message, code = 'AUTOMATION_ERROR', details = {}) {
  const error = new Error(message);
  error.code = code;
  error.details = details;
  return error;
}

export function appBase(config) {
  return `https://play.google.com/console/u/0/developers/${config.developerId}/app/${config.appId}`;
}

export function browserProvider(config = {}) {
  // Priority: explicit job fields → profile-id shape → env fallback.
  // Never let a stale .env provider override an explicit Octo/Dolphin job.
  const fromConfig = String(
    config.browserProvider
    || config.browser_type
    || config.browser
    || '',
  ).trim().toLowerCase();
  if (fromConfig.includes('dolphin') || fromConfig === 'anty' || fromConfig === 'dolf') return 'dolphin';
  if (fromConfig.includes('octo')) return 'octo';

  const profileId = String(config.uuid || config.profileId || '').replaceAll('-', '').trim();
  if (/^\d{3,}$/.test(profileId)) return 'dolphin';
  if (/^[0-9a-f]{32}$/i.test(profileId)) return 'octo';

  const profileName = String(config.profile || '').trim().toUpperCase();
  if (profileName.startsWith('DOLF')) return 'dolphin';

  const fromEnv = String(process.env.BROWSER_PROVIDER || '').trim().toLowerCase();
  if (fromEnv.includes('dolphin') || fromEnv === 'anty' || fromEnv === 'dolf') return 'dolphin';
  return 'octo';
}

/** Probe CDP without AbortSignal.timeout (Windows-safe). */
export function cdpEndpointAlive(endpoint, timeoutMs = 2500) {
  const value = String(endpoint || '').trim();
  if (!value) return Promise.resolve(false);

  let httpUrl = value;
  if (value.startsWith('ws://') || value.startsWith('wss://')) {
    httpUrl = value
      .replace(/^ws:/i, 'http:')
      .replace(/^wss:/i, 'https:')
      .replace(/\/devtools\/browser\/.*$/i, '/json/version');
  } else {
    httpUrl = `${value.replace(/\/+$/, '')}/json/version`;
  }

  let parsed;
  try {
    parsed = new URL(httpUrl);
  } catch {
    return Promise.resolve(false);
  }

  return new Promise(resolve => {
    const req = http.get(
      {
        hostname: parsed.hostname,
        port: parsed.port || (parsed.protocol === 'https:' ? 443 : 80),
        path: `${parsed.pathname}${parsed.search || ''}`,
        timeout: timeoutMs,
      },
      res => {
        res.resume();
        resolve(res.statusCode >= 200 && res.statusCode < 500);
      },
    );
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });
    req.on('error', () => resolve(false));
  });
}

function octoEnvEndpoint() {
  const octo = String(process.env.OCTO_CDP_URL || '').trim();
  const dolphin = String(process.env.DOLPHIN_CDP_URL || '').trim();
  // Old builds mirrored Dolphin CDP into OCTO_CDP_URL — never reuse that for Octo.
  if (!octo) return '';
  if (dolphin && octo === dolphin) return '';
  return octo;
}

async function acceptEndpoint(endpoint, logger, meta = {}) {
  const value = String(endpoint || '').trim();
  if (!value) return '';
  const alive = await cdpEndpointAlive(value);
  if (!alive) {
    logger.warn('Ignoring dead CDP endpoint', { endpoint: value, ...meta });
    return '';
  }
  logger.info('Using live CDP endpoint', { endpoint: value, ...meta });
  return value;
}

export async function discoverCdpUrl(config, logger) {
  const provider = browserProvider(config);
  logger.info('Browser provider for CDP discovery', {
    provider,
    configProvider: config.browserProvider || config.browser_type || '',
    profileId: config.uuid || '',
    profile: config.profile || '',
  });

  if (provider === 'dolphin') {
    const wantedId = String(config.uuid || '').trim();
    // Prefer FILE binding over process.env — parent always sets DOLPHIN_PROFILE_ID
    // to the *wanted* id, which previously rebound another console's CDP.
    let fileId = '';
    let fileEndpoint = '';
    try {
      const envText = fs.existsSync('.env') ? fs.readFileSync('.env', 'utf8') : '';
      fileId = (envText.match(/^DOLPHIN_PROFILE_ID=(.*)$/m)?.[1] || '').trim();
      fileEndpoint = (envText.match(/^DOLPHIN_CDP_URL=(.*)$/m)?.[1] || '').trim();
    } catch {
      /* ignore */
    }
    const savedId = fileId || String(process.env.DOLPHIN_PROFILE_ID || '').trim();
    const envEndpoint = (fileId && fileId === wantedId ? fileEndpoint : '')
      || (String(process.env.DOLPHIN_PROFILE_ID || '').trim() === wantedId
        ? String(process.env.DOLPHIN_CDP_URL || '').trim()
        : '');
    if (wantedId && savedId && wantedId !== savedId) {
      logger.warn('Ignoring stale Dolphin CDP from another profile', {
        wantedId,
        savedId,
        endpoint: fileEndpoint || process.env.DOLPHIN_CDP_URL || '',
      });
      return '';
    }
    if (!envEndpoint) {
      logger.warn('No trusted Dolphin CDP for this profile', { wantedId, savedId: savedId || '—' });
      return '';
    }
    if (envEndpoint && wantedId && !savedId) {
      logger.warn('Ignoring unbound Dolphin CDP (no DOLPHIN_PROFILE_ID binding)', {
        wantedId,
        endpoint: envEndpoint,
      });
      return '';
    }
    return acceptEndpoint(envEndpoint, logger, {
      provider: 'dolphin',
      profileId: savedId || wantedId || 'unknown',
    });
  }

  // Octo: prefer Local API active profile for THIS uuid, then live env CDP.
  const localApi = String(process.env.OCTO_LOCAL_API || 'http://127.0.0.1:58888').replace(/\/+$/, '');
  const wantedUuid = String(config.uuid || process.env.OCTO_PROFILE_UUID || '').replaceAll('-', '').toLowerCase();
  try {
    const response = await fetch(`${localApi}/api/profiles/active`, { signal: AbortSignal.timeout(8_000) });
    if (response.ok) {
      const payload = await response.json();
      const profiles = Array.isArray(payload) ? payload : payload?.data || [];
      const matched = profiles.find(
        item => wantedUuid && String(item.uuid || '').replaceAll('-', '').toLowerCase() === wantedUuid,
      );
      if (matched) {
        const endpoint = matched.ws_endpoint || matched.wsEndpoint || (matched.debug_port ? `http://127.0.0.1:${matched.debug_port}` : '');
        const live = await acceptEndpoint(endpoint, logger, { provider: 'octo', uuid: matched.uuid, source: 'active-api' });
        if (live) return live;
      } else if (wantedUuid) {
        logger.warn('Wanted Octo profile is not in active list', { wantedUuid, active: profiles.length });
      }
    } else {
      logger.warn('Octo Local API active profiles request failed', { status: response.status });
    }
  } catch (error) {
    logger.warn('Could not discover active Octo profile', { error: error?.message });
  }

  const envEndpoint = octoEnvEndpoint();
  const savedOctoUuid = String(process.env.OCTO_PROFILE_UUID || '').replaceAll('-', '').toLowerCase();
  if (envEndpoint && wantedUuid && savedOctoUuid && wantedUuid !== savedOctoUuid) {
    logger.warn('Ignoring stale Octo CDP from another profile', {
      wantedUuid,
      savedOctoUuid,
      endpoint: envEndpoint,
    });
    return '';
  }
  return acceptEndpoint(envEndpoint, logger, { provider: 'octo', source: 'env' });
}

export async function connectToBrowser(cdpUrl, config = {}) {
  const providerLabel = browserProvider(config) === 'dolphin' ? 'Dolphin' : 'Octo';
  if (!cdpUrl) {
    throw makeError(
      `${providerLabel} CDP endpoint is missing. `
      + 'Профиль не открыт или открыт без automation/debug. '
      + 'Откройте нужный профиль (кнопка «1. Открыть профиль») и повторите.',
      'CDP_URL_MISSING',
    );
  }
  let browser;
  try {
    browser = await chromium.connectOverCDP(cdpUrl, { timeout: 25_000 });
  } catch (error) {
    throw makeError(`Cannot connect to ${providerLabel} browser at ${cdpUrl}: ${error?.message}`, 'CDP_CONNECT_FAILED');
  }
  const context = browser.contexts()[0];
  if (!context) throw makeError(`${providerLabel} CDP connection has no browser context`, 'CDP_CONTEXT_MISSING');
  let page = context.pages().find(item => item.url().includes('play.google.com/console')) || context.pages().find(item => !item.isClosed());
  if (!page) page = await context.newPage();
  page.setDefaultTimeout(DEFAULT_TIMEOUT);
  page.setDefaultNavigationTimeout(NAVIGATION_TIMEOUT);
  await page.bringToFront();
  return { browser, context, page };
}

export async function waitForSpinnersHidden(page, timeout = 1_500) {
  await page.locator('material-spinner:visible, [role="progressbar"]:visible')
    .first()
    .waitFor({ state: 'hidden', timeout })
    .catch(() => {});
}

export async function waitForPlayConsoleReady(page, timeout = 12_000) {
  const interactiveSelector = [
    'console-content input',
    'console-content material-radio',
    'console-content textarea',
    'console-content [role="radio"]',
    'console-content [role="checkbox"]',
    'console-content button',
    'console-content console-button-set button',
    'console-button-set button',
    'main input[type="radio"]',
    'main input[type="url"]',
    'main input[type="email"]',
    'main textarea',
    '[role="main"] input[type="radio"]',
    '[role="main"] input[type="url"]',
    '[role="main"] input[type="email"]',
    '[role="main"] textarea',
    'input[type="radio"]',
    'input[type="url"]',
    'input[type="email"]',
    'textarea',
  ].join(', ');
  const footerPattern = /product updates|status dashboard|help|privacy|terms of service|developer distribution agreement|©\s*\d{4}\s*google/ig;
  const deadline = Date.now() + timeout;

  while (Date.now() < deadline) {
    await waitForSpinnersHidden(page, Math.min(800, Math.max(200, deadline - Date.now())));

    const bodyText = await page.locator('body').innerText({ timeout: 800 }).catch(() => '');
    const mainText = await page.locator('console-content, main, [role="main"]').first().innerText({ timeout: 800 }).catch(() => '');
    const loading = /loading google play console/i.test(mainText || bodyText);
    const interactive = await page.locator(interactiveSelector).evaluateAll(elements => elements.some(element => {
      const rect = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return rect.width > 0
        && rect.height > 0
        && style.visibility !== 'hidden'
        && style.display !== 'none';
    })).catch(() => false);
    // Play Console keeps hidden loading/a11y text in the DOM after the real form is usable.
    // A visible form control is stronger readiness evidence than that stale text.
    if (interactive) return true;

    if (!loading) {
      const meaningful = (mainText || bodyText).replace(footerPattern, '').replace(/loading google play console/ig, '').trim();
      if (meaningful.length > 80) return true;
    }

    await page.waitForTimeout(120);
  }
  return false;
}

async function sectionContentSignature(page) {
  return page.locator('console-content, main, [role="main"]').evaluateAll(elements => {
    const visible = elements.filter(element => {
      const rect = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
    });
    const text = visible
      .map(element => String(element.innerText || '').replace(/\s+/g, ' ').trim())
      .filter(Boolean)
      .join(' | ')
      .slice(0, 600);
    const controls = visible.reduce(
      (total, element) => total + element.querySelectorAll('input, textarea, button, [role="radio"], [role="checkbox"]').length,
      0,
    );
    return `${document.title}|${controls}|${text}`;
  }).catch(() => '');
}

export async function waitForUi(page, { timeout = 12_000, settle = 250, mode = 'full' } = {}) {
  if (mode === 'none') {
    if (settle > 0) await page.waitForTimeout(settle);
    return true;
  }
  if (mode === 'quick') {
    await waitForSpinnersHidden(page, Math.min(timeout, 2_000));
    if (settle > 0) await page.waitForTimeout(Math.min(settle, 80));
    return true;
  }
  if (mode === 'navigation') {
    await page.waitForLoadState('domcontentloaded', { timeout }).catch(() => {});
    const ready = await waitForPlayConsoleReady(page, timeout);
    if (settle > 0) await page.waitForTimeout(settle);
    return ready;
  }
  await page.waitForLoadState('domcontentloaded', { timeout }).catch(() => {});
  await page.locator('body').waitFor({ state: 'visible', timeout: Math.min(timeout, 3_000) }).catch(() => {});
  const ready = await waitForPlayConsoleReady(page, timeout);
  if (settle > 0) await page.waitForTimeout(settle);
  return ready;
}

export function createRunArtifacts(runDir) {
  let screenshotNumber = 0;
  return {
    async screenshot(page, label, enabled = true, fullPage = true) {
      if (!enabled || page.isClosed()) return '';
      screenshotNumber += 1;
      const file = path.join(runDir, `${String(screenshotNumber).padStart(4, '0')}_${safeName(label)}.png`);
      await page.screenshot({ path: file, fullPage, timeout: 30_000 }).catch(() => {});
      return file;
    },
  };
}

export async function visibleControls(page) {
  return page.evaluate(() => {
    const selector = [
      'button', 'a', 'input', 'textarea', 'select', '[role="button"]', '[role="radio"]',
      '[role="checkbox"]', '[role="option"]', '[contenteditable="true"]', 'material-select',
    ].join(',');
    return [...document.querySelectorAll(selector)].map((element, index) => {
      const rect = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      const labels = element.labels ? [...element.labels].map(item => item.innerText?.trim()).filter(Boolean) : [];
      const value = element.type === 'password' ? '[REDACTED]' : String(element.value || '').slice(0, 300);
      return {
        index,
        tag: element.tagName.toLowerCase(),
        type: element.getAttribute('type') || '',
        role: element.getAttribute('role') || '',
        name: element.getAttribute('name') || '',
        ariaLabel: element.getAttribute('aria-label') || '',
        title: element.getAttribute('title') || '',
        text: String(element.innerText || element.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 500),
        labels,
        value,
        checked: 'checked' in element ? Boolean(element.checked) : element.getAttribute('aria-checked'),
        disabled: Boolean(element.disabled) || element.getAttribute('aria-disabled') === 'true',
        visible: rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none',
        rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
      };
    }).filter(item => item.visible);
  }).catch(() => []);
}

export async function captureDiagnostics(page, runDir, artifacts, label, error, logger) {
  const safe = safeName(label);
  const screenshotFile = await artifacts.screenshot(page, `error_${safe}`, true, true);
  const htmlFile = path.join(runDir, `${safe}_error-page.html`);
  const controlsFile = path.join(runDir, `${safe}_visible-controls.json`);
  await fs.promises.writeFile(htmlFile, await page.content().catch(() => ''), 'utf8').catch(() => {});
  await fs.promises.writeFile(
    controlsFile,
    JSON.stringify({ url: page.url(), title: await page.title().catch(() => ''), controls: await visibleControls(page) }, null, 2),
    'utf8',
  ).catch(() => {});
  logger.error(String(error?.message || error), { code: error?.code, screenshotFile, htmlFile, controlsFile });
  return { screenshotFile, htmlFile, controlsFile };
}

function isPlayConsoleSignedOut(url, body = '') {
  const currentUrl = String(url || '');
  const text = String(body || '');
  if (/accounts\.google\.com|\/signin/i.test(currentUrl)) return true;
  if (/play\.google\.com\/console\/about\/?/i.test(currentUrl)) return true;
  if (/sign in to continue|войдите в аккаунт|create a developer account/i.test(text)) return true;
  return false;
}

function isPlayConsoleReady(url) {
  const currentUrl = String(url || '');
  if (!/play\.google\.com\/console/i.test(currentUrl)) return false;
  if (/play\.google\.com\/console\/about\/?/i.test(currentUrl)) return false;
  // Signed-in console: developer home or deep app routes.
  return /\/developers\/|\/u\/\d+\/(developers|apps)\//i.test(currentUrl);
}

function extractDeveloperIdFromUrl(url) {
  const match = String(url || '').match(/\/developers\/(\d+)/);
  return match ? match[1] : '';
}

export async function waitForGoogleLogin(page, logger, {
  timeoutMs = 180_000,
  targetUrl = 'https://play.google.com/console',
} = {}) {
  const deadline = Date.now() + timeoutMs;
  logger.warn('Google login required in the antidetect profile. Log in manually in the opened browser...', {
    timeoutSec: Math.round(timeoutMs / 1000),
    targetUrl,
  });
  logger.warn('Профиль НЕ закрываем. Войдите в Google в этом же окне Dolphin/Octo.');
  try {
    if (!page.isClosed()) {
      await page.goto(targetUrl, { waitUntil: 'domcontentloaded', timeout: 60_000 }).catch(() => {});
    }
  } catch (error) {
    logger.warn('Could not navigate to login page', { error: error?.message });
  }
  while (Date.now() < deadline) {
    try {
      if (page.isClosed()) {
        logger.warn('Browser page closed while waiting for Google login — leaving profile alone, failing wait.');
        return false;
      }
      const currentUrl = page.url();
      const body = await page.locator('body').innerText({ timeout: 3_000 }).catch(() => '');
      if (!isPlayConsoleSignedOut(currentUrl, body) && isPlayConsoleReady(currentUrl)) {
        logger.ok('Google session detected', { currentUrl });
        return true;
      }
      await page.waitForTimeout(2_000);
    } catch (error) {
      const message = String(error?.message || error);
      if (/has been closed|Target closed|browser has been closed/i.test(message)) {
        logger.warn('Browser disconnected while waiting for login (profile left as-is)', { error: message });
        return false;
      }
      await new Promise(resolve => setTimeout(resolve, 2_000));
    }
  }
  return false;
}

export async function browserPreflight(page, config, logger, artifacts) {
  const url = 'https://play.google.com/console';
  logger.info('Preflight: checking Play Console connectivity', { url });
  let navigationError = '';
  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60_000 });
  } catch (error) {
    navigationError = String(error?.message || error);
  }
  await waitForUi(page, { timeout: 15_000 });
  await artifacts.screenshot(page, 'preflight_play_console', config.screenshots, false);
  let currentUrl = page.url();
  let title = await page.title().catch(() => '');
  let body = await page.locator('body').innerText({ timeout: 5_000 }).catch(() => '');
  const evidence = `${navigationError}\n${currentUrl}\n${title}\n${body}`;
  if (/ERR_PROXY|No Internet|proxy server|site can['’]?t be reached|DNS_PROBE|ERR_TUNNEL/i.test(evidence)) {
    throw makeError('Play Console is unreachable inside the browser profile. Check the profile proxy/network.', 'PLAY_CONSOLE_NETWORK');
  }

  if (isPlayConsoleSignedOut(currentUrl, body) || !isPlayConsoleReady(currentUrl)) {
    const waited = await waitForGoogleLogin(page, logger, {
      timeoutMs: numberValue(config.authWaitMs, 180_000, 30_000, 900_000),
      targetUrl: url,
    });
    currentUrl = page.url();
    title = await page.title().catch(() => '');
    body = await page.locator('body').innerText({ timeout: 5_000 }).catch(() => '');
    await artifacts.screenshot(page, 'preflight_after_login_wait', config.screenshots, false);
    if (!waited || isPlayConsoleSignedOut(currentUrl, body) || !isPlayConsoleReady(currentUrl)) {
      throw makeError(
        'В профиле Dolphin/Octo нет входа в Google Play Console. Войдите в нужный Google-аккаунт в открытом браузере и перезапустите.',
        'PLAY_CONSOLE_AUTH',
      );
    }
  }

  if (!/play\.google\.com\/console/i.test(currentUrl)) {
    throw makeError(`Preflight ended on an unexpected URL: ${currentUrl}`, 'PLAY_CONSOLE_REDIRECT');
  }

  // Guard against attaching to the wrong Dolphin/Octo profile (wrong Google account / console).
  const expectedDeveloperId = String(config.developerId || '').trim();
  const actualDeveloperId = extractDeveloperIdFromUrl(currentUrl);
  if (expectedDeveloperId && actualDeveloperId && expectedDeveloperId !== actualDeveloperId) {
    throw makeError(
      `Открыт чужой Play Console: в браузере developers/${actualDeveloperId}, а в задаче нужен ${expectedDeveloperId}. `
      + 'Закройте неверный профиль Dolphin/Octo и запустите нужный заново (не продолжаем, чтобы не заполнить чужую консоль).',
      'PLAY_CONSOLE_WRONG_ACCOUNT',
      { expectedDeveloperId, actualDeveloperId, currentUrl },
    );
  }

  logger.ok('Preflight OK', { currentUrl, title, developerId: actualDeveloperId || expectedDeveloperId || undefined });
}

export async function openSection(page, config, route, section, ctx, options = {}) {
  const url = `${appBase(config)}/${String(route).replace(/^\/+/, '')}`;
  const expectedPath = String(route).replace(/^\/+/, '').split('?')[0];
  const previousUrl = page.url();
  const previousSignature = await sectionContentSignature(page);
  ctx.logger.info('Open section', { section, url });
  let reached = false;
  let lastError;
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      await page.goto(url, { waitUntil: 'commit', timeout: NAVIGATION_TIMEOUT });
    } catch (error) {
      lastError = error;
    }
    await page.waitForTimeout(250);
    if (page.url().includes(expectedPath)) {
      reached = true;
      break;
    }
    ctx.logger.warn('Section navigation landed on a stale page; retrying', {
      section,
      attempt,
      expectedPath,
      actualUrl: page.url(),
    });
  }
  if (!reached) {
    throw makeError(
      `Navigation failed for ${section}; expected ${expectedPath}, got ${page.url()}: ${lastError?.message || 'stale page'}`,
      'SECTION_NAVIGATION',
      { section, url, actualUrl: page.url() },
    );
  }
  if (previousUrl !== page.url() && previousSignature) {
    const transitionDeadline = Date.now() + 10_000;
    while (Date.now() < transitionDeadline) {
      const currentSignature = await sectionContentSignature(page);
      if (currentSignature && currentSignature !== previousSignature) break;
      await page.waitForTimeout(100);
    }
  }
  if (options.reload) {
    ctx.logger.info('Reload section page', { section, url: page.url() });
    try {
      await page.reload({ waitUntil: 'commit', timeout: 20_000 });
    } catch (error) {
      ctx.logger.warn('Reload timeout; checking the rendered UI', { section, error: error?.message });
    }
  }

  let ready = await waitForUi(page, { mode: 'navigation', timeout: 15_000, settle: 80 });
  if (!ready) {
    ctx.logger.warn('Section UI did not become interactive; reloading once', { section, actualUrl: page.url() });
    await page.reload({ waitUntil: 'commit', timeout: 20_000 }).catch(() => {});
    ready = await waitForUi(page, { mode: 'navigation', timeout: 15_000, settle: 80 });
  }
  if (!ready) {
    throw makeError(`Section UI did not load: ${section}`, 'SECTION_NOT_READY', { section, url, actualUrl: page.url() });
  }
  if (isPlayConsoleSignedOut(page.url())) {
    const waited = await waitForGoogleLogin(page, ctx.logger, {
      timeoutMs: numberValue(config.authWaitMs, 180_000, 30_000, 900_000),
      targetUrl: url,
    });
    if (!waited || isPlayConsoleSignedOut(page.url())) {
      throw makeError('Google session expired while opening a section. Log in in the opened browser and retry.', 'PLAY_CONSOLE_AUTH');
    }
    await page.goto(url, { waitUntil: 'commit', timeout: NAVIGATION_TIMEOUT }).catch(() => {});
    await waitForUi(page, { mode: 'navigation', timeout: 15_000, settle: 80 });
  }
  if (config.screenshots) await ctx.artifacts.screenshot(page, `${section}_before`, true, true);
  return url;
}

export async function finishSection(page, config, section, ctx) {
  if (config.screenshots) await ctx.artifacts.screenshot(page, `${section}_after`, true, true);
}
