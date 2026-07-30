import fs from 'node:fs';
import path from 'node:path';

import { DEFAULT_TIMEOUT, escapeRegex, makeError, redact, textRx, waitForUi } from './common.mjs';

function list(value) {
  return (Array.isArray(value) ? value : [value]).filter(item => item !== undefined && item !== null && String(item).trim());
}

async function firstVisible(locators, timeout = DEFAULT_TIMEOUT) {
  const deadline = Date.now() + timeout;
  const pollMs = timeout <= 2_000 ? 50 : 80;
  do {
    for (const locator of locators) {
      const count = await locator.count().catch(() => 0);
      for (let index = 0; index < Math.min(count, 12); index += 1) {
        const item = locator.nth(index);
        if (await item.isVisible().catch(() => false)) return item;
      }
    }
    if (Date.now() >= deadline) break;
    await new Promise(resolve => setTimeout(resolve, pollMs));
  } while (true);
  return null;
}

async function enabled(locator) {
  if (!(await locator.isEnabled().catch(() => false))) return false;
  return (await locator.getAttribute('aria-disabled').catch(() => null)) !== 'true';
}

async function checked(locator) {
  const native = await locator.isChecked().catch(() => null);
  if (native !== null) return native;
  return (await locator.getAttribute('aria-checked').catch(() => 'false')) === 'true';
}

function actionContext(ctx, section) {
  return { logger: ctx.logger, artifacts: ctx.artifacts, runDir: ctx.runDir, config: ctx.config, section };
}

export async function activeMegaOverlay(page, title, timeout = DEFAULT_TIMEOUT) {
  const rx = title instanceof RegExp ? title : new RegExp(escapeRegex(String(title)), 'i');
  return firstVisible([
    page.locator('.relative-popup.open [role="dialog"]').filter({ has: page.getByRole('heading', { name: rx }) }),
    page.locator('[role="dialog"]').filter({ has: page.getByRole('heading', { name: rx }) }),
    page.locator('[debug-id="mega-overlay-header-text"]').filter({ hasText: rx }).locator('xpath=ancestor::*[@role="dialog"][1]'),
  ], timeout);
}

export async function activeSidePanel(page, timeout = 0) {
  return firstVisible([
    page.locator('material-drawer.side-panel.mat-drawer-expanded side-panel'),
    page.locator('material-drawer.side-panel side-panel'),
    page.locator('side-panel').filter({ has: page.locator('[debug-id="category-dropdown"], [debug-id="app-type-dropdown"]') }),
  ], timeout);
}

export async function activeDialog(page, timeout = 0) {
  const locator = page.locator([
    '.relative-popup.open [role="dialog"]',
    '[role="dialog"]',
    '.acx-overlay-container .pane.modal.visible',
    '.acx-overlay-container [class*="modal"][class*="visible"]',
    '[container-name="default"] .pane.visible',
    'material-drawer.side-panel.mat-drawer-expanded',
    'material-drawer side-panel',
  ].join(', '));
  return firstVisible([locator], timeout);
}

export async function formFooterScope(page, scope = page) {
  const sets = scope.locator('console-button-set');
  const count = await sets.count().catch(() => 0);
  let best = null;
  let bestScore = -1;
  for (let index = 0; index < count; index += 1) {
    const set = sets.nth(index);
    if (!(await set.isVisible().catch(() => false))) continue;
    const actionCount = await set.locator(
      'button[debug-id="button-next"], button[debug-id*="save" i], button',
    ).filter({ hasText: /Next|Save|Back|Discard|Submit|Calculate/i }).count().catch(() => 0);
    if (!actionCount) continue;
    const box = await set.boundingBox().catch(() => null);
    const hasNext = await set.locator(
      'button[debug-id="button-next"], button',
    ).filter({ hasText: /^\s*Next\s*$/i }).count().catch(() => 0);
    const hasSubmit = await set.locator('button').filter({ hasText: /^\s*Submit\s*$/i }).count().catch(() => 0);
    const hasPrimaryAction = await set.locator(
      'button[debug-id="button-next"], button[debug-id*="save" i]',
    ).count().catch(() => 0);
    // Strongly prefer footers that still have Next/Submit — Save-draft alone must not win.
    const score = (hasNext * 100_000) + (hasSubmit * 80_000) + (hasPrimaryAction * 10_000)
      + (box?.y ?? 0) + (actionCount * 1_000);
    if (score > bestScore) {
      bestScore = score;
      best = set;
    }
  }
  if (best) return best;
  const footer = sets.last();
  if (await footer.count().catch(() => 0)) return footer;
  return page;
}

export async function findButton(scope, candidates, options = {}) {
  const { exact = true, timeout = DEFAULT_TIMEOUT } = options;
  const locators = [];
  for (const candidate of list(candidates)) {
    const rx = candidate instanceof RegExp ? candidate : textRx(candidate, exact);
    locators.push(scope.locator('console-button-set button, console-button-set [role="button"], overflowable-item button').filter({ hasText: rx }));
    locators.push(scope.getByRole('button', { name: rx }));
    locators.push(scope.locator('button, console-button button, [role="button"]').filter({ hasText: rx }));
    locators.push(scope.getByRole('link', { name: rx }));
  }
  return firstVisible(locators, timeout);
}

