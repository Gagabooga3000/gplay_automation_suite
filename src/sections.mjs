import fs from 'node:fs';
import path from 'node:path';

import {
  finishSection,
  makeError,
  openSection,
  textRx,
  waitForUi,
} from './common.mjs';
import {
  activeDialog,
  activeMegaOverlay,
  answerVisibleRadioGroups,
  clickButton,
  clickEditInSection,
  completeFormWizard,
  findButton,
  closeDialog,
  ensureMegaOverlayClosed,
  fillInput,
  saveChanges,
  scopedContext,
  selectDropdownOption,
  selectRadio,
  setCheckbox,
  uploadAab,
  uploadMediaAsset,
} from './actions.mjs';

function opts(ctx, extra = {}) {
  return { dryRun: ctx.config.dryRun, ...extra };
}

function addChanged(state, result) {
  return state || Boolean(result?.changed);
}

async function readTargetAudiencePrerequisites(page) {
  const surface = page.locator('[debug-id="no-prerequisites-message-surface"]');
  if (await surface.count().catch(() => 0)) {
    const visible = await surface.first().isVisible().catch(() => false);
    if (visible) {
      const text = await surface.innerText().catch(() => '');
      const items = [...new Set(
        (text.match(/complete\s+[^\n]+/gi) || [])
          .map(item => item.replace(/\s+/g, ' ').trim())
          .filter(Boolean),
      )];
      if (items.length) return items;
      return ['prerequisite sections'];
    }
  }

  const body = await page.locator('body').innerText().catch(() => '');
  if (/complete\s+.+\s+section/i.test(body)) {
    return [...new Set(
      (body.match(/complete\s+[^\n]+section/gi) || [])
        .map(item => item.replace(/\s+/g, ' ').trim())
        .filter(Boolean),
    )];
  }
  if (/complete.*first|locked|нужно сначала/i.test(body)) {
    return ['prerequisite sections'];
  }
  return null;
}

async function isContentRatingQuestionnaireReady(page) {
  // URL is the authoritative signal — overview chrome can contain unrelated email fields.
  if (/content-rating-iarc-questionnaire/i.test(page.url())) return true;
  if (/content-rating-overview/i.test(page.url())) return false;
  const email = page.locator(
    'input[type="email"], [role="group"][aria-label*="Email" i] input, input[aria-label*="Email" i], input[placeholder*="Email" i]',
  ).first();
  return await email.isVisible().catch(() => false);
}

async function isContentRatingOverviewCompleted(page) {
  const url = page.url();
  if (/applied=true/i.test(url)) return true;
  const body = await page.locator('body').innerText({ timeout: 5_000 }).catch(() => '');
  return /IARC status[\s\S]{0,120}Completed/i.test(body)
    || /Your current ratings[\s\S]{0,200}Completed/i.test(body)
    || /Ratings applied/i.test(body)
    || (/Current rating/i.test(body) && /Edit questionnaire|Start questionnaire/i.test(body) && /PEGI|ESRB|IARC|Completed/i.test(body));
}

async function verifyContentRatingCompleted(page, ctx) {
  await openSection(
    page,
    ctx.config,
    'app-content/content-rating-overview?source=dashboard',
    'content_rating_verification',
    ctx,
  );
  if (!(await isContentRatingOverviewCompleted(page))) {
    throw makeError(
      'Content Rating questionnaire was saved but Play Console still reports it as incomplete',
      'CONTENT_RATING_NOT_COMPLETED',
    );
  }
  ctx.logger.ok('Content Rating completion verified on overview', { section: 'content_rating' });
}

async function ensureContentRatingQuestionnaire(page, ctx, action) {
  if (await isContentRatingQuestionnaireReady(page)) return;

  await openSection(page, ctx.config, 'app-content/content-rating-iarc-questionnaire?source=dashboard', 'content_rating_questionnaire', ctx);
  if (await isContentRatingQuestionnaireReady(page)) return;

  const resumed = await clickButton(
    page,
    [
      'Edit questionnaire',
      'Continue questionnaire',
      'Resume questionnaire',
      'Start questionnaire',
      'Take questionnaire',
      'Apply for a rating',
      'Apply rating',
      'Edit',
      /^Start$/i,
    ],
    action,
    { optional: true, exact: false, timeout: 3_500 },
  );
  if (resumed.clicked) {
    await waitForUi(page);
    if (await isContentRatingQuestionnaireReady(page)) return;
  }

  if (!ctx.config.dryRun) {
    const started = await clickButton(
      page,
      [/^Start questionnaire$/i, /^Take questionnaire$/i, /^Apply for a rating$/i, /^Start$/i],
      action,
      { optional: true, exact: false, timeout: 2_500 },
    );
    if (started.clicked) {
      await waitForUi(page);
      if (await isContentRatingQuestionnaireReady(page)) return;
    }
  }

  await openSection(page, ctx.config, 'app-content/content-rating-iarc-questionnaire?source=dashboard', 'content_rating_questionnaire', ctx);
  if (!(await isContentRatingQuestionnaireReady(page))) {
    throw makeError(
      'Content Rating questionnaire is not open. Use the enabled Edit button on the overview page or complete prerequisite sections first.',
      'CONTENT_RATING_QUESTIONNAIRE_NOT_OPEN',
    );
  }
}

