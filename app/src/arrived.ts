// Folders that come from the desktop: dropped on the application's window, or opened from the file manager's menu. No React here.
import { T } from "./i18n";

declare global { interface Window { bswatArrived?: string[][] } }

/** The window program (`desktop/`) adds the paths to `window.bswatArrived`, then sends this event; it can do no more in the page. */
export const ARRIVED = "bswat-arrived";

/** What arrived last and was not taken yet, once. */
export function takeArrived(from: { bswatArrived?: string[][] } = window): string[] | null {
  const paths = from.bswatArrived?.at(-1);
  from.bswatArrived = [];
  return paths?.length ? paths : null;
}
export const hasArrived = (): boolean => Boolean(window.bswatArrived?.length);

/** What the server says is meant. Nothing has been opened. */
export interface Arrived { folders: string[]; file: string | null }

/** Said when it was a file that arrived. */
export const fileNote = (file: string): string => T(`${file} 是一个文件，加上的是它所在的文件夹。想给规划者看的话，在对话框里点回形针，或者直接粘贴。`, `${file} is a file. The folder it lies in was added. To show the file to the orchestrator, use the paper clip in the message box, or paste it there.`);
