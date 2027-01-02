import {
  Blocks,
  BookOpen,
  Compass,
  Folder,
  GitFork,
  History,
  House,
  MessageSquare,
  Settings,
  type LucideIcon,
} from "lucide-react";

export type Page =
  | "command"
  | "chat"
  | "strengths"
  | "sessions"
  | "projects"
  | "repository"
  | "teams"
  | "agents"
  | "roles"
  | "skills"
  | "knowledge"
  | "models"
  | "providers"
  | "usage"
  | "guide";

export const labels: Record<Page, string> = {
  command: "Home",
  chat: "Chat",
  strengths: "Strengths",
  sessions: "Runs",
  projects: "Projects",
  repository: "Repository",
  teams: "Teams",
  agents: "Agents",
  roles: "Roles",
  skills: "Skills",
  knowledge: "Knowledge",
  models: "Models",
  providers: "Providers",
  usage: "Usage",
  guide: "Guide",
};

/** Sidebar sections. A section with several pages shows them as sub-navigation. */
export const sections: { label: string; icon: LucideIcon; pages: Page[] }[] = [
  { label: "Home", icon: House, pages: ["command"] },
  { label: "Chat", icon: MessageSquare, pages: ["chat"] },
  { label: "Strengths", icon: Compass, pages: ["strengths"] },
  { label: "Runs", icon: History, pages: ["sessions"] },
  { label: "Projects", icon: Folder, pages: ["projects"] },
  { label: "Repository", icon: GitFork, pages: ["repository"] },
  {
    label: "Library",
    icon: Blocks,
    pages: ["teams", "agents", "roles", "skills", "knowledge", "models"],
  },
  { label: "Settings", icon: Settings, pages: ["providers", "usage"] },
  { label: "Guide", icon: BookOpen, pages: ["guide"] },
];

export const sectionOf = (page: Page) =>
  sections.find((section) => section.pages.includes(page)) ?? sections[0];
