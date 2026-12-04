// Adds Vercel Speed Insights to the public HTML pages at build time.
// The site is static HTML, so it uses the script tag instead of @vercel/speed-insights.
import fs from 'fs';
import path from 'path';

const MARKER = '/_vercel/speed-insights/script.js';

// beforeSend drops query strings and fragments, which can carry sign-in codes or tokens.
const SNIPPET = `<script>window.si=window.si||function(){(window.siq=window.siq||[]).push(arguments)};window.si('beforeSend',function(e){e.url=e.url.split(/[?#]/)[0];return e});</script>
<script defer src="${MARKER}"></script>
`;

function htmlFiles(dir, recursive) {
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      // The admin console is private and is not measured.
      return recursive && entry.name !== 'admin' ? htmlFiles(full, true) : [];
    }
    return entry.name.endsWith('.html') ? [full] : [];
  });
}

export function injectSpeedInsights(root) {
  const files = [
    ...htmlFiles(root, false),
    ...htmlFiles(path.join(root, 'guides'), true),
    ...htmlFiles(path.join(root, 'public'), true),
    ...htmlFiles(path.join(root, 'dist'), true),
  ];
  let count = 0;
  for (const file of files) {
    const html = fs.readFileSync(file, 'utf8');
    const headEnd = html.indexOf('</head>');
    if (headEnd === -1 || html.includes(MARKER)) continue;
    fs.writeFileSync(file, html.slice(0, headEnd) + SNIPPET + html.slice(headEnd));
    count += 1;
  }
  return count;
}