async function answerContentRatingTabs(page, rating, action, ctx) {
  const tabs = page.locator('material-tab:visible, [role="tab"]:visible');
  const count = await tabs.count().catch(() => 0);
  let changed = false;
  let groups = 0;

  for (let index = 0; index < count; index += 1) {
    const tab = tabs.nth(index);
    const selected = (await tab.getAttribute('aria-selected').catch(() => '')) === 'true';
    if (!selected && !ctx.config.dryRun) {
      await tab.click({ timeout: 2_000 }).catch(() => {});
      await waitForUi(page, { mode: 'quick', timeout: 2_000, settle: 80 });
    }
    const result = await answerVisibleRadioGroups(page, rating, action, opts(ctx));
    changed = addChanged(changed, result);
    groups += Number(result.groups || 0);
  }

  if (!count) {
    const result = await answerVisibleRadioGroups(page, rating, action, opts(ctx));
    changed = addChanged(changed, result);
    groups += Number(result.groups || 0);
  }
  return { changed, groups };
}

async function simpleRadioSection(page, ctx, definition) {
  const action = scopedContext(ctx, definition.section);
  await openSection(page, ctx.config, definition.route, definition.section, ctx);
  const answer = definition.answer(ctx.config);
  const selected = await selectRadio(page, answer, action, opts(ctx, { exact: definition.exact !== false }));
  await saveChanges(page, selected.changed, action, opts(ctx, { footer: true }));
  await finishSection(page, ctx.config, definition.section, ctx);
}

export async function privacyPolicy(page, ctx) {
  const section = 'privacy_policy';
  const action = scopedContext(ctx, section);
  await openSection(page, ctx.config, 'app-content/privacy-policy?source=dashboard', section, ctx);
  const result = await fillInput(page, ['Privacy policy URL', 'Privacy policy'], ctx.config.privacyPolicy.url, action, opts(ctx, {
    selectors: ['input[aria-label*="Privacy policy" i]', 'input[type="url"]'],
  }));
  await saveChanges(page, result.changed, action, opts(ctx, { footer: true }));
  await finishSection(page, ctx.config, section, ctx);
}

async function isAppAccessFormReady(page) {
  return page.locator('input[type="radio"]:visible, material-radio:visible, [role="radio"]:visible').first().isVisible().catch(() => false);
}

async function ensureAppAccessForm(page, ctx, action) {
  await waitForUi(page, { mode: 'navigation', timeout: 12_000, settle: 80 });
  if (await isAppAccessFormReady(page)) return;

  const opened = await clickButton(
    page,
    ['Start', 'Manage', 'Edit answers', 'Edit', 'Sign-in details', 'App access'],
    action,
    { optional: true, exact: false, timeout: 2_000, footer: true, afterClick: 'quick' },
  );
  if (opened.clicked) {
    await waitForUi(page, { mode: 'navigation', timeout: 12_000, settle: 80 });
    if (await isAppAccessFormReady(page)) return;
  }

  const card = page.locator('simple-card, policy-status-card, console-section-card, [role="button"]').filter({
    hasText: /sign-in details|app access|testing credentials|restricted functionality/i,
  }).first();
  if (await card.isVisible().catch(() => false)) {
    await card.click({ timeout: 2_000 }).catch(() => {});
    await waitForUi(page, { mode: 'navigation', timeout: 12_000, settle: 80 });
  }
}

