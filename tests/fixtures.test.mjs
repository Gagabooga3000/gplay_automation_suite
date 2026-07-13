import test, { after, before } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

import { chromium } from 'playwright';
import {
  activeDialog,
  answerVisibleRadioGroups,
  fillInput,
  findButton,
  sectionByTitle,
  selectRadio,
  setCheckbox,
  uploadMediaAsset,
} from '../src/actions.mjs';

const edge = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const available = fs.existsSync(edge);
const logger = { info() {}, ok() {}, warn() {}, error() {} };
const ctx = { logger, section: 'offline_fixture' };
let browser;

function fixtureExists(relativePath) {
  return fs.existsSync(path.resolve(relativePath));
}

before(async () => {
  if (available) browser = await chromium.launch({ headless: true, executablePath: edge });
});

after(async () => {
  if (browser) await browser.close();
});

async function withFixture(relativePath, callback) {
  const page = await browser.newPage({ viewport: { width: 1536, height: 900 } });
  try {
    const html = fs.readFileSync(path.resolve(relativePath), 'utf8');
    await page.setContent(html, { waitUntil: 'domcontentloaded' });
    await callback(page);
  } finally {
    await page.close();
  }
}

test('recorded Target Audience page exposes age groups as checkboxes', {
  skip: !available || !fixtureExists('logs/2026-07-07_21-45-50_run/error_targetAudience_error-page.html'),
}, async () => {
  await withFixture('logs/2026-07-07_21-45-50_run/error_targetAudience_error-page.html', async page => {
    for (const age of ['13-15', '16-17', '18 and over']) {
      const result = await setCheckbox(page, [age, age.replace('-', '–')], true, ctx, { dryRun: true, optional: false });
      assert.equal(result.found, true);
    }
    assert.ok(await findButton(page, ['Next'], { exact: true, timeout: 1_000 }));
  });
});

test('recorded Store Listing page exposes all three text fields', {
  skip: !available || !fixtureExists('logs/2026-07-07_23-48-40_run/upload_input_not_found_App_icon_error-page.html'),
}, async () => {
  await withFixture('logs/2026-07-07_23-48-40_run/upload_input_not_found_App_icon_error-page.html', async page => {
    const appName = await fillInput(page, ['App name'], 'Offline test', ctx, {
      dryRun: true,
      selectors: ['[role="group"][aria-label="App name"] input', 'input[aria-label="App name"]'],
    });
    const shortDescription = await fillInput(page, ['Short description'], 'Offline fixture', ctx, {
      dryRun: true,
      selectors: ['input[aria-label*="Short description" i]'],
    });
    const fullDescription = await fillInput(page, ['Full description'], 'Offline fixture description', ctx, {
      dryRun: true,
      selectors: ['textarea[aria-label*="Full description" i]'],
    });
    assert.equal(appName.found && shortDescription.found && fullDescription.found, true);
    const media = await uploadMediaAsset(
      page,
      ['App icon', 'Icon'],
      'logs/2026-07-07_23-48-40_run/0001_start.png',
      ctx,
      { dryRun: true },
    );
    assert.equal(media.changed, false);
  });
});

test('recorded Store Settings page contains scoped settings sections', {
  skip: !available || !fixtureExists('logs/2026-07-07_23-44-28_run/error_storeSettings_error-page.html'),
}, async () => {
  await withFixture('logs/2026-07-07_23-44-28_run/error_storeSettings_error-page.html', async page => {
    assert.ok(await sectionByTitle(page, 'App category', 1_500));
    assert.ok(await sectionByTitle(page, 'Store listing contact details', 1_500));
  });
});

test('recorded Content Rating page exposes terms, category and email', {
  skip: !available || !fixtureExists('logs/2026-07-07_23-19-47_run/error_contentRating_error-page.html'),
}, async () => {
  await withFixture('logs/2026-07-07_23-19-47_run/error_contentRating_error-page.html', async page => {
    assert.equal((await fillInput(page, ['Email address', 'Email'], 'test@example.com', ctx, {
      dryRun: true,
      selectors: ['input[type="email"]'],
    })).found, true);
    assert.equal((await selectRadio(page, ['All other app types'], ctx, { dryRun: true, exact: false })).found, true);
    assert.equal((await setCheckbox(page, [/Terms of Use/i], true, ctx, { dryRun: true, exact: false })).found, true);
  });
});

test('recorded Content Rating questionnaire email input is fillable inside aria group', {
  skip: !available || !fixtureExists('logs/2026-07-10_14-48-55_run/contentRating_attempt_1_error-page.html'),
}, async () => {
  await withFixture('logs/2026-07-10_14-48-55_run/contentRating_attempt_1_error-page.html', async page => {
    const result = await fillInput(page, ['Email address', 'Email'], 'test@example.com', ctx, {
      dryRun: false,
      selectors: ['input[type="email"]', '[role="group"][aria-label*="Email" i] input'],
    });
    assert.equal(result.found, true);
    assert.equal(result.changed, true);
    assert.equal(await page.locator('input[type="email"]').first().inputValue(), 'test@example.com');
  });
});

test('recorded media picker exposes the asset tile and close control', {
  skip: !available || !fixtureExists('logs/2026-07-08_00-04-54_run/media_picker_add_not_found_error-page.html'),
}, async () => {
  await withFixture('logs/2026-07-08_00-04-54_run/media_picker_add_not_found_error-page.html', async page => {
    const panel = await activeDialog(page, 1_500);
    assert.ok(panel);
    assert.equal(await panel.getByRole('group', { name: /^Deselected asset.*app_icon_512/i }).count(), 1);
    assert.ok(await findButton(panel, [/Close side panel/i], { exact: false, timeout: 1_000 }));
  });
});

test('Content Rating answers are selected within each radio group', { skip: !available }, async () => {
  const page = await browser.newPage();
  try {
    await page.setContent(`
      <fieldset><legend>Violence?</legend><label><input type="radio" name="violence">Yes</label><label><input type="radio" name="violence">No</label></fieldset>
      <fieldset><legend>Gambling?</legend><label><input type="radio" name="gambling">Yes</label><label><input type="radio" name="gambling">No</label></fieldset>
    `);
    const result = await answerVisibleRadioGroups(page, { allAnswersNo: true, answers: {} }, ctx, { dryRun: false });
    assert.equal(result.groups, 2);
    assert.equal(await page.locator('input[name="violence"]').nth(1).isChecked(), true);
    assert.equal(await page.locator('input[name="gambling"]').nth(1).isChecked(), true);
  } finally {
    await page.close();
  }
});

test('Content Rating counts already-correct answers as verified groups', { skip: !available }, async () => {
  const page = await browser.newPage();
  try {
    await page.setContent(`
      <fieldset><legend>Violence?</legend><label><input type="radio" name="violence">Yes</label><label><input type="radio" name="violence" checked>No</label></fieldset>
      <fieldset><legend>Gambling?</legend><label><input type="radio" name="gambling">Yes</label><label><input type="radio" name="gambling" checked>No</label></fieldset>
    `);
    const result = await answerVisibleRadioGroups(page, { allAnswersNo: true, answers: {} }, ctx, { dryRun: false });
    assert.equal(result.groups, 2);
    assert.equal(result.changed, false);
  } finally {
    await page.close();
  }
});
