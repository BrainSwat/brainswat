import { expect, it, vi } from "vitest";

vi.hoisted(() => Object.assign(globalThis, {
  localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" }, document: { documentElement: { dataset: {} } },
}));
const { byHand } = await import("./Update");
const steps = { command: "GET IT", restart: null, service: false };
const order = (list: ReturnType<typeof byHand>) => list.map((step) => step.command ?? step.text);

it("on Linux, macOS and WSL the running server is restarted after the command", () => {
  expect(order(byHand({ ...steps, system: "unix", service: true, restart: "bswat service restart --name two" }))).toEqual(["GET IT", "bswat service restart --name two"]);
  const [first, then] = byHand({ ...steps, system: "wsl" });
  expect([first!.command, first!.text]).toEqual(["GET IT", "Open a WSL terminal and run:"]);
  expect(then).toEqual({ text: "Press Ctrl+C in the terminal BrainSwat runs in. Start BrainSwat again with the command you used before." });
});

it("on Windows a server in a window is stopped first, since the script refuses while it runs; the service is left to the script", () => {
  expect(byHand({ ...steps, system: "windows" }).map((step) => step.command)).toEqual([undefined, "GET IT", undefined]);
  expect(order(byHand({ ...steps, system: "windows", service: true }))).toEqual(["GET IT", "That is all: BrainSwat in the background stops and starts again by itself."]);
});