export async function appAccess(page, ctx) {
  const section = 'app_access';
  const action = scopedContext(ctx, section);
  const config = ctx.config.appAccess;
  await openSection(page, ctx.config, 'app-content/testing-credentials?source=dashboard', section, ctx);
  await ensureAppAccessForm(page, ctx, action);
  const noLabels = [
    'No, all functionality is available without special access',
    'No, all or some functionality is available without special access',
    'No, all or some functionality in my app is not restricted',
    'No',
  ];
  const yesLabels = [
    'Yes, all or some functionality is restricted',
    'Yes, some functionality is restricted',
    'Yes',
  ];
  let changed = false;
  changed = addChanged(changed, await selectRadio(page, config.requiresLogin ? yesLabels : noLabels, action, opts(ctx, {
    exact: false,
    timeout: 15_000,
  })));

  if (config.requiresLogin && !ctx.config.dryRun) {
    await clickButton(page, ['Add instructions', 'Add new instructions'], action, { optional: true, exact: false });
    const dialog = await activeDialog(page, 2_500);
    const scope = dialog || page;
    changed = addChanged(changed, await fillInput(page, ['Name', 'Instruction name'], 'App review access', action, { scope, optional: true }));
    changed = addChanged(changed, await fillInput(page, ['Username', 'Email address', 'User name'], config.username, action, { scope, optional: true }));
    changed = addChanged(changed, await fillInput(page, ['Password'], config.password, action, { scope, optional: true }));
    changed = addChanged(changed, await fillInput(
      page,
      ['Any other instructions', 'Additional instructions', 'Instructions'],
      config.instructions,
      action,
      { scope, optional: true, selectors: ['textarea'] },
    ));
    if (dialog) await saveChanges(page, true, action, { scope: dialog, waitForDialogClose: true });
  }
  await saveChanges(page, changed, action, opts(ctx, { footer: true }));
  await finishSection(page, ctx.config, section, ctx);
}

export async function ads(page, ctx) {
  return simpleRadioSection(page, ctx, {
    section: 'ads',
    route: 'app-content/ads-declaration?source=dashboard',
    answer: config => config.ads.containsAds ? ['Yes, my app contains ads'] : ['No, my app does not contain ads'],
  });
}

export async function contentRating(page, ctx) {
  const section = 'content_rating';
  const action = scopedContext(ctx, section);
  const rating = ctx.config.contentRating;
  await openSection(page, ctx.config, 'app-content/content-rating-overview?source=dashboard', section, ctx);
  if (await isContentRatingOverviewCompleted(page)) {
    ctx.logger.info('Content Rating is already completed; no new questionnaire is needed', { section });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }
  await ensureContentRatingQuestionnaire(page, ctx, action);
  if (!/content-rating-iarc-questionnaire/i.test(page.url()) && !(await isContentRatingQuestionnaireReady(page))) {
    throw makeError(
      'Content Rating questionnaire is not open. Open the IARC questionnaire before filling email.',
      'CONTENT_RATING_QUESTIONNAIRE_NOT_OPEN',
      { section },
    );
  }

  let changed = false;
  const email = rating.email || ctx.config.storeSettings.contactEmail;
  const emailResult = await fillInput(page, [
    'Email address',
    'Email',
    'Email Address',
    'Электронная почта',
    'Адрес электронной почты',
  ], email, action, opts(ctx, {
    optional: ctx.config.dryRun,
    timeout: 8_000,
    selectors: [
      'input[type="email"]',
      'input[autocomplete="email"]',
      '[role="group"][aria-label*="Email" i] input',
      'input[aria-label*="Email" i]',
      'input[placeholder*="Email" i]',
      'console-form-row input[type="email"]',
      'material-input input[type="email"]',
      'material-input input[type="text"]',
    ],
  }));
  if (!ctx.config.dryRun && !emailResult.found) {
    throw makeError('Content Rating email is required', 'INPUT_NOT_FOUND', { section });
  }
  changed = addChanged(changed, emailResult);
  changed = addChanged(changed, await selectRadio(page, [rating.category, 'All other app types'], action, opts(ctx, { optional: ctx.config.dryRun, exact: false })));
  changed = addChanged(changed, await setCheckbox(
    page,
    [/I agree to the Terms of Use/i],
    true,
    action,
    opts(ctx, { optional: ctx.config.dryRun, exact: false }),
  ));

  const introNext = await clickButton(page, ['Next'], action, {
    ...(ctx.config.dryRun ? opts(ctx) : {}),
    optional: true,
    allowDisabled: ctx.config.dryRun,
    footer: true,
    waitForEnabled: !ctx.config.dryRun && changed ? 3_000 : 0,
    afterClick: 'quick',
  });
  if (!ctx.config.dryRun && introNext.disabled && changed) {
    throw makeError('Content Rating intro is incomplete and Next is disabled', 'BUTTON_DISABLED');
  }
  if (introNext.clicked) await waitForUi(page, { mode: 'quick', timeout: 2_000, settle: 60 });

  if (ctx.config.dryRun) {
    await answerVisibleRadioGroups(page, rating, action, opts(ctx));
    await completeFormWizard(page, action, {
      dryRun: true,
      onStep: async () => ({ changed: false, groups: 0 }),
    });
    ctx.logger.info('[DRY] Content Rating controls verified', { section });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }

  const wizard = await completeFormWizard(page, action, {
    maxSteps: 25,
    waitForEnabled: 5_000,
    saveNames: ['Submit', 'Calculate', 'Save', 'Save as draft', 'Save draft'],
    blockSaveWhileNext: true,
    onStep: async () => answerContentRatingTabs(page, rating, action, ctx),
  });
  changed = addChanged(changed, wizard);

  if (wizard.groups === 0) {
    throw makeError('Content Rating questions were not found', 'CONTENT_RATING_QUESTIONS_NOT_FOUND');
  }

  // Official flow ends on Summary → Submit. Keep advancing if a draft Save left Next enabled.
  for (let advance = 0; advance < 12; advance += 1) {
    const next = await findButton(page, ['Next'], { exact: true, timeout: 800 });
    if (next && await next.isEnabled().catch(() => false) && (await next.getAttribute('aria-disabled').catch(() => null)) !== 'true') {
      await answerContentRatingTabs(page, rating, action, ctx);
      ctx.logger.info('Content Rating still has Next; continuing questionnaire', { section, advance });
      await clickButton(page, ['Next'], action, { exact: true, afterClick: 'quick', waitTimeout: 3_000 });
      changed = true;
      continue;
    }
    break;
  }

  const submit = await findButton(page, ['Submit'], { exact: true, timeout: 2_000 });
  if (submit && (await submit.isEnabled().catch(() => false)) && (await submit.getAttribute('aria-disabled').catch(() => null)) !== 'true') {
    await clickButton(page, ['Submit'], action, { exact: true, afterClick: 'navigation', waitTimeout: 12_000 });
    changed = true;
  } else if (!wizard.saved && !wizard.alreadySaved) {
    await saveChanges(page, true, action, {
      names: ['Submit', 'Save', 'Save as draft', 'Save draft'],
      forceSave: true,
      footer: true,
      dryRun: false,
    });
  }

  const leftoverNext = await findButton(page, ['Next'], { exact: true, timeout: 500 });
  if (leftoverNext && (await leftoverNext.isEnabled().catch(() => false))
    && (await leftoverNext.getAttribute('aria-disabled').catch(() => null)) !== 'true') {
    throw makeError(
      'Content Rating questionnaire was not finished; Next is still available after Save/Submit',
      'CONTENT_RATING_INCOMPLETE',
    );
  }

  await verifyContentRatingCompleted(page, ctx);
  await finishSection(page, ctx.config, section, ctx);
}

