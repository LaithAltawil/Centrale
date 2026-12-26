import type { Entry, Registry } from "../../api/types";

export const defaults = {
  models: { provider: "", model: "", skills: [], enabled: true },
  roles: {
    department: "Engineering",
    description: "",
    responsibilities: "",
    limitations: "",
    outputs: "",
    criteria: "",
    instructions: "",
    skills: [],
    enabled: true,
  },
  agents: {
    model: "",
    role: "",
    instructions: "",
    skills: [],
    reasoning: "",
    limit: 60000,
    timeout: 600,
    concurrency: 1,
    retries: 0,
    enabled: true,
  },
  teams: {
    members: [],
    reviewer: "",
    skills: [],
    budget: 300000,
    enabled: true,
  },
  skills: {
    instructions: "",
    global: false,
    mode: "on-demand",
    keywords: [],
    project: "",
    provider: "",
    dependencies: [],
    conflicts: [],
  },
  knowledge: { instructions: "" },
};
export const labels: Record<string, string> = {
  limit: "Token limit",
  timeout: "Timeout (seconds)",
  budget: "Token budget",
  global: "Apply to every run",
  instructions: "Instructions",
  dependencies: "Required skills",
  conflicts: "Conflicting skills",
  criteria: "Review criteria",
  outputs: "Expected outputs",
  enabled: "Enabled",
};
export const departments = [
  "Delivery",
  "Engineering",
  "Data",
  "Security",
  "Operations",
  "Documentation",
  "Product",
  "Quality",
  "Research",
  "General",
];
export function departmentFor(item: Entry) {
  if (item.department) return String(item.department);
  const name = item.name.toLowerCase();
  if (/orchestrat|manager|architect/.test(name)) return "Leadership";
  if (/security|review|test/.test(name)) return "Quality & security";
  if (/data|research|machine learning|analyst/.test(name))
    return "Data & research";
  if (/devops|release/.test(name)) return "Operations";
  if (/writer|document/.test(name)) return "Documentation";
  if (/develop|engineer|frontend|backend/.test(name)) return "Engineering";
  return "General";
}
export const relation: Record<string, keyof Registry> = {
  provider: "providers",
  project: "projects",
  role: "roles",
  members: "agents",
  reviewer: "agents",
  skills: "skills",
  dependencies: "skills",
  conflicts: "skills",
};
