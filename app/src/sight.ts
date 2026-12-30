// Whether somebody could see the page.

let turned = -Infinity; // when it last went out of sight or came back
let minimised = false; // said by the program's window: the page alone does not always notice
const away = (): boolean => document.hidden || minimised;
/** Everything that moves by itself stands still while nobody can see it (`.background` in app.css). */
const look = (): void => {
  const now = away();
  if (document.documentElement.classList.contains("background") === now) return;
  turned = Date.now();
  document.documentElement.classList.toggle("background", now);
};
export function followSight(): void {
  document.addEventListener("visibilitychange", look);
  addEventListener("bswat-seen", (e) => { minimised = !(e as CustomEvent<boolean>).detail; look(); });
  look();
}
/** Whether the page was out of sight at any moment since then. */
export const unseenSince = (at: number): boolean => away() || turned > at;
