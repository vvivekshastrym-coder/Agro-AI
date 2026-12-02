// Generates/updates the Kannada string packs for the partner pages from the English packs.
// Keeps any Kannada value already written; new keys are added with an empty value ("" falls back
// to English at runtime). Every file is marked as needing review by a native speaker.
//
//   node scripts/gen-kn-skeleton.mjs
import fs from 'fs';
import path from 'path';
import vm from 'vm';

const root = process.cwd();
const packs = [
  { en: 'js/logistics/i18n-en.js', kn: 'js/logistics/i18n-kn.js', global: 'AgroLogisticsI18n' },
  { en: 'js/driver/i18n-en.js', kn: 'js/driver/i18n-kn.js', global: 'AgroDriverI18n' },
];

function loadEnglish(file, globalName) {
  const sandbox = { window: {}, document: { documentElement: {} } };
  vm.runInNewContext(fs.readFileSync(path.join(root, file), 'utf8'), sandbox);
  const api = sandbox.window[globalName];
  const out = {};
  const keys = api.keys ? api.keys() : null;
  // driver pack has no keys(): read the object literal through t() on every key found in the source
  const src = fs.readFileSync(path.join(root, file), 'utf8');
  const found = keys || [...src.matchAll(/^\s+'([a-z0-9_.]+)':/gm)].map((m) => m[1]);
  for (const k of found) out[k] = api.t(k);
  return out;
}

function loadExisting(file) {
  const p = path.join(root, file);
  if (!fs.existsSync(p)) return {};
  const sandbox = { window: { __kn: null }, document: { documentElement: {} } };
  sandbox.window.AgroLogisticsI18n = sandbox.window.AgroDriverI18n = { add: (_c, pack) => { sandbox.window.__kn = pack; } };
  vm.runInNewContext(fs.readFileSync(p, 'utf8'), sandbox);
  return sandbox.window.__kn || {};
}

for (const { en, kn, global } of packs) {
  const english = loadEnglish(en, global);
  const existing = loadExisting(kn);
  const lines = Object.keys(english).map((k) => {
    const v = Object.prototype.hasOwnProperty.call(existing, k) ? existing[k] : (Array.isArray(english[k]) ? [] : '');
    return '    ' + JSON.stringify(k) + ': ' + JSON.stringify(v) + ',';
  });
  const body = `// Kannada (ಕನ್ನಡ) — NEEDS REVIEW by a native speaker before launch. Generated from ${en} by
// scripts/gen-kn-skeleton.mjs. Empty values ("" or []) fall back to English at runtime.
(function () {
  'use strict';
  const kn = {
${lines.join('\n')}
  };
  window.${global}.add('kn', kn);
})();
`;
  fs.writeFileSync(path.join(root, kn), body);
  const filled = Object.values(existing).filter((v) => v && v.length).length;
  console.log(`${kn}: ${Object.keys(english).length} keys (${filled} translated)`);
}
