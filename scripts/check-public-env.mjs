#!/usr/bin/env node
// Fails the build if a browser-exposed env var (VITE_* / NEXT_PUBLIC_*) looks like a server secret.
// Only the Supabase URL and the publishable/anon key may reach browser code.
// Scans variable NAMES only — never prints values.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const FORBIDDEN = /(SECRET|SERVICE|PRIVATE|TOKEN|PASSWORD)/;
const PUBLIC_PREFIX = /\b((?:VITE|NEXT_PUBLIC)_[A-Z0-9_]+)\b/g;
const SKIP_DIRS = new Set(["node_modules", "dist", ".git", "build", "android", "ios", "releases", "public"]);
const EXTS = new Set([".ts", ".tsx", ".js", ".jsx", ".mjs", ".html", ".example", ".json"]);

const offenders = new Map();
function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      if (!SKIP_DIRS.has(entry.name) && !entry.name.startsWith(".")) walk(path.join(dir, entry.name));
      continue;
    }
    const full = path.join(dir, entry.name);
    if (!EXTS.has(path.extname(entry.name)) && !entry.name.endsWith(".env.example")) continue;
    if (full.endsWith(path.join("scripts", "check-public-env.mjs"))) continue;
    const text = fs.readFileSync(full, "utf8");
    for (const m of text.matchAll(PUBLIC_PREFIX)) {
      if (FORBIDDEN.test(m[1])) {
        const rel = path.relative(root, full);
        if (!offenders.has(m[1])) offenders.set(m[1], new Set());
        offenders.get(m[1]).add(rel);
      }
    }
  }
}
for (const sub of ["agro-ai-app", "admin", "src", "js"]) {
  const p = path.join(root, sub);
  if (fs.existsSync(p)) walk(p);
}

if (offenders.size) {
  console.error("Browser-exposed env vars must not hold server secrets:");
  for (const [name, files] of offenders) console.error(`  ${name}  (in ${[...files].join(", ")})`);
  process.exit(1);
}
console.log("check-public-env: OK (no secret-like VITE_/NEXT_PUBLIC_ variable names)");
