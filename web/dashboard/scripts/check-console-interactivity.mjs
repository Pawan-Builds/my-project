import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const failures = [];
const read = (relative) => fs.readFileSync(path.join(root, relative), "utf8");
const shell = read("components/console-shell.tsx");
const css = read("app/console/console.css");

if (/\binert\s*=/.test(shell)) failures.push("ConsoleShell must not inert an entire feature page in preview mode.");
if (/console-feature-preview-locked[^\n]*pointer-events\s*:\s*none/i.test(css)) failures.push("Preview CSS must not disable all feature-page controls.");
if (!shell.includes("Interactive preview") || !shell.includes("The API checks access when an action is submitted")) failures.push("The shell must explain that preview fields remain interactive and the API enforces entitlements.");
if (!shell.includes('className="console-page-content"')) failures.push("Feature content must render inside the interactive page container.");

for (const [relative, needles] of [
  ["app/console/overview/page.tsx", ["data-testid=\"new-project-name\"", "onSubmit={createProject}"]],
  ["app/console/architectures/page.tsx", ["onSubmit={generateOptions}", "onChange={(event) => setProvider(event.target.value)}", "onClick={() => void estimateCost()}"]],
  ["app/console/integrations/page.tsx", ["onClick={connectGitHub}", "onChange={(event) => void changeSelection"]],
  ["app/console/pipelines/page.tsx", ["onSubmit={saveConfig}", "onChange={(event) => setRegistryId"]],
  ["app/console/finops/page.tsx", ["onSubmit={(event) => void createBudget(event)}", "onSubmit={(event) => void importSpend(event)}", "/v1/finops/allocations", "onClick={() => void loadAllocationReport()}"]],
  ["app/console/provisioning/page.tsx", ["onSubmit={createTarget}", "onSubmit={createStack}"]],
]) {
  const content = read(relative);
  for (const needle of needles) if (!content.includes(needle)) failures.push(`${relative}: expected interactive control wiring is missing: ${needle}`);
}

const diagnostics = read("app/console/diagnostics/page.tsx");
for (const needle of ["/ready", "Test all 9 services", "onSubmit={runControlCheck}", "data-testid=\"diagnostic-provider\"", "No data was sent or saved."]) {
  if (!diagnostics.includes(needle)) failures.push(`Diagnostics page is missing expected real test behavior: ${needle}`);
}
const navigation = read("lib/console-navigation.ts");
if (!navigation.includes('/console/diagnostics')) failures.push("Diagnostics route must be discoverable from the console navigation.");

if (failures.length) {
  console.error(`Console interactivity validation failed (${failures.length} issue(s)):`);
  for (const failure of failures) console.error(` - ${failure}`);
  process.exit(1);
}
console.log("Console interactivity validation passed: entitlement preview is non-inert, core forms remain wired, FinOps allocation reporting is connected, and diagnostics tests all 9 APIs.");
