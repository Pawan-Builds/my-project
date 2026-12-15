import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const dashboardRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const failures = [];
const required = [
  ["app/page.tsx", "href=\"#delivery-workflow\"", "Homepage delivery workflow link must resolve."],
  ["app/page.tsx", "href=\"/capabilities\"", "Homepage must expose the public capability matrix."],
  ["app/console/settings/page.tsx", "Save workspace profile", "Workspace profile editing must be present."],
  ["app/console/agents/page.tsx", "Manage discovery agents and inventory", "Agents page must link to the real customer-side discovery workflow."],
  ["app/console/clusters/page.tsx", 'redirect("/console/infrastructure")', "Clusters must route to the live infrastructure inventory instead of a static placeholder."],
  ["app/console/infrastructure/page.tsx", "Create discovery agent", "Infrastructure page must expose the real customer-side discovery enrollment workflow."],
  ["app/console/infrastructure/page.tsx", "/infrastructure/inventory", "Infrastructure page must read inventory from the infrastructure API."],
];
for (const [relative, needle, message] of required) {
  const file = path.join(dashboardRoot, relative);
  if (!fs.existsSync(file) || !fs.readFileSync(file, "utf8").includes(needle)) failures.push(`${relative}: ${message}`);
}
const settings = fs.readFileSync(path.join(dashboardRoot, "app/console/settings/page.tsx"), "utf8");
if (!settings.includes("SAML federation") || !settings.includes("No SCIM endpoint")) failures.push("Settings must state unsupported identity integrations accurately.");
const pipelines = fs.readFileSync(path.join(dashboardRoot, "app/console/pipelines/page.tsx"), "utf8");
if (!pipelines.includes("SIMULATED") || !pipelines.includes("BuildKit")) failures.push("Pipeline page must clearly distinguish simulation from real BuildKit builds.");
const shell = fs.readFileSync(path.join(dashboardRoot, "components/console-shell.tsx"), "utf8");
if (!shell.includes('["/console/agents", "infrastructure_discovery"]')) failures.push("Discovery agent route must be gated by infrastructure_discovery, not the AI feature flag.");
const deployments = fs.readFileSync(path.join(dashboardRoot, "app/console/deployments/page.tsx"), "utf8");
if (!deployments.includes("Do not use localhost for customer-side agents")) failures.push("Deployment agent enrollment must warn against unreachable localhost control-plane URLs.");
const pricing = fs.readFileSync(path.join(dashboardRoot, "app/pricing/page.tsx"), "utf8");
for (const needle of ["Billed yearly", "Billed monthly", "save 23.08% yearly", "Best value · Recommended", "Razorpay", "NEFT / RTGS", "yearly_gst_amount_paise", "monthly_gst_amount_paise", "Cancel unpaid transfer order"]) {
  if (!pricing.includes(needle)) failures.push(`Pricing page is missing required commercial billing behavior: ${needle}`);
}
if (/stripe\.com|Stripe Checkout|Start 14-day free trial/i.test(pricing)) failures.push("Pricing page must use Razorpay and NEFT/RTGS, not the retired Stripe or trial checkout copy.");
const agents = fs.readFileSync(path.join(dashboardRoot, "app/console/agents/page.tsx"), "utf8");
if (!agents.includes("Autonomous AI runtime not shipped") || !agents.includes("Not shipped")) failures.push("Agents page must clearly distinguish unavailable autonomous AI/MCP features from live discovery workflows.");
const clusters = fs.readFileSync(path.join(dashboardRoot, "app/console/clusters/page.tsx"), "utf8");
if (/Read-only inventory not yet available|Connector APIs not enabled|status: "Planned"/.test(clusters)) failures.push("Clusters route must not contain the retired static/planned inventory mock.");
for (const relative of ["app/page.tsx", "app/console/settings/page.tsx"]) {
  const content = fs.readFileSync(path.join(dashboardRoot, relative), "utf8");
  if (/\bcoming soon\b|\bunder development\b|\bplanned feature\b/i.test(content)) failures.push(`${relative}: remove placeholder status copy from a primary product surface.`);
}
if (failures.length) { console.error(failures.join("\n")); process.exit(1); }
console.log("Product surface validation passed: workspace settings, discovery, inventory, capabilities, four-plan INR pricing, GST breakdown and Razorpay/NEFT billing copy checked.");