export async function targetAudience(page, ctx) {
  const section = 'target_audience';
  const action = scopedContext(ctx, section);
  const config = ctx.config.targetAudience;
  await openSection(page, ctx.config, 'app-content/target-audience-content?source=dashboard', section, ctx);
  const prerequisites = await readTargetAudiencePrerequisites(page);
  if (prerequisites?.length) {
    const detail = prerequisites.join('; ');
    if (ctx.config.dryRun) {
      ctx.logger.warn(
        'Target Audience is locked until prerequisite sections are saved in Play Console. '
        + 'Dry-run does not save Ads/App access, so this section cannot be verified yet.',
        { section, prerequisites },
      );
      await finishSection(page, ctx.config, section, ctx);
      return;
    }
    throw makeError(
      `Target Audience is locked. Save these sections in Play Console first: ${detail}`,
      'SECTION_LOCKED',
      { prerequisites },
    );
  }

  let changed = false;
  let foundAge = 0;
  for (const age of ['13-15', '16-17', '18 and over']) {
    const result = await setCheckbox(page, [age, age.replace('-', '–')], config.ageGroups.includes(age), action, opts(ctx, { optional: true }));
    if (result.found) foundAge += 1;
    changed = addChanged(changed, result);
  }
  if (!foundAge) throw makeError('Target Audience age checkboxes were not found', 'TARGET_AUDIENCE_CONTROLS_NOT_FOUND');
  changed = addChanged(changed, await setCheckbox(
    page,
    [/Restrict users.*minors/i],
    config.restrictMinors,
    action,
    opts(ctx, { optional: true, exact: false }),
  ));

  if (ctx.config.dryRun) {
    await completeFormWizard(page, action, {
      dryRun: true,
      onStep: async () => ({ changed: false, groups: 0 }),
    });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }

  const wizard = await completeFormWizard(page, action, {
    onStep: async () => {
      const appeal = await selectRadio(page, [config.appealsToChildren ? 'Yes' : 'No'], action, {
        exact: true,
        optional: true,
        timeout: 1_500,
      });
      return { changed: appeal.changed, groups: appeal.found ? 1 : 0 };
    },
  });
  changed = addChanged(changed, wizard);
  if (!wizard.saved && !wizard.alreadySaved) {
    await saveChanges(page, changed, action, { forceSave: true, footer: true, dryRun: false });
  }
  await finishSection(page, ctx.config, section, ctx);
}

