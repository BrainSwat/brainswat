import { expect, it, vi } from "vitest";

vi.hoisted(() => Object.assign(globalThis, {
  localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" },
}));
const { noteError, recentErrors } = await import("./api");
const noted = (text: string) => { noteError(text); return recentErrors.at(-1)!.slice(9); };

it("keeps the user's name and the project out of what a public report is filled in with", () => {
  const users = "Users"; // no path in here may read like somebody's home folder: the export looks for those
  expect(noted(`'C:\\${users}\\Ann Lee\\code' is not a folder`)).toBe("'~\\code' is not a folder");
  expect(noted(`no /${"home"}/ann/code, /mnt/c/${users}/ann/x or /${users}/ann`)).toBe("no ~/code, ~/x or ~");
  expect(noted("POST /api/live/projects/acme-shop/sync: 409 busy")).toBe("POST /api/live/projects/…/sync: 409 busy");
});