export async function clickButton(page, candidates, ctx, options = {}) {
  const baseScope = options.scope || page;
  const scope = options.scope || (options.footer ? await formFooterScope(page, baseScope) : baseScope);
  const target = list(candidates).map(String).join(' / ');
  const findTimeout = options.timeout ?? (options.footer ? 1_500 : DEFAULT_TIMEOUT);
  const button = await findButton(scope, candidates, { ...options, timeout: findTimeout });
  if (!button) {
    if (options.optional) {
      ctx.logger.info('Optional button not present', { section: ctx.section, target });
      return { found: false, clicked: false, changed: false };
    }
    throw makeError(`Button not found: ${target}`, 'BUTTON_NOT_FOUND', { section: ctx.section, target });
  }
  let isEnabled = await enabled(button);
  if (!isEnabled && options.waitForEnabled) {
    const deadline = Date.now() + Number(options.waitForEnabled);
    while (!isEnabled && Date.now() < deadline) {
      await page.waitForTimeout(120);
      isEnabled = await enabled(button);
    }
  }
  if (!isEnabled) {
    if (options.allowDisabled) {
      ctx.logger.info('Button is disabled', { section: ctx.section, target });
      return { found: true, clicked: false, disabled: true, changed: false, locator: button };
    }
    throw makeError(`Button ${target} is disabled`, 'BUTTON_DISABLED', { section: ctx.section, target });
  }
  if (options.dryRun) {
    ctx.logger.info('[DRY] would click button', { section: ctx.section, target });
    return { found: true, clicked: false, changed: false, locator: button };
  }
  ctx.logger.info('Click button', { section: ctx.section, target });
  await button.scrollIntoViewIfNeeded().catch(() => {});
  const clickTimeout = options.clickTimeout ?? 2_000;
  try {
    await button.click({ timeout: clickTimeout });
  } catch (error) {
    if (!options.force) {
      ctx.logger.warn('Retry button click with force', { section: ctx.section, target, cause: error?.message });
      await button.click({ timeout: clickTimeout, force: true });
    } else {
      throw makeError(`Could not click button ${target}: ${error?.message}`, 'BUTTON_CLICK_FAILED', { section: ctx.section, target });
    }
  }
  const afterClick = options.afterClick ?? (options.footer ? 'quick' : 'full');
  if (afterClick === 'quick') {
    await waitForUi(page, { mode: 'quick', timeout: options.waitTimeout || 2_000, settle: options.settle ?? 60 });
  } else if (afterClick === 'navigation') {
    await waitForUi(page, { mode: 'navigation', timeout: options.waitTimeout || 12_000, settle: options.settle ?? 120 });
  } else if (afterClick !== 'none') {
    await waitForUi(page, { timeout: options.waitTimeout || 8_000, settle: options.settle ?? 120 });
  }
  return { found: true, clicked: true, changed: true, locator: button };
}

async function isFillableInput(locator) {
  return locator.evaluate(element => {
    const tag = element.tagName;
    if (tag === 'TEXTAREA') return true;
    if (tag === 'INPUT') {
      const type = String(element.getAttribute('type') || 'text').toLowerCase();
      return !['file', 'radio', 'checkbox', 'button', 'submit', 'reset', 'hidden'].includes(type);
    }
    return element.getAttribute('contenteditable') === 'true';
  }).catch(() => false);
}

async function findInput(scope, labels, options = {}) {
  const locators = [];
  for (const selector of options.selectors || []) locators.push(scope.locator(selector));
  for (const label of list(labels)) {
    const rx = label instanceof RegExp ? label : new RegExp(escapeRegex(label), 'i');
    locators.push(scope.getByRole('textbox', { name: rx }));
    locators.push(scope.locator('[role="group"][aria-label], console-form-row, material-input, .form-row').filter({ hasText: rx }).locator('input:not([type="file"]):not([type="radio"]):not([type="checkbox"]), textarea, [contenteditable="true"]'));
    locators.push(scope.getByLabel(rx).locator('input:not([type="file"]):not([type="radio"]):not([type="checkbox"]), textarea, [contenteditable="true"]'));
  }

  const deadline = Date.now() + (options.timeout || DEFAULT_TIMEOUT);
  do {
    for (const locator of locators) {
      const count = await locator.count().catch(() => 0);
      for (let index = 0; index < Math.min(count, 12); index += 1) {
        const item = locator.nth(index);
        if (!(await item.isVisible().catch(() => false))) continue;
        if (await isFillableInput(item)) return item;
      }
    }
    if (Date.now() >= deadline) break;
    await new Promise(resolve => setTimeout(resolve, 120));
  } while (true);
  return null;
}

export async function fillInput(page, labels, value, ctx, options = {}) {
  const target = list(labels).map(String).join(' / ');
  const input = await findInput(options.scope || page, labels, options);
  if (!input) {
    if (options.optional) return { found: false, changed: false };
    throw makeError(`Input not found: ${target}`, 'INPUT_NOT_FOUND', { section: ctx.section, target });
  }
  const expected = String(value ?? '');
  const current = await input.inputValue().catch(async () => await input.textContent().catch(() => ''));
  if (String(current ?? '') === expected) {
    ctx.logger.info('Input already has expected value', { section: ctx.section, label: target, value: redact(expected) });
    return { found: true, changed: false, locator: input };
  }
  if (options.dryRun) {
    ctx.logger.info('[DRY] would fill input', { section: ctx.section, label: target, value: redact(expected) });
    return { found: true, changed: false, locator: input };
  }
  ctx.logger.info('Fill input', { section: ctx.section, label: target, value: redact(expected) });
  await input.scrollIntoViewIfNeeded().catch(() => {});
  try {
    if ((await input.getAttribute('contenteditable')) === 'true') {
      await input.fill(expected);
    } else {
      await input.fill(expected);
    }
  } catch (error) {
    throw makeError(`Could not fill ${target}: ${error?.message}`, 'INPUT_FILL_FAILED', { section: ctx.section, target });
  }
  await page.waitForTimeout(90);
  const actual = await input.inputValue().catch(async () => await input.textContent().catch(() => ''));
  if (String(actual ?? '') !== expected) {
    throw makeError(`Input verification failed: ${target}`, 'INPUT_VERIFY_FAILED', { section: ctx.section, target });
  }
  ctx.logger.ok('Input filled and verified', { section: ctx.section, label: target, value: redact(expected) });
  return { found: true, changed: true, locator: input };
}