async function skipDataSafetyCarousel(page, ctx, action) {
  const carousel = page.locator('console-carousel, onboarding-carousel, [debug-id*="carousel" i]');
  if (!(await carousel.first().isVisible().catch(() => false))) return;

  ctx.logger.info('Advance Data Safety intro carousel', { section: action.section });
  for (let slide = 0; slide < 6; slide += 1) {
    if (!(await carousel.first().isVisible().catch(() => false))) break;
    const dismissed = await clickButton(page, ['Get started', 'Start', 'Next', 'Close', 'Done'], action, {
      optional: true,
      exact: false,
      afterClick: 'quick',
      waitTimeout: 1_200,
      timeout: 800,
      scope: carousel.first(),
    });
    if (!dismissed.clicked) {
      const buttons = carousel.locator('button:visible');
      const count = await buttons.count().catch(() => 0);
      if (!count) break;
      await buttons.nth(Math.max(0, count - 1)).click({ timeout: 1_500 }).catch(() => {});
    }
    await waitForUi(page, { mode: 'quick', timeout: 1_000, settle: 30 });
  }
}

export async function dataSafety(page, ctx) {
  const section = 'data_safety';
  if (ctx.config.dataSafety.skip) {
    ctx.logger.info('Skip Data Safety by config', { section });
    return;
  }
  if (ctx.config.dataSafety.collectsOrSharesData) {
    throw makeError('Data Safety with collected/shared data needs an explicit data map and is not guessed automatically', 'DATA_SAFETY_EXPLICIT_MAP_REQUIRED');
  }
  const action = scopedContext(ctx, section);
  await openSection(page, ctx.config, 'app-content/data-privacy-security?source=dashboard', section, ctx, { reload: true });
  if (ctx.config.dryRun) {
    await skipDataSafetyCarousel(page, ctx, action);
    await clickButton(page, ['Next', 'Start', 'Get started', 'Edit', 'Manage'], action, {
      ...opts(ctx),
      optional: true,
      exact: false,
      allowDisabled: true,
      footer: true,
    });
    await completeFormWizard(page, action, {
      dryRun: true,
      saveNames: ['Save', 'Save draft', 'Save as draft'],
      onStep: async () => ({ changed: false, groups: 0 }),
    });
    ctx.logger.info('[DRY] Data Safety entry point verified', { section });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }

  await skipDataSafetyCarousel(page, ctx, action);

  // Bootstrap the collection gate. Play Console often uses unique radio name suffixes
  // (...--0 / --2); answerVisibleRadioGroups also handles that, but an explicit No helps
  // unlock Next when only two answers are visible.
  await selectRadio(
    page,
    [
      /does not collect or share/i,
      /^No$/,
    ],
    action,
    { exact: false, optional: true, timeout: 2_500 },
  );

  const wizard = await completeFormWizard(page, action, {
    saveNames: ['Save', 'Save draft', 'Save as draft'],
    maxSteps: 20,
    onStep: async () => answerVisibleRadioGroups(
      page,
      { allAnswersNo: true, answers: ctx.config.dataSafety.answers || {} },
      action,
      { dryRun: false },
    ),
  });
  if (!wizard.saved && !wizard.alreadySaved) {
    await saveChanges(page, wizard.changed, action, {
      names: ['Save', 'Save draft', 'Save as draft'],
      forceSave: true,
      footer: true,
      waitForEnabled: 8_000,
      dryRun: false,
    });
  }
  await finishSection(page, ctx.config, section, ctx);
}

export async function governmentApps(page, ctx) {
  return simpleRadioSection(page, ctx, {
    section: 'government_apps',
    route: 'app-content/government-apps?source=dashboard',
    answer: config => [config.governmentApps.isGovernmentApp ? 'Yes' : 'No'],
  });
}

