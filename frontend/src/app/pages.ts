import {
  Blocks,
  Folder,
  History,
  House,
  Settings,
  type LucideIcon,
} from "lucide-react";

export type Page =
  | "command"
  | "sessions"
  | "projects"
  | "teams"
  | "agents"
  | "roles"
  | "skills"
  | "knowledge"
  | "models"
  | "providers"
  | "usage";

export const labels: Record<Page, string> = {
  command: "Home",
  sessions: "Runs",
  projects: "Projects",
  teams: "Teams",
  agents: "Agents",
  roles: "Roles",
  skills: "Skills",
  knowledge: "Knowledge",
  models: "Models",
  providers: "Providers",
  usage: "Usage",
};

/** Sidebar sections. A section with several pages shows them as sub-navigation. */
export const sections: { label: string; icon: LucideIcon; pages: Page[] }[] = [
  { label: "Home", icon: House, pages: ["command"] },
  { label: "Runs", icon: History, pages: ["sessions"] },
  { label: "Projects", icon: Folder, pages: ["projects"] },
  {
    label: "Library",
    icon: Blocks,
    pages: ["teams", "agents", "roles", "skills", "knowledge", "models"],
  },
  { label: "Settings", icon: Settings, pages: ["providers", "usage"] },
];

export const sectionOf = (page: Page) =>
  sections.find((section) => section.pages.includes(page)) ?? sections[0];