async function findChoice(scope, role, candidates, options = {}) {
  const locators = [];
  for (const candidate of list(candidates)) {
    const rx = candidate instanceof RegExp ? candidate : textRx(candidate, options.exact !== false);
    locators.push(scope.getByRole(role, { name: rx }));
    locators.push(scope.getByLabel(rx));
    const selector = role === 'radio' ? 'input[type="radio"], [role="radio"], material-radio' : 'input[type="checkbox"], [role="checkbox"], material-checkbox';
    locators.push(scope.locator(selector).filter({ hasText: rx }));
    locators.push(scope.locator('label').filter({ hasText: rx }).locator(selector));
    if (role === 'radio') {
      locators.push(scope.locator('material-radio').filter({ hasText: rx }));
      locators.push(scope.locator('material-radio').filter({ has: scope.locator('label').filter({ hasText: rx }) }));
    }
  }
  return firstVisible(locators, options.timeout || DEFAULT_TIMEOUT);
}

export async function selectRadio(page, candidates, ctx, options = {}) {
  const target = list(candidates).map(String).join(' / ');
  const radio = await findChoice(options.scope || page, 'radio', candidates, options);
  if (!radio) {
    if (options.optional) return { found: false, changed: false };
    throw makeError(`Required radio option not found: ${target}`, 'RADIO_NOT_FOUND', { section: ctx.section, target });
  }
  if (await checked(radio)) {
    ctx.logger.info('Radio already selected', { section: ctx.section, target });
    return { found: true, changed: false, locator: radio };
  }
  if (options.dryRun) {
    ctx.logger.info('[DRY] would select radio', { section: ctx.section, target });
    return { found: true, changed: false, locator: radio };
  }
  ctx.logger.info('Select radio', { section: ctx.section, target });
  await radio.scrollIntoViewIfNeeded().catch(() => {});
  await radio.click({ timeout: options.timeout || DEFAULT_TIMEOUT });
  await page.waitForTimeout(50);
  if (!(await checked(radio))) {
    throw makeError(`Required radio option was not selected: ${target}`, 'RADIO_VERIFY_FAILED', { section: ctx.section, target });
  }
  ctx.logger.ok('Radio selected and verified', { section: ctx.section, target });
  return { found: true, changed: true, locator: radio };
}

export async function setCheckbox(page, candidates, desired, ctx, options = {}) {
  const target = list(candidates).map(String).join(' / ');
  const checkbox = await findChoice(options.scope || page, 'checkbox', candidates, options);
  if (!checkbox) {
    if (options.optional) return { found: false, changed: false };
    throw makeError(`Required checkbox not found: ${target}`, 'CHECKBOX_NOT_FOUND', { section: ctx.section, target });
  }
  const current = await checked(checkbox);
  if (current === Boolean(desired)) {
    ctx.logger.info('Checkbox already has expected state', { section: ctx.section, target, checked: current });
    return { found: true, changed: false, locator: checkbox };
  }
  if (options.dryRun) {
    ctx.logger.info('[DRY] would set checkbox', { section: ctx.section, target, checked: Boolean(desired) });
    return { found: true, changed: false, locator: checkbox };
  }
  ctx.logger.info('Set checkbox', { section: ctx.section, target, checked: Boolean(desired) });
  await checkbox.scrollIntoViewIfNeeded().catch(() => {});
  await checkbox.click({ timeout: options.timeout || DEFAULT_TIMEOUT });
  await page.waitForTimeout(50);
  if ((await checked(checkbox)) !== Boolean(desired)) {
    throw makeError(`Checkbox state verification failed: ${target}`, 'CHECKBOX_VERIFY_FAILED', { section: ctx.section, target });
  }
  return { found: true, changed: true, locator: checkbox };
}

export async function selectDropdownOption(page, triggerCandidates, optionName, ctx, options = {}) {
  const scope = options.scope || page;
  const optionRx = textRx(optionName, true);
  const triggerLocators = [];
  for (const selector of options.selectors || []) triggerLocators.push(scope.locator(selector));
  for (const candidate of list(triggerCandidates)) {
    const rx = candidate instanceof RegExp ? candidate : new RegExp(escapeRegex(candidate), 'i');
    triggerLocators.push(scope.getByRole('combobox', { name: rx }));
    triggerLocators.push(scope.getByRole('group', { name: rx }).locator('[role="button"], material-select, dropdown-button'));
    triggerLocators.push(scope.locator('material-dropdown-select, material-select, dropdown-button, [role="combobox"], button, [role="button"]').filter({ hasText: rx }));
    triggerLocators.push(scope.getByText(rx));
  }
  const trigger = await firstVisible(triggerLocators, options.timeout || DEFAULT_TIMEOUT);
  if (!trigger) {
    if (options.optional) {
      ctx.logger.info('Optional dropdown not present', { section: ctx.section, target: list(triggerCandidates).join(' / ') });
      return { found: false, changed: false };
    }
    throw makeError(`Dropdown not found: ${list(triggerCandidates).join(' / ')}`, 'DROPDOWN_NOT_FOUND', { section: ctx.section });
  }
  const triggerText = String(await trigger.innerText().catch(() => '')).replace(/\s*arrow_drop_down\s*/gi, ' ').trim();
  if (new RegExp(`^\\s*${escapeRegex(optionName)}\\s*$`, 'i').test(triggerText)) {
    ctx.logger.info('Dropdown already has expected option', { section: ctx.section, target: optionName });
    return { found: true, changed: false };
  }
  if (options.dryRun) {
    ctx.logger.info('[DRY] would select dropdown option', { section: ctx.section, target: optionName });
    return { found: true, changed: false };
  }
  await trigger.scrollIntoViewIfNeeded().catch(() => {});
  await trigger.click({ timeout: options.timeout || DEFAULT_TIMEOUT });
  const optionScope = options.optionScope || page;
  const option = await firstVisible([
    optionScope.getByRole('option', { name: optionRx }),
    optionScope.getByRole('menuitem', { name: optionRx }),
    optionScope.locator('material-select-dropdown-item, material-select-item, [role="option"], [role="menuitem"]').filter({ hasText: optionRx }),
    optionScope.getByText(optionRx),
  ], options.timeout || DEFAULT_TIMEOUT);
  if (!option) throw makeError(`Dropdown option not found: ${optionName}`, 'DROPDOWN_OPTION_NOT_FOUND', { section: ctx.section });
  ctx.logger.info('Select dropdown option', { section: ctx.section, target: optionName });
  await option.click({ timeout: options.timeout || DEFAULT_TIMEOUT });
  await page.waitForTimeout(160);
  return { found: true, changed: true };
}