export async function financialFeatures(page, ctx) {
  const section = 'financial_features';
  const action = scopedContext(ctx, section);
  const config = ctx.config.financialFeatures;
  await openSection(page, ctx.config, 'app-content/finance', section, ctx);
  let changed = false;
  changed = addChanged(changed, await selectRadio(
    page,
    [config.hasFinancialFeatures ? 'My app provides financial features' : "My app doesn't provide any financial features"],
    action,
    opts(ctx, { exact: false }),
  ));
  if (config.hasFinancialFeatures && !ctx.config.dryRun) {
    await clickButton(page, ['Next'], action, { footer: true, waitForEnabled: 3_000, afterClick: 'quick' });
    for (const feature of config.selectedFeatures || []) {
      changed = addChanged(changed, await setCheckbox(page, [feature], true, action, { exact: false }));
    }
  }
  if (ctx.config.dryRun) {
    await completeFormWizard(page, action, { dryRun: true, onStep: async () => ({ changed: false, groups: 0 }) });
  } else {
    const wizard = await completeFormWizard(page, action, {
      onStep: async () => ({ changed: false, groups: 0 }),
    });
    changed = addChanged(changed, wizard);
    if (!wizard.saved && !wizard.alreadySaved) {
      await saveChanges(page, changed, action, { forceSave: true, footer: true, dryRun: false });
    }
  }
  await finishSection(page, ctx.config, section, ctx);
}

export async function advertisingId(page, ctx) {
  const section = 'advertising_id';
  const action = scopedContext(ctx, section);
  const answer = [ctx.config.advertisingId.usesAdvertisingId ? 'Yes' : 'No'];
  await openSection(page, ctx.config, 'app-content/ad-id-declaration', section, ctx);
  let selected = await selectRadio(page, answer, action, opts(ctx, { exact: true, optional: true }));
  if (!selected.found) {
    await openSection(page, ctx.config, 'app-content/overview?source=dashboard', section, ctx);
    const start = await clickButton(
      page,
      ['Start declaration', 'Manage declaration', 'Edit declaration'],
      action,
      { optional: true, exact: false, afterClick: 'navigation' },
    );
    if (!start.clicked) {
      throw makeError('Advertising ID declaration entry point was not found', 'AD_ID_ENTRY_NOT_FOUND', { section });
    }
    await openSection(page, ctx.config, 'app-content/ad-id-declaration', section, ctx);
    selected = await selectRadio(page, answer, action, opts(ctx, { exact: true }));
  }
  await saveChanges(page, selected.changed, action, opts(ctx, { footer: true }));
  await finishSection(page, ctx.config, section, ctx);
}

export async function health(page, ctx) {
  const section = 'health';
  const action = scopedContext(ctx, section);
  const config = ctx.config.health;
  await openSection(page, ctx.config, 'app-content/health', section, ctx);
  let changed = false;
  changed = addChanged(changed, await selectRadio(
    page,
    [config.hasHealthFeatures ? 'My app has health features' : 'My app does not have any health features'],
    action,
    opts(ctx, { exact: false }),
  ));
  if (config.hasHealthFeatures && !ctx.config.dryRun) {
    await clickButton(page, ['Next'], action, { footer: true, waitForEnabled: 3_000, afterClick: 'quick' });
    for (const feature of config.selectedFeatures || []) {
      changed = addChanged(changed, await setCheckbox(page, [feature], true, action, { exact: false }));
    }
  }
  if (ctx.config.dryRun) {
    await completeFormWizard(page, action, { dryRun: true, onStep: async () => ({ changed: false, groups: 0 }) });
  } else {
    const wizard = await completeFormWizard(page, action, {
      onStep: async () => ({ changed: false, groups: 0 }),
    });
    changed = addChanged(changed, wizard);
    if (!wizard.saved && !wizard.alreadySaved) {
      await saveChanges(page, changed, action, { forceSave: true, footer: true, dryRun: false });
    }
  }
  await finishSection(page, ctx.config, section, ctx);
}

function applicationType(category) {
  const gameCategories = new Set([
    'action', 'adventure', 'arcade', 'board', 'card', 'casino', 'casual', 'educational',
    'music', 'puzzle', 'racing', 'role playing', 'simulation', 'sports', 'strategy', 'trivia', 'word',
  ]);
  return gameCategories.has(String(category || '').trim().toLowerCase()) ? 'Game' : 'App';
}

