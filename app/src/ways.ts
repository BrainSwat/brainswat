// The ways through the window. App knows them; the sidebar, the menus of a small window and every page take them from here.
import { createContext, useContext } from "react";
import type { Notices } from "./Notices";
import type { Tab } from "./tabs";
import type { Update } from "./Update";

export interface Ways {
  projects: { id: string; name: string; waits: number; /** In another window. */ open: boolean }[]; /** The project of this window. */ here: string | null;
  /** In this window, or over to the one that has it; the open one comes to the front. */ choose: (id: string) => void; /** Which ones are open in other windows. */ look: () => void;
  /** Opens it in a window of its own; not there on a phone and in a small window. */ apart?: (id: string) => void;
  /** Asks where the code is. */ openProject: () => void; /** After one was made: goes there, and its team is set up. */ made: (id: string, /** Opened there. */ talk?: string) => Promise<void>; /** The settings of one of the projects, on its card. */ settingsOf: (id: string) => void;
  /** What stands in front in the middle. */ at: Tab["kind"];
  toProjects: () => void; computers: () => void; connections: (part?: "tailscale") => void; settings: () => void;
  /** These need a project. */ search?: () => void; files?: () => void; memory?: { open: () => void; /** Suggestions that wait for an answer. */ asks: number }; skills?: () => void;
  online: number; report: () => void; /** Only in the Windows application. */ notices?: Notices; /** While there is a newer version. */ update?: Update;
}
export const WaysOut = createContext<Ways | null>(null);
export const useWays = (): Ways => useContext(WaysOut)!;