export async function sectionByTitle(page, title, timeout = DEFAULT_TIMEOUT) {
  const rx = title instanceof RegExp ? title : new RegExp(escapeRegex(title), 'i');
  const exactSection = title instanceof RegExp
    ? page.locator('console-section[htmltitle]').filter({ has: page.getByRole('heading', { name: rx }) })
    : page.locator(`console-section[htmltitle=${JSON.stringify(String(title))} i]`);
  return firstVisible([
    exactSection,
    page.locator('console-section').filter({ has: page.getByRole('heading', { name: rx }) }),
    page.locator('section').filter({ has: page.getByRole('heading', { name: rx }) }),
  ], timeout);
}

export async function clickEditInSection(page, title, ctx, options = {}) {
  await ensureMegaOverlayClosed(page, null, ctx, { timeout: 2_000 });
  const section = await sectionByTitle(page, title, options.timeout || DEFAULT_TIMEOUT);
  if (!section) throw makeError(`Settings section not found: ${title}`, 'SETTINGS_SECTION_NOT_FOUND', { section: ctx.section, target: title });
  const result = await clickButton(page, ['Edit'], ctx, {
    ...options,
    scope: section,
    exact: true,
    afterClick: options.afterClick ?? 'quick',
    waitTimeout: options.waitTimeout ?? 2_000,
  });
  if (!options.dryRun) {
    // Require the titled mega-overlay. Falling back to any dialog caused App category
    // to be mistaken for the contact editor (modal-inside-modal hang).
    const dialog = await activeMegaOverlay(page, title, options.openTimeout || 5_000);
    if (!dialog) throw makeError(`Edit dialog did not open: ${title}`, 'DIALOG_NOT_OPENED', { section: ctx.section, target: title });
  }
  return result;
}

export async function closeDialog(page, ctx, options = {}) {
  const dialog = await activeDialog(page, options.timeout || 1_000);
  if (!dialog) return false;
  const button = await firstVisible([
    dialog.getByRole('button', { name: /^Close$/i }),
    dialog.locator('button[aria-label="Close"], button.close-icon-button'),
    dialog.getByRole('button', { name: /^(Cancel|Done)$/i }),
  ], 800);
  if (button && await enabled(button)) {
    ctx.logger.info('Close dialog', { section: ctx.section });
    await button.click({ timeout: 1_500 }).catch(() => {});
  } else {
    await page.keyboard.press('Escape').catch(() => {});
  }
  await dialog.waitFor({ state: 'hidden', timeout: options.hideTimeout || 2_500 }).catch(() => {});
  return true;
}

/**
 * Close an open mega-overlay (optionally matching title) instead of waiting forever.
 * Play Console often leaves "App category" open after Save with the Save button disabled.
 */
export async function ensureMegaOverlayClosed(page, title, ctx, options = {}) {
  const timeout = options.timeout ?? 3_500;
  const deadline = Date.now() + timeout;
  let closedOnce = false;
  while (Date.now() < deadline) {
    const overlay = title
      ? await activeMegaOverlay(page, title, 250)
      : await activeDialog(page, 250);
    if (!overlay) return true;
    const closeBtn = await firstVisible([
      overlay.getByRole('button', { name: /^Close$/i }),
      overlay.locator('button[aria-label="Close"], button.close-icon-button'),
    ], 400);
    if (closeBtn) {
      ctx.logger.info('Close mega overlay', { section: ctx.section, title: title || 'active' });
      await closeBtn.click({ timeout: 1_500 }).catch(() => {});
      closedOnce = true;
    } else {
      await page.keyboard.press('Escape').catch(() => {});
      closedOnce = true;
    }
    await waitForUi(page, { mode: 'quick', timeout: 700, settle: 30 });
  }
  const stillOpen = title
    ? await activeMegaOverlay(page, title, 200)
    : await activeDialog(page, 200);
  if (stillOpen) {
    if (options.throwIfOpen) {
      throw makeError(
        `Could not close overlay${title ? `: ${title}` : ''}`,
        'OVERLAY_STILL_OPEN',
        { section: ctx.section, target: title || undefined },
      );
    }
    return false;
  }
  return closedOnce || true;
}