export async function storeSettings(page, ctx) {
  const section = 'store_settings';
  const action = scopedContext(ctx, section);
  const settings = ctx.config.storeSettings;
  await openSection(page, ctx.config, 'store-settings', section, ctx);

  await clickEditInSection(page, 'App category', action, opts(ctx));
  if (ctx.config.dryRun) {
    await ensureMegaOverlayClosed(page, 'App category', action, { timeout: 2_000 });
    await clickEditInSection(page, 'Store listing contact details', action, opts(ctx));
    await finishSection(page, ctx.config, section, ctx);
    return;
  }

  let panel = await activeMegaOverlay(page, 'App category', 5_000);
  if (!panel) throw makeError('App category edit panel did not open', 'DIALOG_NOT_OPENED', { section });
  let changed = false;
  const appType = applicationType(settings.category);
  changed = addChanged(changed, await selectDropdownOption(
    page,
    ['App', 'Game', 'App type'],
    appType,
    action,
    {
      scope: panel,
      optional: true,
      selectors: ['[debug-id="app-type-dropdown"] dropdown-button', '[debug-id="app-type-dropdown"] [role="button"]'],
    },
  ));
  if (!changed) {
    changed = addChanged(changed, await selectRadio(page, [appType], action, { scope: panel, optional: true }));
  }
  changed = addChanged(changed, await selectDropdownOption(
    page,
    ['Select a category', settings.category],
    settings.category,
    action,
    {
      scope: panel,
      selectors: [
        '[debug-id="category-dropdown"] dropdown-button',
        '[debug-id="category-dropdown"] [role="button"]',
        '[role="group"][aria-label="Category"] [role="button"]',
      ],
    },
  ));
  // Mega-overlay Save often leaves the panel open with Save disabled. Close explicitly
  // instead of waiting 12s+ on dialog-hide detection (the modal-in-modal hang).
  await saveChanges(page, changed, action, {
    scope: panel,
    closeIfUnchanged: true,
    waitForDialogClose: true,
    overlayTitle: 'App category',
    afterClick: 'quick',
    dialogCloseTimeout: 4_000,
    throwIfOverlayOpen: true,
  });
  await ensureMegaOverlayClosed(page, 'App category', action, { timeout: 2_000, throwIfOpen: true });
  await waitForUi(page, { mode: 'quick', timeout: 800, settle: 40 });

  await clickEditInSection(page, 'Store listing contact details', action, { afterClick: 'quick' });
  panel = await activeMegaOverlay(page, 'Store listing contact details', 5_000);
  if (!panel) throw makeError('Store listing contact edit panel did not open', 'DIALOG_NOT_OPENED', { section });
  changed = false;
  changed = addChanged(changed, await fillInput(page, ['Email address', 'Email'], settings.contactEmail, action, {
    scope: panel,
    selectors: [
      'input[type="email"]',
      '[role="group"][aria-label*="Email" i] input',
      'input[type="text"]',
    ],
  }));
  if (settings.website) changed = addChanged(changed, await fillInput(page, ['Website'], settings.website, action, { scope: panel, optional: true }));
  if (settings.phone) changed = addChanged(changed, await fillInput(page, ['Phone number', 'Phone'], settings.phone, action, { scope: panel, optional: true }));
  await saveChanges(page, changed, action, {
    scope: panel,
    closeIfUnchanged: true,
    waitForDialogClose: true,
    overlayTitle: 'Store listing contact details',
    afterClick: 'quick',
    dialogCloseTimeout: 4_000,
    throwIfOverlayOpen: true,
  });
  await ensureMegaOverlayClosed(page, 'Store listing contact details', action, { timeout: 2_000 });
  await finishSection(page, ctx.config, section, ctx);
}

export async function storeListing(page, ctx) {
  const section = 'store_listing';
  const action = scopedContext(ctx, section);
  const listing = ctx.config.storeListing;
  await openSection(page, ctx.config, 'main-store-listing', section, ctx);
  let changed = false;
  changed = addChanged(changed, await fillInput(page, ['App name'], listing.appName, action, opts(ctx, {
    selectors: ['[role="group"][aria-label="App name"] input', 'input[aria-label="App name"]'],
  })));
  changed = addChanged(changed, await fillInput(page, ['Short description'], listing.shortDescription, action, opts(ctx, {
    selectors: ['input[aria-label*="Short description" i]'],
  })));
  changed = addChanged(changed, await fillInput(page, ['Full description'], listing.fullDescription, action, opts(ctx, {
    selectors: ['textarea[aria-label*="Full description" i]'],
  })));
  if (listing.iconPath) changed = addChanged(changed, await uploadMediaAsset(page, ['App icon', 'Icon'], listing.iconPath, action, opts(ctx)));
  if (listing.featureGraphicPath) changed = addChanged(changed, await uploadMediaAsset(page, ['Feature graphic', 'Feature image'], listing.featureGraphicPath, action, opts(ctx)));
  if (listing.phoneScreenshots.length) changed = addChanged(changed, await uploadMediaAsset(page, ['Phone screenshots', 'Screenshots', 'Phone'], listing.phoneScreenshots, action, opts(ctx)));
  if (listing.sevenInchScreenshots.length) changed = addChanged(changed, await uploadMediaAsset(page, ['7-inch tablet screenshots', '7-inch'], listing.sevenInchScreenshots, action, opts(ctx)));
  if (listing.tenInchScreenshots.length) changed = addChanged(changed, await uploadMediaAsset(page, ['10-inch tablet screenshots', '10-inch'], listing.tenInchScreenshots, action, opts(ctx)));
  await saveChanges(page, changed, action, opts(ctx, { footer: true }));
  await finishSection(page, ctx.config, section, ctx);
}

