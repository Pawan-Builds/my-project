export type ConsoleNavigationItem = {
  href: string;
  label: string;
  description: string;
  external?: boolean;
};

export type ConsoleNavigationGroup = {
  id: "workspace" | "build" | "operate" | "manage";
  href: string;
  label: string;
  icon: string;
  description: string;
  items: ConsoleNavigationItem[];
};

/**
 * Canonical console navigation registry.
 * Every /console URL in this registry is backed by an App Router page.
 * Group URLs are real landing pages, not dropdown-only labels.
 */
export const consoleNavigationGroups: ConsoleNavigationGroup[] = [
  {
    id: "workspace",
    href: "/console/workspace",
    label: "Workspace",
    icon: "◫",
    description: "Your organization, projects, environments and workspace activity.",
    items: [
      { href: "/console/overview", label: "Overview", description: "Workspace activity, projects and setup checklist." },
      { href: "/console/onboarding", label: "Launch readiness", description: "Verify live billing, cloud, delivery, FinOps, governance and audit checks before a customer pilot." },
      { href: "/console/clusters", label: "Clusters & environments", description: "Open live cloud connections, customer-side agents and discovered inventory." },
      { href: "/capabilities", label: "Platform capabilities", description: "See what is available, limited, configuration-dependent or not shipped." },
    ],
  },
  {
    id: "build",
    href: "/console/build",
    label: "Build",
    icon: "⌘",
    description: "Design architectures, connect source repositories and configure delivery pipelines.",
    items: [
      { href: "/console/architectures", label: "Architecture Studio", description: "Create and compare cloud architecture designs." },
      { href: "/#catalogue", label: "Public architecture catalogue", description: "Browse architecture patterns and starter templates.", external: true },
      { href: "/#advisor", label: "Architecture Advisor", description: "Describe an application and receive architecture guidance.", external: true },
      { href: "/console/integrations", label: "Integrations", description: "Connect GitHub and select repositories." },
      { href: "/console/pipelines", label: "Pipelines", description: "Configure and run application delivery pipelines." },
    ],
  },
  {
    id: "operate",
    href: "/console/operate",
    label: "Operate",
    icon: "☁",
    description: "Provision, deploy, observe, govern and optimize customer-owned cloud infrastructure.",
    items: [
      { href: "/console/deployments", label: "Deployments", description: "Review application deployment history and status." },
      { href: "/console/infrastructure", label: "Infrastructure", description: "Connect cloud accounts, discover resources and plan adoption." },
      { href: "/console/provisioning", label: "Provisioning", description: "Plan and manage approved infrastructure operations." },
      { href: "/console/governance", label: "Governance & drift", description: "Assess infrastructure drift and remediation proposals." },
      { href: "/console/compliance", label: "Compliance posture", description: "Review continuous compliance assessments and findings." },
      { href: "/console/finops", label: "FinOps & budgets", description: "Review cloud spend, budgets and optimization signals." },
      { href: "/console/agents", label: "Discovery agents", description: "Enroll and manage customer-side read-only inventory agents." },
    ],
  },
  {
    id: "manage",
    href: "/console/manage",
    label: "Manage",
    icon: "≡",
    description: "Manage security history, usage, entitlements and organization preferences.",
    items: [
      { href: "/console/audit-logs", label: "Audit logs", description: "Search audit history and export verifiable evidence." },
      { href: "/console/billing", label: "Usage & billing", description: "Review usage meters, plan entitlements and advisory quotas." },
      { href: "/console/settings", label: "Settings", description: "Manage account and workspace configuration." },
      { href: "/console/diagnostics", label: "Diagnostics & testing", description: "Test dashboard inputs and check readiness of all nine platform APIs." },
    ],
  },
];

export function isConsolePathActive(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function getConsoleNavigationGroup(id: string): ConsoleNavigationGroup | undefined {
  return consoleNavigationGroups.find((group) => group.id === id);
}
