import test from 'node:test';
import assert from 'node:assert/strict';

import { bool, normalizeConfig, textRx, validateConfig } from '../src/common.mjs';

function minimalConfig() {
  return {
    developerId: '123456789',
    appId: '987654321',
    dryRun: true,
    sections: {
      privacyPolicy: false,
      appAccess: false,
      ads: false,
      contentRating: false,
      targetAudience: false,
      dataSafety: false,
      governmentApps: false,
      financialFeatures: false,
      advertisingId: false,
      health: false,
      storeSettings: false,
      storeListing: false,
      releaseUpload: false,
      submitForReview: false,
    },
  };
}

test('bool handles common command-line forms', () => {
  assert.equal(bool('true'), true);
  assert.equal(bool('YES'), true);
  assert.equal(bool('0'), false);
  assert.equal(bool(undefined, true), true);
});

test('textRx escapes labels and supports exact matching', () => {
  const pattern = textRx("My app doesn't provide any financial features");
  assert.equal(pattern.test("My app doesn't provide any financial features"), true);
  assert.equal(pattern.test('prefix My app'), false);
});

test('normalizeConfig supports legacy fields', () => {
  const config = normalizeConfig({
    ...minimalConfig(),
    privacyPolicyUrl: 'https://example.com/privacy',
    contactEmail: 'support@example.com',
    storeCategory: 'Tools',
    appAccess: { requiresLogin: true, login: { username: 'demo', password: 'secret', instructions: 'Use demo' } },
  }, 'automation_config.json');
  assert.equal(config.privacyPolicy.url, 'https://example.com/privacy');
  assert.equal(config.storeSettings.contactEmail, 'support@example.com');
  assert.equal(config.appAccess.username, 'demo');
});

test('validateConfig accepts a safe minimal config', () => {
  const config = normalizeConfig(minimalConfig(), 'automation_config.json');
  assert.doesNotThrow(() => validateConfig(config));
});

test('validateConfig rejects missing Play Console ids', () => {
  const config = normalizeConfig({ ...minimalConfig(), developerId: '', appId: 'abc' }, 'automation_config.json');
  assert.throws(() => validateConfig(config), /developerId/);
});

