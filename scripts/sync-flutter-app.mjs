// Copies the unchanged Agro AI app build (agro-ai-app/dist) into the Flutter app
// (flutter_app/assets/web). Run after building the app for production:
//   npm run mobile:build      (builds agro-ai-app/dist)
//   npm run flutter:sync      (this script)
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const src = path.join(root, 'agro-ai-app', 'dist');
const dest = path.join(root, 'flutter_app', 'assets', 'web');

if (!fs.existsSync(path.join(src, 'index.html'))) {
  console.error('agro-ai-app/dist/index.html not found. Run `npm run mobile:build` first.');
  process.exit(1);
}

// Guard against shipping a build that talks to the local backend (agro-ai-app/.env.local).
const bundled = fs.readdirSync(path.join(src, 'assets')).filter((f) => f.endsWith('.js'))
  .map((f) => fs.readFileSync(path.join(src, 'assets', f), 'utf8')).join('\n');
if (/https?:\/\/(localhost|127\.0\.0\.1):8000/.test(bundled) || !bundled.includes('https://www.agroai.live')) {
  console.error('The build points at a local development server. Rebuild with VITE_API_BASE_URL=https://www.agroai.live.');
  process.exit(1);
}

fs.rmSync(dest, { recursive: true, force: true });
fs.cpSync(src, dest, { recursive: true });

// Flutter only bundles asset folders that pubspec.yaml lists, one entry per directory.
const dirs = [];
(function walk(dir) {
  dirs.push(path.relative(path.join(root, 'flutter_app'), dir).split(path.sep).join('/') + '/');
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) if (e.isDirectory()) walk(path.join(dir, e.name));
})(dest);

const pubspecPath = path.join(root, 'flutter_app', 'pubspec.yaml');
let pubspec = fs.readFileSync(pubspecPath, 'utf8').replace(/\r\n/g, '\n');
const block = `  # BEGIN synced web app (scripts/sync-flutter-app.mjs)\n  assets:\n${dirs.map((d) => `    - ${d}`).join('\n')}\n  # END synced web app\n`;
pubspec = pubspec.replace(/  # BEGIN synced web app[\s\S]*?# END synced web app\n/, '');
pubspec = pubspec.replace(/(  uses-material-design: true\n)/, `$1\n${block}`);
fs.writeFileSync(pubspecPath, pubspec);

console.log(`Synced ${src} -> ${dest} (${dirs.length} folders)`);
