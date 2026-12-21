import fs from 'fs';
import path from 'path';
import { execFileSync } from 'child_process';
import { injectSpeedInsights } from './inject-speed-insights.mjs';

const root = process.cwd();
const dist = path.join(root, 'dist');
const pub = path.join(root, 'public');

// Clean and recreate ONLY dist/ (DO NOT wipe public/ as it contains committed assets like admin)
if (fs.existsSync(dist)) {
  fs.rmSync(dist, { recursive: true, force: true });
}
fs.mkdirSync(dist, { recursive: true });
fs.mkdirSync(pub, { recursive: true });

const filesToCopy = [
  'index.html',
  'index.modular.html',
  'privacy.html',
  'terms.html',
  'driver-partner-terms.html',
  'driver-documents.html',
  'cookies.html',
  'delete-account.html',
  'drive.html',
  'app-auth.html',
  'contact.html',
  'logistics.html',
  'mart.html',
  'mart-policies.html',
  'favicon.ico',
  'favicon.png',
  'manifest.webmanifest',
  'sw.js',
  'robots.txt',
  'llms.txt',
];

const dirsToCopy = [
  'css',
  'fonts',
  'js',
  'icons',
];

// Copy files and dirs to dist and ensure public has them
for (const file of filesToCopy) {
  const src = path.join(root, file);
  if (fs.existsSync(src)) {
    fs.copyFileSync(src, path.join(dist, file));
    fs.copyFileSync(src, path.join(pub, file));
  }
}

for (const dir of dirsToCopy) {
  const src = path.join(root, dir);
  if (fs.existsSync(src)) {
    fs.cpSync(src, path.join(dist, dir), { recursive: true });
    fs.cpSync(src, path.join(pub, dir), { recursive: true });
  }
}

// Copy admin assets
const adminDistSrc = path.join(root, 'admin', 'dist');
const adminPubSrc = path.join(pub, 'admin');

// Git may contain admin/dist/index.html without its ignored build assets.
// Only replace public/admin when the built entry point's referenced assets exist.
const adminDistIndex = path.join(adminDistSrc, 'index.html');
const adminDistHtml = fs.existsSync(adminDistIndex)
  ? fs.readFileSync(adminDistIndex, 'utf8')
  : '';
const adminAssetRefs = [...adminDistHtml.matchAll(/(?:src|href)=["']\/admin\/([^"']+)["']/g)]
  .map((match) => path.join(adminDistSrc, match[1]));
const hasCompleteAdminDist = fs.existsSync(adminDistIndex)
  && adminAssetRefs.every((assetPath) => fs.existsSync(assetPath));

if (hasCompleteAdminDist) {
  if (fs.existsSync(adminPubSrc)) {
    fs.rmSync(adminPubSrc, { recursive: true, force: true });
  }
  fs.cpSync(adminDistSrc, path.join(dist, 'admin'), { recursive: true });
  fs.cpSync(adminDistSrc, adminPubSrc, { recursive: true });
} else if (fs.existsSync(adminPubSrc)) {
  // If admin/dist is gitignored or not present in CI, use committed public/admin
  fs.cpSync(adminPubSrc, path.join(dist, 'admin'), { recursive: true });
}

// Generate static SEO pages + authoritative sitemap.xml in root and dist/
let pyRan = false;
for (const pyBin of ['py', 'python', 'python3']) {
  try {
    execFileSync(pyBin, ['-m', 'backend.app.seo_pages'], { cwd: root, stdio: 'inherit' });
    pyRan = true;
    break;
  } catch (e) {}
}
if (!pyRan) {
  // Fallback if Python is absent in static build container: copy committed sitemap.xml and SEO routes
  for (const f of ['sitemap.xml', 'robots.txt']) {
    if (fs.existsSync(path.join(root, f))) {
      fs.copyFileSync(path.join(root, f), path.join(dist, f));
    }
  }
  for (const slug of ['diagnose', 'agrogpt', 'weather', 'mandi', 'plans', 'about', 'contact']) {
    fs.copyFileSync(path.join(root, 'index.html'), path.join(dist, `${slug}.html`));
  }
}

// Ensure Python ML runtime dependencies (numpy, onnxruntime) exist in ./_vendor for Vercel Serverless
if (process.platform === 'linux') {
  console.log('📦 Installing Python runtime dependencies into ./_vendor for Vercel Lambda...');
  const vendorDir = path.join(root, '_vendor');
  fs.mkdirSync(vendorDir, { recursive: true });
  for (const py of ['python3', 'python', 'pip3', 'pip']) {
    try {
      if (py.startsWith('python')) {
        execFileSync(py, ['-m', 'pip', 'install', '--target', vendorDir, '--no-warn-script-location', 'numpy>=1.26.0', 'onnxruntime>=1.18.0'], { cwd: root, stdio: 'inherit' });
      } else {
        execFileSync(py, ['install', '--target', vendorDir, '--no-warn-script-location', 'numpy>=1.26.0', 'onnxruntime>=1.18.0'], { cwd: root, stdio: 'inherit' });
      }
      console.log('✅ Successfully installed numpy & onnxruntime into ./_vendor');
      break;
    } catch (e) {
      console.warn(`pip install attempt with ${py} failed:`, e.message);
    }
  }
}

// Only on Vercel: the /_vercel/ script does not exist elsewhere, and local builds
// must not rewrite the committed HTML files.
if (process.env.VERCEL) {
  console.log(`✅ Added Speed Insights to ${injectSpeedInsights(root)} HTML pages.`);
}

console.log('✅ Prepared the public website and admin assets in ./dist.');
