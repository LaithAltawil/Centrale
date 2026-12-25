import {
  MessageSquare,
  History,
  Cpu,
  Users,
  UserRound,
  Cable,
  BookOpen,
  Layers,
  Blocks,
  ChartColumn,
  Folder,
} from "lucide-react";

export const pages = {
  command: MessageSquare,
  projects: Folder,
  sessions: History,
  usage: ChartColumn,
  agents: UserRound,
  teams: Users,
  skills: Blocks,
  roles: Layers,
  models: Cpu,
  knowledge: BookOpen,
  providers: Cable,
};
export type Page = keyof typeof pages;
