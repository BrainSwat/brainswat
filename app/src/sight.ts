// Whether somebody could see the page.

let turned = -Infinity; // when it last went out of sight or came back
export const followSight = (): void => document.addEventListener("visibilitychange", () => { turned = Date.now(); });
/** Whether the page was out of sight at any moment since then. */
export const unseenSince = (at: number): boolean => document.hidden || turned > at;
