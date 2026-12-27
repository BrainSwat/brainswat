import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { Line } from "./ui";

vi.hoisted(() => { Object.assign(globalThis, { localStorage: { getItem: () => "en", setItem: () => undefined }, navigator: { language: "en", userAgent: "", platform: "" } }); });
const draw = (text: string) => renderToStaticMarkup(createElement(Line, { text }));

it("shows a name in backquotes as code and reads nothing else as Markdown or HTML", () => {
  expect(draw("Accept `BATCH = 8` in **batch.py**? <b>1</b>")).toBe("Accept <code>BATCH = 8</code> in **batch.py**? &lt;b&gt;1&lt;/b&gt;");
  expect(draw("one ` alone")).toBe("one ` alone");
});
