import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const pagePath = path.join(root, "app/console/onboarding/page.tsx");
const navigationPath = path.join(root, "lib/console-navigation.ts");
const page = fs.readFileSync(pagePath, "utf8");
const navigation = fs.readFileSync(navigationPath, "utf8");
const required = [
  ["/v1/organizations/${org}/usage", "billing entitlement must be read from the entitlements API"],
  ["/v1/organizations/${org}/provisioning/targets", "cloud target status must come from provisioning API"],
  ["/v1/organizations/${org}/provisioning/stacks", "deployed stack status must come from provisioning API"],
  ["/v1/organizations/${org}/github/installations", "GitHub installation status must come from GitHub integration API"],
  ["/v1/organizations/${org}/github/repositories", "repository selection must come from GitHub integration API"],
  ["/v1/organizations/${org}/pipelines/configs", "pipeline configuration must come from pipeline API"],
  ["/v1/organizations/${org}/pipeline-runs?limit=10", "pipeline run status must come from pipeline API"],
  ["/v1/organizations/${org}/infrastructure/inventory?limit=100", "inventory status must come from infrastructure API"],
  ["/v1/finops/overview?org_id=${org}", "FinOps spend coverage must come from the FinOps API"],
  ["/v1/finops/budgets?org_id=${org}", "FinOps budgets must come from the FinOps API"],
  ["/v1/organizations/${org}/governance/compliance/posture", "compliance posture must come from provisioning API"],
  ["/v1/organizations/${org}/provisioning/audit/integrity?limit=10000", "audit-chain integrity must come from provisioning API"],
  ["cache: \"no-store\"", "readiness checks must not use cached authorization or service responses"],
  ["read_only_live_api_checks", "downloaded report must declare read-only provenance"],
  ["not a certification", "the page must not imply readiness is a certification"],
  ["requestGeneration", "stale responses from a previous workspace must never overwrite the active workspace report"],
  ["window.setTimeout(() => window.URL.revokeObjectURL(url), 1000)", "download object URL must remain valid long enough for the browser to start the file download"],
];
const failures = [];
for (const [needle, message] of required) if (!page.includes(needle)) failures.push(message);
if (!navigation.includes('/console/onboarding')) failures.push("launch readiness must be present in canonical console navigation");
if (/method\s*:\s*["'](?:POST|PUT|PATCH|DELETE)["']/i.test(page)) failures.push("launch readiness must remain read-only");
if (/status\s*:\s*["']ready["'][^\n]*mock|mock[^\n]*status\s*:\s*["']ready["']/i.test(page)) failures.push("launch readiness must not fabricate success statuses");
if (failures.length) {
  console.error(`Customer onboarding validation failed (${failures.length} issue(s)):`);
  for (const failure of failures) console.error(` - ${failure}`);
  process.exit(1);
}
console.log(`Customer onboarding validation passed: ${required.length} live API, authorization, read-only and truthfulness contracts checked.`);
