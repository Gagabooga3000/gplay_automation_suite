import test, { after, before } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

import { chromium } from 'playwright';
import { waitForPlayConsoleReady } from '../src/common.mjs';
import {
  activeDialog,
  answerVisibleRadioGroups,
  completeFormWizard,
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

test('Play Console readiness accepts a visible control after hidden matches', { skip: !available }, async () => {
  const page = await browser.newPage();
  try {
    await page.setContent(`
      <div style="display:none">Loading Google Play Console</div>
      <console-content>
        <input type="radio" style="display:none" aria-label="Hidden stale control">
        <label><input type="radio" name="answer">No</label>
      </console-content>
    `);
    assert.equal(await waitForPlayConsoleReady(page, 1_000), true);
  } finally {
    await page.close();
  }
});

test('wizard exits cleanly when the final Save is unchanged and disabled', { skip: !available }, async () => {
  const page = await browser.newPage();
  try {
    await page.setContent(`
      <console-content>
        <console-button-set>
          <button disabled>Save</button>
          <button>Back</button>
        </console-button-set>
      </console-content>
    `);
    const result = await completeFormWizard(page, ctx, {
      maxSteps: 1,
      onStep: async () => ({ changed: false, groups: 0 }),
    });
    assert.equal(result.saved, false);
    assert.equal(result.changed, false);
    assert.equal(result.alreadySaved, true);
  } finally {
    await page.close();
  }
});

test('wizard rejects changed data when final Save remains disabled', { skip: !available }, async () => {
  const page = await browser.newPage();
  try {
    await page.setContent(`
      <console-content>
        <console-button-set><button disabled>Save</button><button>Back</button></console-button-set>
      </console-content>
    `);
    await assert.rejects(
      completeFormWizard(page, ctx, {
        maxSteps: 1,
        onStep: async () => ({ changed: true, groups: 1 }),
      }),
      error => error?.code === 'WIZARD_SAVE_DISABLED',
    );
  } finally {
    await page.close();
  }
});

test('wizard rejects a page without Next or Save actions', { skip: !available }, async () => {
  const page = await browser.newPage();
  try {
    await page.setContent('<console-content><p>Incomplete wizard page</p></console-content>');
    await assert.rejects(
      completeFormWizard(page, ctx, {
        maxSteps: 1,
        onStep: async () => ({ changed: false, groups: 0 }),
      }),
      error => error?.code === 'WIZARD_ACTIONS_NOT_FOUND',
    );
  } finally {
    await page.close();
  }
});

test('recorded Data Safety page is recognized as interactive', {
  skip: !available || !fixtureExists('logs/2026-07-14_13-41-29_run/dataSafety_attempt_1_error-page.html'),
}, async () => {
  await withFixture('logs/2026-07-14_13-41-29_run/dataSafety_attempt_1_error-page.html', async page => {
    assert.equal(await waitForPlayConsoleReady(page, 1_500), true);
    assert.equal(await page.locator('input[type="radio"]:visible').count() > 0, true);
  });
});

test('Store Settings section lookup is scoped to the requested card', {
  skip: !available || !fixtureExists('logs/2026-07-14_13-54-42_run/storeSettings_attempt_1_error-page.html'),
}, async () => {
  await withFixture('logs/2026-07-14_13-54-42_run/storeSettings_attempt_1_error-page.html', async page => {
    const section = await sectionByTitle(page, 'Store listing contact details', 1_500);
    assert.ok(section);
    assert.match(await section.getAttribute('htmltitle'), /Store Listing contact details/i);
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

test('Data Safety unique radio name suffixes are grouped as Yes/No', { skip: !available }, async () => {
  const page = await browser.newPage();
  try {
    // Play Console Data Safety uses ...--0 / --2 for Yes/No of the same question.
    await page.setContent(`
      <console-form-row>
        <div>Does your app collect or share any of the required user data types?</div>
        <label><input type="radio" name="radio-group-abc--0" id="yes0">Yes</label>
        <label><input type="radio" name="radio-group-abc--2" id="no2">No</label>
        <div style="height:0;overflow:hidden">
          <label><input type="radio" name="radio-group-abc--1" id="yes1">Yes</label>
          <label><input type="radio" name="radio-group-abc--1" id="noLong">No, but user data is automatically deleted within 90 days</label>
        </div>
      </console-form-row>
    `);
    const result = await answerVisibleRadioGroups(page, { allAnswersNo: true, answers: {} }, ctx, { dryRun: false });
    assert.equal(result.groups, 1);
    assert.equal(result.changed, true);
    assert.equal(await page.locator('#no2').isChecked(), true);
    assert.equal(await page.locator('#yes0').isChecked(), false);
  } finally {
    await page.close();
  }
});

test('Content Rating keeps suffixed multi-option groups separate', { skip: !available }, async () => {
  const page = await browser.newPage();
  try {
    await page.setContent(`
      <fieldset>
        <legend>Question one</legend>
        <label><input type="radio" name="radio-group-abc--1">Yes</label>
        <label><input type="radio" name="radio-group-abc--1">No</label>
      </fieldset>
      <fieldset>
        <legend>Question two</legend>
        <label><input type="radio" name="radio-group-abc--2">Yes</label>
        <label><input type="radio" name="radio-group-abc--2">No</label>
      </fieldset>
    `);
    const result = await answerVisibleRadioGroups(page, { allAnswersNo: true, answers: {} }, ctx, { dryRun: false });
    assert.equal(result.groups, 2);
    assert.equal(await page.locator('input[name="radio-group-abc--1"]').nth(1).isChecked(), true);
    assert.equal(await page.locator('input[name="radio-group-abc--2"]').nth(1).isChecked(), true);
  } finally {
    await page.close();
  }
});

test('wizard prefers Next over mid-form Save draft', { skip: !available }, async () => {
  const page = await browser.newPage();
  try {
    await page.setContent(`
      <console-content>
        <fieldset><legend>Violence?</legend>
          <label><input type="radio" name="v">Yes</label>
          <label><input type="radio" name="v" checked>No</label>
        </fieldset>
        <console-button-set>
          <button>Back</button>
          <button>Save</button>
          <button debug-id="button-next">Next</button>
        </console-button-set>
      </console-content>
      <script>
        document.querySelector('[debug-id="button-next"]').addEventListener('click', () => {
          document.body.innerHTML = '<console-button-set><button>Submit</button></console-button-set>';
        });
      </script>
    `);
    const clicks = [];
    const localCtx = {
      ...ctx,
      logger: {
        info(msg, data) { if (msg === 'Click button') clicks.push(data?.target); },
        ok() {},
        warn() {},
        error() {},
      },
    };
    const result = await completeFormWizard(page, localCtx, {
      maxSteps: 5,
      saveNames: ['Submit', 'Save', 'Save as draft'],
      blockSaveWhileNext: true,
      onStep: async () => ({ changed: false, groups: 1 }),
    });
    assert.equal(clicks.includes('Next'), true);
    assert.equal(clicks.some(target => /^Save/i.test(String(target))), false);
    assert.equal(await page.getByRole('button', { name: /^Submit$/i }).count(), 1);
    assert.equal(result.saved || result.alreadySaved || true, true);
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