export async function saveChanges(page, changed, ctx, options = {}) {
  const baseScope = options.scope || page;
  const scope = options.scope || (options.footer ? await formFooterScope(page, baseScope) : baseScope);
  const saveNames = options.names || ['Save', 'Save as draft', 'Save draft'];
  if (options.dryRun) {
    let button = await findButton(scope, saveNames, { exact: true, timeout: 2_500 });
    if (!button) {
      button = await findButton(scope, ['Next', 'Discard', 'Back'], { exact: true, timeout: 1_500 });
    }
    if (!button) throw makeError(`Button not found: ${saveNames.join(' / ')}`, 'BUTTON_NOT_FOUND', { section: ctx.section });
    ctx.logger.info('[DRY] Save control verified; page was not modified', { section: ctx.section });
    return { changed: false, dryRun: true };
  }
  if (!changed && !options.forceSave) {
    ctx.logger.info('Section already has expected values; save is not required', { section: ctx.section });
    if (options.closeIfUnchanged) {
      if (options.overlayTitle) await ensureMegaOverlayClosed(page, options.overlayTitle, ctx, { timeout: 3_000, throwIfOpen: options.throwIfOverlayOpen });
      else await closeDialog(page, ctx, { timeout: 800, hideTimeout: 2_000 });
    }
    return { changed: false };
  }
  if (!changed && options.forceSave) {
    let button = await findButton(scope, saveNames, { exact: true, timeout: 2_500 });
    if (button && !(await enabled(button)) && options.waitForEnabled) {
      const deadline = Date.now() + Number(options.waitForEnabled);
      while (button && !(await enabled(button)) && Date.now() < deadline) {
        await page.waitForTimeout(120);
        button = await findButton(scope, saveNames, { exact: true, timeout: 400 });
      }
    }
    if (!button || !(await enabled(button))) {
      ctx.logger.info('Save skipped; control not available or disabled', { section: ctx.section });
      if (options.closeIfUnchanged) {
        if (options.overlayTitle) await ensureMegaOverlayClosed(page, options.overlayTitle, ctx, { timeout: 3_000, throwIfOpen: options.throwIfOverlayOpen });
        else await closeDialog(page, ctx, { timeout: 800, hideTimeout: 2_000 });
      }
      return { changed: false };
    }
  }
  const result = await clickButton(page, saveNames, ctx, {
    scope,
    exact: true,
    timeout: options.timeout || DEFAULT_TIMEOUT,
    footer: false,
    waitForEnabled: options.waitForEnabled,
    afterClick: options.afterClick ?? (options.footer ? 'navigation' : 'full'),
    clickTimeout: 2_000,
  });
  if (options.waitForDialogClose) {
    if (options.overlayTitle) {
      await ensureMegaOverlayClosed(page, options.overlayTitle, ctx, {
        timeout: options.dialogCloseTimeout || 4_000,
        throwIfOpen: options.throwIfOverlayOpen ?? true,
      });
    } else {
      const dialog = await activeDialog(page, 400);
      if (dialog) {
        await ensureMegaOverlayClosed(page, null, ctx, { timeout: options.dialogCloseTimeout || 3_500 });
      }
    }
  }
  return result;
}

