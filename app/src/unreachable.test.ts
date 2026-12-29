import { expect, it } from "vitest";

it("says that a refused connection is most often the proxy, and nothing for other words", async () => {
  Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" } });
  const { unreachable } = await import("./unreachable");
  const said = (n: number) => unreachable(`Reconnecting... 5/5 (stream disconnected before completion: No connection could be made because the target machine actively refused it. (os error ${n}))`);
  expect([10061, 111, 61].map((n) => said(n).includes("proxy"))).toEqual([true, true, true]);
  expect([said(10054), unreachable("npm test: connect ECONNREFUSED"), unreachable(null)]).toEqual(["", "", ""]);
});
