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
  activeSidePanel,
  answerVisibleRadioGroups,
  clickButton,
  clickEditInSection,
  findButton,
  closeDialog,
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
  if (/content-rating-iarc-questionnaire/i.test(page.url())) return true;
  const email = page.locator('input[type="email"], [role="group"][aria-label*="Email" i] input').first();
  return await email.isVisible().catch(() => false);
}

async function ensureContentRatingQuestionnaire(page, ctx, action) {
  if (await isContentRatingQuestionnaireReady(page)) return;

  await openSection(page, ctx.config, 'app-content/content-rating-iarc-questionnaire?source=dashboard', 'content_rating_questionnaire', ctx);
  if (await isContentRatingQuestionnaireReady(page)) return;

  const resumed = await clickButton(
    page,
    ['Edit questionnaire', 'Continue questionnaire', 'Resume questionnaire', 'Edit'],
    action,
    { optional: true, exact: true, timeout: 2_500 },
  );
  if (resumed.clicked) {
    await waitForUi(page);
    if (await isContentRatingQuestionnaireReady(page)) return;
  }

  if (!ctx.config.dryRun) {
    const started = await clickButton(
      page,
      [/^Start questionnaire$/i, /^Take questionnaire$/i],
      action,
      { optional: true, exact: true, timeout: 1_500 },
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

async function simpleRadioSection(page, ctx, definition) {
  const action = scopedContext(ctx, definition.section);
  await openSection(page, ctx.config, definition.route, definition.section, ctx);
  const answer = definition.answer(ctx.config);
  const selected = await selectRadio(page, answer, action, opts(ctx, { exact: definition.exact !== false }));
  await saveChanges(page, selected.changed, action, opts(ctx));
  await finishSection(page, ctx.config, definition.section, ctx);
}

export async function privacyPolicy(page, ctx) {
  const section = 'privacy_policy';
  const action = scopedContext(ctx, section);
  await openSection(page, ctx.config, 'app-content/privacy-policy?source=dashboard', section, ctx);
  const result = await fillInput(page, ['Privacy policy URL', 'Privacy policy'], ctx.config.privacyPolicy.url, action, opts(ctx, {
    selectors: ['input[aria-label*="Privacy policy" i]', 'input[type="url"]'],
  }));
  await saveChanges(page, result.changed, action, opts(ctx));
  await finishSection(page, ctx.config, section, ctx);
}

export async function appAccess(page, ctx) {
  const section = 'app_access';
  const action = scopedContext(ctx, section);
  const config = ctx.config.appAccess;
  await openSection(page, ctx.config, 'app-content/testing-credentials?source=dashboard', section, ctx);
  const noLabels = [
    'No, all functionality is available without special access',
    'No, all or some functionality is available without special access',
    'No',
  ];
  const yesLabels = [
    'Yes, all or some functionality is restricted',
    'Yes, some functionality is restricted',
    'Yes',
  ];
  let changed = false;
  changed = addChanged(changed, await selectRadio(page, config.requiresLogin ? yesLabels : noLabels, action, opts(ctx)));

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
  await saveChanges(page, changed, action, opts(ctx));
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
  await ensureContentRatingQuestionnaire(page, ctx, action);

  let changed = false;
  const email = rating.email || ctx.config.storeSettings.contactEmail;
  const emailResult = await fillInput(page, ['Email address', 'Email'], email, action, opts(ctx, {
    optional: ctx.config.dryRun,
    selectors: [
      'input[type="email"]',
      '[role="group"][aria-label*="Email" i] input',
      'console-form-row input[type="email"]',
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
    waitForEnabled: !ctx.config.dryRun && changed ? 8_000 : 0,
  });
  if (!ctx.config.dryRun && introNext.disabled && changed) {
    throw makeError('Content Rating intro is incomplete and Next is disabled', 'BUTTON_DISABLED');
  }
  if (introNext.clicked) await waitForUi(page);

  let answers = await answerVisibleRadioGroups(page, rating, action, opts(ctx));
  changed = addChanged(changed, answers);

  if (ctx.config.dryRun) {
    await clickButton(page, ['Next'], action, { ...opts(ctx), optional: true, allowDisabled: true });
    ctx.logger.info('[DRY] Content Rating controls verified; disabled Next is expected because dry-run does not select answers', { section });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }
  if (!answers.groups) throw makeError('Content Rating questions were not found', 'CONTENT_RATING_QUESTIONS_NOT_FOUND');

  for (let step = 0; step < 5; step += 1) {
    const next = await clickButton(page, ['Next'], action, { optional: true, allowDisabled: true, timeout: 2_000 });
    if (!next.found) break;
    if (next.clicked) {
      changed = true;
      await waitForUi(page);
    }
    const saveButton = await findButton(page, ['Save', 'Save as draft', 'Submit'], { exact: true, timeout: 400 });
    if (saveButton) break;
  }

  await saveChanges(page, changed, action, { names: ['Save', 'Save as draft', 'Submit'], dryRun: false });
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
    await clickButton(page, ['Next'], action, { ...opts(ctx), optional: true, allowDisabled: true });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }
  const firstNext = await clickButton(page, ['Next'], action, { optional: true, allowDisabled: true });
  if (firstNext.disabled && changed) throw makeError('Target Audience Next button is disabled after selecting age groups', 'BUTTON_DISABLED');
  if (firstNext.clicked) {
    // For age groups 13+, Play Console currently jumps directly to Summary.
    // If Google shows an additional appeal-to-children step, answer only that visible group.
    const appeal = await selectRadio(page, [config.appealsToChildren ? 'Yes' : 'No'], action, { exact: true, optional: true, timeout: 1_500 });
    if (appeal.found) {
      changed = addChanged(changed, appeal);
      await clickButton(page, ['Next'], action, { optional: true, allowDisabled: true });
    }
  }
  await saveChanges(page, changed, action, opts(ctx));
  await finishSection(page, ctx.config, section, ctx);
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
  await openSection(page, ctx.config, 'app-content/data-privacy-security?source=dashboard', section, ctx);
  if (ctx.config.dryRun) {
    await clickButton(page, ['Next', 'Start', 'Edit'], action, { ...opts(ctx), optional: true, exact: false, allowDisabled: true });
    ctx.logger.info('[DRY] Data Safety entry point verified', { section });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }
  await clickButton(page, ['Next', 'Start', 'Edit'], action, { optional: true, exact: false, allowDisabled: true });
  const selected = await selectRadio(page, ['No'], action, { exact: true });
  await clickButton(page, ['Next'], action, { optional: true, allowDisabled: true, waitForEnabled: selected.changed ? 5_000 : 0 });
  await saveChanges(page, selected.changed, action, opts(ctx));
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
    await clickButton(page, ['Next'], action, { waitForEnabled: 5_000 });
    for (const feature of config.selectedFeatures || []) {
      changed = addChanged(changed, await setCheckbox(page, [feature], true, action, { exact: false }));
    }
  }
  if (!ctx.config.dryRun) {
    await clickButton(page, ['Next'], action, { optional: true, waitForEnabled: changed ? 5_000 : 0 });
  } else {
    await clickButton(page, ['Next'], action, { ...opts(ctx), optional: true, allowDisabled: true });
  }
  await saveChanges(page, changed, action, opts(ctx));
  await finishSection(page, ctx.config, section, ctx);
}

export async function advertisingId(page, ctx) {
  return simpleRadioSection(page, ctx, {
    section: 'advertising_id',
    route: 'app-content/ad-id-declaration',
    answer: config => [config.advertisingId.usesAdvertisingId ? 'Yes' : 'No'],
  });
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
    await clickButton(page, ['Next'], action, { waitForEnabled: 5_000 });
    for (const feature of config.selectedFeatures || []) {
      changed = addChanged(changed, await setCheckbox(page, [feature], true, action, { exact: false }));
    }
  }
  if (!ctx.config.dryRun) {
    await clickButton(page, ['Next'], action, { optional: true, waitForEnabled: changed ? 5_000 : 0 });
  } else {
    await clickButton(page, ['Next'], action, { ...opts(ctx), optional: true, allowDisabled: true });
  }
  await saveChanges(page, changed, action, opts(ctx));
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
    await clickEditInSection(page, 'Store listing contact details', action, opts(ctx));
    await finishSection(page, ctx.config, section, ctx);
    return;
  }

  let panel = await activeMegaOverlay(page, 'App category', 8_000);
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
  await saveChanges(page, changed, action, { scope: panel, closeIfUnchanged: true, waitForDialogClose: true });
  await closeDialog(page, action);
  await waitForUi(page, { timeout: 3_000, settle: 250 });

  await clickEditInSection(page, 'Store listing contact details', action);
  panel = await activeMegaOverlay(page, 'Store listing contact details', 8_000)
    || await activeSidePanel(page, 2_000)
    || await activeDialog(page, 2_000);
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
  await saveChanges(page, changed, action, { scope: panel, closeIfUnchanged: true, waitForDialogClose: true });
  await closeDialog(page, action);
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
  await saveChanges(page, changed, action, opts(ctx));
  await finishSection(page, ctx.config, section, ctx);
}

export async function releaseUpload(page, ctx) {
  const section = 'release_upload';
  const action = scopedContext(ctx, section);
  const release = ctx.config.release;
  await openSection(page, ctx.config, `tracks/${release.track}?tab=releases`, section, ctx);
  const create = await clickButton(page, ['Create new release', 'Create a new release', 'Create release', 'Edit release'], action, {
    ...opts(ctx),
    optional: true,
    exact: false,
    timeout: 4_000,
  });
  if (ctx.config.dryRun) {
    ctx.logger.info('[DRY] Release entry point and AAB path verified', { section, createButtonFound: create.found });
    await finishSection(page, ctx.config, section, ctx);
    return;
  }
  await waitForUi(page, { timeout: 15_000 });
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
    const next = await clickButton(page, ['Next'], action, { optional: true, allowDisabled: true, waitForEnabled: 180_000 });
    if (next.disabled) throw makeError('Release Next button is disabled after AAB upload', 'BUTTON_DISABLED');
    await waitForUi(page, { timeout: 20_000 });
    await clickButton(page, ['Save', 'Save as draft'], action, { exact: false });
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