export async function completeFormWizard(page, ctx, options = {}) {
  const saveNames = options.saveNames || ['Save', 'Save as draft', 'Submit'];
  const maxSteps = Number(options.maxSteps || 15);
  let changed = false;
  let groups = 0;
  let saved = false;

  const readState = async () => page.locator(
    '[aria-current="step"], [aria-selected="true"], [debug-id*="step" i], [debug-id="button-next"]',
  ).evaluateAll(items => items
    .filter(item => {
      const style = getComputedStyle(item);
      const rect = item.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
    })
    .map(item => `${item.getAttribute('debug-id') || item.getAttribute('aria-current') || item.getAttribute('aria-selected')}:${item.textContent?.replace(/\s+/g, ' ').trim()}:${item.getAttribute('aria-disabled') || item.disabled}`)
    .join('|'),
  ).catch(() => '');

  const findWizardNext = async (footer) => (
    await findButton(footer, ['Next'], { exact: true, timeout: 800 })
    || await findButton(page, ['Next'], { exact: true, timeout: 1_000 })
  );

  const findWizardSave = async (footer) => {
    // Prefer real completion controls over draft Save when both exist.
    const preferred = list(saveNames).filter(name => /submit|calculate/i.test(String(name)));
    const fallback = list(saveNames).filter(name => !/submit|calculate/i.test(String(name)));
    for (const group of [preferred, fallback]) {
      if (!group.length) continue;
      const button = await findButton(footer, group, { exact: true, timeout: 600 })
        || await findButton(page, group, { exact: true, timeout: 800 });
      if (button) return button;
    }
    return null;
  };

  const nextStillAvailable = async () => {
    const next = await findButton(page, ['Next'], { exact: true, timeout: 400 });
    return Boolean(next && await enabled(next));
  };

  for (let step = 0; step < maxSteps; step += 1) {
    await waitForUi(page, { mode: 'quick', timeout: 2_000, settle: 40 });

    if (options.onStep) {
      const result = await options.onStep();
      changed = changed || Boolean(result?.changed);
      groups += Number(result?.groups || 0);
    }

    const footer = await formFooterScope(page);
    const nextButton = await findWizardNext(footer);
    let nextEnabled = nextButton ? await enabled(nextButton) : false;
    if (nextButton && !nextEnabled && (options.waitForEnabled ?? 3_000) > 0) {
      const enabledDeadline = Date.now() + (options.waitForEnabled ?? 3_000);
      while (!nextEnabled && Date.now() < enabledDeadline) {
        await page.waitForTimeout(100);
        nextEnabled = await enabled(nextButton);
      }
    }
    if (nextButton && nextEnabled) {
      if (options.dryRun) {
        ctx.logger.info('[DRY] Wizard reached Next control; navigation was not performed', { section: ctx.section, step });
        return { changed: false, groups, saved: false, dryRun: true };
      }
      const beforeStep = await readState();
      ctx.logger.info('Click button', { section: ctx.section, target: 'Next' });
      await nextButton.scrollIntoViewIfNeeded().catch(() => {});
      try {
        await nextButton.click({ timeout: 2_000 });
      } catch {
        await nextButton.click({ timeout: 2_000, force: true });
      }
      const deadline = Date.now() + (options.stepTimeout || 12_000);
      do {
        await waitForUi(page, { mode: 'quick', timeout: 1_000, settle: 50 });
        if (await readState() !== beforeStep) break;
        await page.waitForTimeout(100);
      } while (Date.now() < deadline);
      continue;
    }

    // Next is present but disabled — one more answer pass can unlock it when
    // a prior Yes exposed follow-up radios, or the first pass missed unique-name groups.
    if (nextButton && !nextEnabled && options.onStep && step < maxSteps - 1) {
      const retry = await options.onStep();
      changed = changed || Boolean(retry?.changed);
      groups += Number(retry?.groups || 0);
      const retryDeadline = Date.now() + Math.min(options.waitForEnabled ?? 3_000, 2_500);
      while (!(await enabled(nextButton)) && Date.now() < retryDeadline) {
        await page.waitForTimeout(100);
      }
      if (await enabled(nextButton)) {
        continue;
      }
    }

    const saveButton = await findWizardSave(footer);
    const blockDraftSave = options.blockSaveWhileNext !== false && await nextStillAvailable();
    if (blockDraftSave) {
      ctx.logger.warn('Skip Save while Next is still available on the page', { section: ctx.section, step });
      // Force another lap so Next is clicked instead of saving a mid-wizard draft.
      if (options.onStep && step < maxSteps - 1) continue;
    }
    const canSave = !blockDraftSave && (!options.canSave || await options.canSave({ page, step, groups, changed, saveButton }));
    if (saveButton && await enabled(saveButton) && canSave) {
      if (options.dryRun) {
        ctx.logger.info('[DRY] Wizard reached Save control', { section: ctx.section, step });
        return { changed: false, groups, saved: false, dryRun: true };
      }
      const saveLabel = (await saveButton.innerText().catch(() => '') || 'Save').replace(/\s+/g, ' ').trim();
      ctx.logger.info('Click button', { section: ctx.section, target: saveLabel });
      await saveButton.scrollIntoViewIfNeeded().catch(() => {});
      try {
        await saveButton.click({ timeout: 2_000 });
      } catch {
        await saveButton.click({ timeout: 2_000, force: true });
      }
      await waitForUi(page, { mode: 'navigation', timeout: 10_000, settle: 120 });
      saved = true;
      changed = true;
      // Mid-questionnaire "Save" only creates a draft. Keep going if Next is still there.
      if (await nextStillAvailable()) {
        ctx.logger.warn('Save did not finish the wizard; Next is still available', { section: ctx.section, step });
        saved = false;
        continue;
      }
      return { changed, groups, saved };
    }

    if (!nextButton) {
      if (saveButton && !changed) {
        ctx.logger.info('Wizard is already saved; final Save control is disabled', {
          section: ctx.section,
          step,
        });
        return { changed: false, groups, saved: false, alreadySaved: true };
      }
      throw makeError(
        saveButton
          ? `Wizard changes could not be saved at step ${step + 1}`
          : `Wizard actions were not found at step ${step + 1}`,
        saveButton ? 'WIZARD_SAVE_DISABLED' : 'WIZARD_ACTIONS_NOT_FOUND',
        { section: ctx.section, step },
      );
    }
    ctx.logger.warn('Wizard Next button is still disabled after answering the visible step', {
      section: ctx.section,
      step,
    });
    throw makeError(
      `Wizard step ${step + 1} is incomplete; Next is still disabled`,
      'WIZARD_STEP_INCOMPLETE',
      { section: ctx.section, step },
    );
  }

  if (!options.dryRun) {
    if (await nextStillAvailable()) {
      throw makeError(
        `Wizard still has an enabled Next after ${maxSteps} steps; Content Rating was not finished`,
        'WIZARD_MAX_STEPS',
        { section: ctx.section, maxSteps },
      );
    }
    const footer = await formFooterScope(page);
    const fallback = await clickButton(page, saveNames.filter(name => /submit|calculate/i.test(String(name))).concat(saveNames), ctx, {
      scope: footer,
      optional: true,
      exact: true,
      allowDisabled: true,
      clickTimeout: 2_000,
      afterClick: 'navigation',
      waitTimeout: 10_000,
    });
    if (fallback.clicked) {
      saved = true;
      changed = true;
      return { changed, groups, saved };
    }
    throw makeError(
      `Wizard exceeded the maximum of ${maxSteps} steps without reaching a final Save control`,
      'WIZARD_MAX_STEPS',
      { section: ctx.section, maxSteps },
    );
  }

  return { changed, groups, saved };
}