async function waitForReleaseRoute(page, pattern, section) {
  try {
    await page.waitForURL(pattern, { timeout: 30_000 });
  } catch (error) {
    throw makeError(
      `Release did not reach the expected page: ${page.url()}`,
      'RELEASE_ROUTE_NOT_REACHED',
      { section, expected: String(pattern), cause: error?.message },
    );
  }
  await waitForUi(page, { mode: 'navigation', timeout: 15_000, settle: 100 });
}

export async function releaseUpload(page, ctx) {
  const section = 'release_upload';
  const action = scopedContext(ctx, section);
  const release = ctx.config.release;
  await openSection(page, ctx.config, `tracks/${release.track}?tab=releases`, section, ctx);
  const create = await clickButton(page, ['Create new release', 'Create a new release', 'Create release', 'Edit release'], action, {
    ...opts(ctx),
    optional: ctx.config.dryRun,
    exact: false,
    timeout: 4_000,
  });
  if (ctx.config.dryRun) {
    const aabPath = path.resolve(release.aabPath);
    if (!fs.existsSync(aabPath)) {
      throw makeError(`AAB does not exist: ${aabPath}`, 'UPLOAD_FILE_MISSING', { section });
    }
    ctx.logger.info('[DRY] Release entry point and AAB path verified', { section, createButtonFound: create.found });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }
  if (!create.clicked) throw makeError('Release editor did not open', 'RELEASE_EDITOR_NOT_OPENED', { section });
  await waitForReleaseRoute(page, /\/tracks\/[^/]+\/(?:create|releases\/\d+\/prepare)/, section);
  let changed = false;
  changed = addChanged(changed, await uploadAab(page, release.aabPath, action));
  if (release.releaseName) changed = addChanged(changed, await fillInput(page, ['Release name'], release.releaseName, action, {
    selectors: ['input[aria-label*="Release name" i]'],
  }));
  if (release.releaseNotes) {
    const notesControl = page.locator('textarea[aria-label*="Release notes" i], textarea').first();
    const template = await notesControl.inputValue().catch(async () => await notesControl.getAttribute('placeholder').catch(() => ''));
    const locale = String(template || '').match(/<([a-z]{2}(?:-[A-Z]{2})?)>[\s\S]*<\/\1>/i)?.[1];
    const notes = locale && !/<[a-z]{2}(?:-[A-Z]{2})?>/i.test(release.releaseNotes)
      ? `<${locale}>\n${release.releaseNotes}\n</${locale}>`
      : release.releaseNotes;
    changed = addChanged(changed, await fillInput(page, ['Release notes', "What's new", 'What is new'], notes, action, {
      selectors: ['textarea[aria-label*="Release notes" i]', 'textarea'],
    }));
  }
  if (release.saveRelease || release.submit) {
    const next = await clickButton(page, ['Next'], action, {
      footer: true,
      waitForEnabled: 180_000,
      afterClick: 'none',
    });
    if (next.disabled) throw makeError('Release Next button is disabled after AAB upload', 'BUTTON_DISABLED');
    await waitForReleaseRoute(page, /\/tracks\/[^/]+\/releases\/\d+\/review/, section);
    await clickButton(page, ['Save', 'Save as draft'], action, { footer: true, exact: false, afterClick: 'navigation' });
  } else if (changed) {
    ctx.logger.info('Release was filled but not saved because saveRelease=false', { section });
  }
  await finishSection(page, ctx.config, section, ctx);
}

export async function submitForReview(page, ctx) {
  const section = 'submit_for_review';
  const action = scopedContext(ctx, section);
  await openSection(page, ctx.config, 'publishing', section, ctx);
  const candidates = [/Submit \d+ changes? for review/i, /Submit changes? for review/i];
  if (ctx.config.dryRun) {
    await clickButton(page, candidates, action, { dryRun: true, exact: false });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }
  if (ctx.config.confirmBeforeLegalSubmit && !ctx.confirmSubmit) {
    throw makeError('Final submission requires --confirm-submit=true', 'SUBMIT_CONFIRMATION_REQUIRED');
  }
  await clickButton(page, candidates, action, { exact: false });
  const dialog = await activeDialog(page, 5_000);
  if (!dialog) throw makeError('Submit confirmation dialog did not open', 'DIALOG_NOT_OPENED');
  await clickButton(page, ['Send changes for review'], action, { scope: dialog, exact: true });
  await finishSection(page, ctx.config, section, ctx);
}
