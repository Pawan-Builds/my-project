import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const dashboardRoot = path.resolve(scriptDir, "..");
const appRoot = path.join(dashboardRoot, "app");
const scanRoots = [appRoot, path.join(dashboardRoot, "components"), path.join(dashboardRoot, "lib")];
const failures = [];
const sourceFiles = [];

function walk(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) walk(full);
    else if (/\.(tsx?|jsx?)$/.test(entry.name)) sourceFiles.push(full);
  }
}
for (const root of scanRoots) if (fs.existsSync(root)) walk(root);

function pageForRoute(route) {
  const clean = route.split(/[?#]/, 1)[0].replace(/\/$/, "") || "/";
  const relative = clean === "/" ? "page.tsx" : `${clean.slice(1)}/page.tsx`;
  return path.join(appRoot, relative);
}

const checkedRoutes = new Set();
function checkRoute(route, source) {
  if (!route.startsWith("/") || route.startsWith("//")) return;
  const clean = route.split(/[?#]/, 1)[0] || "/";
  if (checkedRoutes.has(clean)) return;
  checkedRoutes.add(clean);
  const target = pageForRoute(route);
  if (!fs.existsSync(target)) failures.push(`${source}: ${route} has no App Router page (${path.relative(dashboardRoot, target)})`);
}

for (const file of sourceFiles) {
  const text = fs.readFileSync(file, "utf8");
  const relativeFile = path.relative(dashboardRoot, file);

  // Check relative imports, catching route-level imports that fail compilation.
  for (const match of text.matchAll(/from\s+["'](\.{1,2}\/[^"']+)["']/g)) {
    const specifier = match[1];
    const base = path.resolve(path.dirname(file), specifier);
    const candidates = [base, ...[".ts", ".tsx", ".js", ".jsx", ".json"].map((ext) => `${base}${ext}`), path.join(base, "index.ts"), path.join(base, "index.tsx")];
    if (!candidates.some((candidate) => fs.existsSync(candidate))) {
      failures.push(`${relativeFile}: unresolved relative import ${specifier}`);
    }
  }

  // Static internal destinations used by Link, anchors and the navigation registry.
  for (const match of text.matchAll(/(?:href\s*=\s*|href\s*:\s*)["'](\/(?:[^"']*))["']/g)) {
    const destination = match[1];
    checkRoute(destination, relativeFile);
    const hash = destination.includes("#") ? destination.split("#", 2)[1] : "";
    if (hash && destination.startsWith("/#")) {
      const rootPage = fs.readFileSync(path.join(appRoot, "page.tsx"), "utf8");
      if (!new RegExp(`\\bid\\s*=\\s*["']${hash.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}["']`).test(rootPage)) {
        failures.push(`${relativeFile}: public anchor #${hash} is missing from app/page.tsx`);
      }
    }
  }

  // Same-page fragment links must point to an id in the same source file.
  const idsInFile = new Set([...text.matchAll(/\bid\s*=\s*["']([^"']+)["']/g)].map((match) => match[1]));
  for (const match of text.matchAll(/href\s*=\s*["']#([^"']+)["']/g)) {
    if (!idsInFile.has(match[1])) failures.push(`${relativeFile}: fragment #${match[1]} has no matching id in this page`);
  }

  // Direct client-side redirect destinations must resolve as well.
  for (const match of text.matchAll(/redirect\(\s*["'](\/[^"']+)["']\s*\)/g)) {
    checkRoute(match[1], relativeFile);
  }

  // Console URLs must use Next Link rather than raw anchors, so client routing and
  // route transitions are handled consistently.
  if (/<a\b[^>]*\bhref\s*=\s*["']\/console\//s.test(text)) {
    failures.push(`${relativeFile}: use next/link for internal /console navigation instead of a raw <a> element`);
  }
}

// Check every page in the canonical registry has a real route file, including group pages.
const registry = fs.readFileSync(path.join(dashboardRoot, "lib", "console-navigation.ts"), "utf8");
for (const match of registry.matchAll(/href:\s*["'](\/console\/[^"']+)["']/g)) {
  checkRoute(match[1], "lib/console-navigation.ts");
}

if (failures.length) {
  console.error(`Dashboard route validation failed (${failures.length} issue(s)):`);
  for (const failure of failures) console.error(` - ${failure}`);
  process.exit(1);
}
console.log(`Dashboard route validation passed: ${checkedRoutes.size} internal destinations checked; ${sourceFiles.length} source files scanned.`);