export async function answerVisibleRadioGroups(page, ratingConfig, ctx, options = {}) {
  const answers = ratingConfig.answers || {};
  let selected = 0;
  const seen = new Set();

  for (let pass = 0; pass < 8; pass += 1) {
    const groups = await page.locator('input[type="radio"]:visible').evaluateAll(inputs => {
      const map = new Map();
      const rawNameCounts = new Map();
      for (const input of inputs) {
        const rawName = input.name || input.getAttribute('name') || '';
        if (rawName) rawNameCounts.set(rawName, (rawNameCounts.get(rawName) || 0) + 1);
      }
      for (const input of inputs) {
        const rawName = input.name || input.getAttribute('name') || '';
        if (!rawName) continue;
        // Content Rating shares one raw name per Yes/No group. Data Safety can
        // assign a unique --N name to every option, so only normalize suffixes
        // when a raw name does not already identify a multi-option group.
        const name = (rawNameCounts.get(rawName) || 0) > 1
          ? rawName
          : rawName.replace(/--\d+$/, '');
        const label = input.labels?.[0]?.innerText?.trim() || input.getAttribute('aria-label') || '';
        const isChecked = Boolean(input.checked || input.getAttribute('aria-checked') === 'true');
        if (!map.has(name)) {
          let container = input.closest(
            'material-radio-group, [role="radiogroup"], console-form-row, fieldset, question-card, console-block-1-column, step-data-collection',
          );
          if (!container) container = input.parentElement?.parentElement?.parentElement;
          const question = String(container?.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 1_500);
          map.set(name, { name, question, options: [] });
        }
        const group = map.get(name);
        group.options.push({
          label,
          rawName,
          id: input.id || '',
          checked: isChecked,
        });
      }
      return [...map.values()];
    });

    let changedThisPass = false;
    for (const group of groups) {
      if (seen.has(group.name)) continue;
      const labels = group.options.map(option => option.label);
      const yesNo = labels.some(value => /^yes$/i.test(value)) && labels.some(value => /^no$/i.test(value));
      if (!yesNo) continue;

      let desired = '';
      for (const [question, value] of Object.entries(answers)) {
        if (group.question.toLowerCase().includes(question.toLowerCase())) {
          desired = String(value);
          break;
        }
      }
      if (!desired && ratingConfig.allAnswersNo) desired = 'No';
      if (!desired) {
        throw makeError(`No configured Content Rating answer for: ${group.question.slice(0, 180)}`, 'CONTENT_RATING_ANSWER_MISSING');
      }

      const desiredRx = textRx(desired, true);
      // Prefer exact "No" over longer labels like "No, but user data is automatically deleted..."
      const pickOption = () => {
        if (/^no$/i.test(desired)) {
          return group.options.find(option => /^no$/i.test(option.label))
            || group.options.find(option => desiredRx.test(option.label));
        }
        return group.options.find(option => desiredRx.test(option.label));
      };

      const already = group.options.find(option => option.checked && (
        /^no$/i.test(desired) ? /^no$/i.test(option.label) : desiredRx.test(option.label)
      ));
      if (already) {
        seen.add(group.name);
        ctx.logger.info('Radio group already has expected answer', {
          section: ctx.section,
          answer: desired,
          question: group.question.slice(0, 120),
        });
        continue;
      }

      const option = pickOption();
      if (!option) throw makeError(`Content Rating option not found: ${desired}`, 'CONTENT_RATING_OPTION_NOT_FOUND');

      let chosen = null;
      if (option.id) {
        const byId = page.locator(`input[type="radio"][id=${JSON.stringify(option.id)}]`);
        if (await byId.count().catch(() => 0)) chosen = byId.first();
      }
      if (!chosen) {
        // Classic questionnaires share one name for Yes/No; Data Safety uses unique --N names.
        const byName = page.locator(`input[type="radio"][name=${JSON.stringify(option.rawName)}]`);
        const count = await byName.count();
        for (let index = 0; index < count; index += 1) {
          const item = byName.nth(index);
          if (!(await item.isVisible().catch(() => false))) continue;
          const label = await item.evaluate(
            input => input.labels?.[0]?.innerText?.trim() || input.getAttribute('aria-label') || '',
          );
          const matches = /^no$/i.test(desired)
            ? /^no$/i.test(label)
            : desiredRx.test(label);
          if (matches) {
            chosen = item;
            break;
          }
        }
      }
      if (!chosen) throw makeError(`Content Rating option not found: ${desired}`, 'CONTENT_RATING_OPTION_NOT_FOUND');

      if (options.dryRun) {
        ctx.logger.info('[DRY] would answer Content Rating group', { section: ctx.section, answer: desired, question: group.question.slice(0, 150) });
      } else {
        await chosen.click({ timeout: DEFAULT_TIMEOUT });
        if (!(await checked(chosen))) throw makeError('Content Rating answer verification failed', 'CONTENT_RATING_VERIFY_FAILED');
        selected += 1;
        changedThisPass = true;
      }
      seen.add(group.name);
    }
    if (options.dryRun || !changedThisPass) break;
    await page.waitForTimeout(60);
  }
  ctx.logger.info('Content Rating group pass complete', { section: ctx.section, selected, verifiedGroups: seen.size });
  return { changed: selected > 0, groups: seen.size };
}

async function findAttachedFileInput(scope, timeout = DEFAULT_TIMEOUT) {
  const locator = scope.locator('input[type="file"]');
  const deadline = Date.now() + timeout;
  do {
    const count = await locator.count().catch(() => 0);
    if (count) return locator.first();
    if (Date.now() >= deadline) break;
    await new Promise(resolve => setTimeout(resolve, 120));
  } while (true);
  return null;
}
async function findMediaSection(page, labels, timeout = DEFAULT_TIMEOUT) {
  const rx = new RegExp(list(labels).map(value => escapeRegex(value)).join('|'), 'i');
  return firstVisible([
    page.locator('console-form-row[is-gallery="true"], console-form-row, console-section, store-listing-image-field').filter({ hasText: rx }),
    page.getByText(rx).locator('xpath=ancestor::*[self::console-form-row or self::console-section or @is-gallery="true"][1]'),
  ], timeout);
}

async function selectUploadedAsset(dialog, filename, page, ctx) {
  const rx = new RegExp(escapeRegex(path.basename(filename)), 'i');
  const alreadySelected = await firstVisible([
    dialog.getByRole('group', { name: new RegExp(`^Selected asset.*${escapeRegex(path.basename(filename))}`, 'i') }),
  ], 500);
  if (alreadySelected) return false;
  const text = await firstVisible([dialog.getByText(rx)], 8_000);
  if (!text) return false;
  const tile = text.locator('xpath=ancestor::*[.//*[@aria-label="Select button"] or .//input[@type="checkbox"] or .//input[@type="radio"]][1]');
  const select = await firstVisible([
    tile.getByRole('button', { name: /select button/i }),
    tile.locator('[aria-label="Select button"], input[type="checkbox"], input[type="radio"]'),
    dialog.getByRole('group', { name: new RegExp(`^Deselected asset.*${escapeRegex(path.basename(filename))}`, 'i') }),
  ], 2_000);
  if (select) {
    ctx.logger.info('Select uploaded asset in media picker', { section: ctx.section, file: path.basename(filename) });
    await select.click({ timeout: DEFAULT_TIMEOUT });
    await page.waitForTimeout(150);
    return true;
  }
  return false;
}

export async function uploadMediaAsset(page, labels, files, ctx, options = {}) {
  const paths = list(files).map(value => path.resolve(String(value)));
  if (!paths.length) return { changed: false };
  for (const file of paths) {
    if (!fs.existsSync(file)) throw makeError(`Upload file does not exist: ${file}`, 'UPLOAD_FILE_MISSING', { section: ctx.section });
  }
  const section = await findMediaSection(page, labels, options.timeout || DEFAULT_TIMEOUT);
  if (!section) throw makeError(`Media section not found: ${list(labels).join(' / ')}`, 'MEDIA_SECTION_NOT_FOUND', { section: ctx.section });
  ctx.logger.info(options.dryRun ? '[DRY] upload target verified' : 'Upload media', {
    section: ctx.section,
    labels: list(labels),
    files: paths.map(file => path.basename(file)),
  });
  if (options.dryRun) return { changed: false };

  let input = await findAttachedFileInput(section, 500);
  let dialog = await activeSidePanel(page, 200) || await activeDialog(page, 200);
  if (!input) {
    const opener = await findButton(section, ['Add assets', 'Add', 'Upload', 'Change', 'Replace', 'Browse files'], { exact: false, timeout: 2_500 });
    if (opener && await enabled(opener)) await opener.click({ timeout: DEFAULT_TIMEOUT });
    else {
      const area = await firstVisible([section.locator('[role="button"], .drop-zone, material-button')], 1_500);
      if (area) await area.click({ timeout: DEFAULT_TIMEOUT });
    }
    dialog = await activeSidePanel(page, 6_000) || await activeDialog(page, 6_000);
    const scope = dialog || page;
    input = await findAttachedFileInput(scope, 6_000) || await findAttachedFileInput(page, 2_000);
  }
  if (!input) throw makeError(`File input not found: ${list(labels).join(' / ')}`, 'UPLOAD_INPUT_NOT_FOUND', { section: ctx.section });

  await input.setInputFiles(paths);
  dialog = dialog || await activeSidePanel(page, 2_000) || await activeDialog(page, 8_000);
  if (!dialog) {
    await page.waitForTimeout(500);
    return { changed: true };
  }

  await dialog.locator('material-spinner:visible, [role="progressbar"]:visible').first().waitFor({ state: 'hidden', timeout: 60_000 }).catch(() => {});
  for (const file of paths) await selectUploadedAsset(dialog, file, page, ctx);

  const confirm = await findButton(dialog, ['Add', 'Select', 'Done'], { exact: true, timeout: 1_000 });
  if (confirm && await enabled(confirm)) {
    ctx.logger.info('Confirm media picker', { section: ctx.section, files: paths.map(file => path.basename(file)) });
    try {
      await confirm.click({ timeout: options.timeout || DEFAULT_TIMEOUT });
    } catch (error) {
      ctx.logger.warn('Confirm media picker click failed; closing picker instead', { section: ctx.section, cause: error?.message });
      await page.keyboard.press('Escape').catch(() => {});
    }
  } else {
    // Current Play Console applies a clicked/uploaded asset immediately and keeps the side panel open.
    const close = await findButton(dialog, [/Close side panel/i, 'Close'], { exact: false, timeout: 1_000 })
      || await firstVisible([page.locator('button[aria-label*="Close side panel" i]')], 1_000);
    if (close && await enabled(close)) {
      ctx.logger.info('Close media picker after asset selection', { section: ctx.section });
      await close.click({ timeout: DEFAULT_TIMEOUT });
    } else {
      await page.keyboard.press('Escape').catch(() => {});
    }
  }
  await dialog.waitFor({ state: 'hidden', timeout: 15_000 }).catch(() => {});
  await page.waitForTimeout(250);
  return { changed: true };
}

export async function uploadAab(page, file, ctx, options = {}) {
  const absolute = path.resolve(String(file || ''));
  if (!fs.existsSync(absolute)) throw makeError(`AAB does not exist: ${absolute}`, 'UPLOAD_FILE_MISSING', { section: ctx.section });
  let input = await firstVisible([page.locator('input[type="file"]')], 1_000);
  if (!input) {
    await clickButton(page, ['Upload'], ctx, { ...options, exact: true });
    input = await firstVisible([page.locator('input[type="file"]')], 5_000);
  }
  if (!input) throw makeError('AAB file input not found', 'UPLOAD_INPUT_NOT_FOUND', { section: ctx.section });
  if (options.dryRun) {
    ctx.logger.info('[DRY] AAB upload target verified', { section: ctx.section, file: path.basename(absolute) });
    return { changed: false };
  }
  ctx.logger.info('Upload AAB', { section: ctx.section, file: path.basename(absolute) });
  await input.setInputFiles(absolute);
  await page.locator('material-spinner:visible, [role="progressbar"]:visible').first().waitFor({ state: 'hidden', timeout: 180_000 }).catch(() => {});
  await page.waitForTimeout(300);
  return { changed: true };
}

export function scopedContext(ctx, section) {
  return actionContext(ctx, section);
}
