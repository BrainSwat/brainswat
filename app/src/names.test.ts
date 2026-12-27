/// <reference types="vite/client" />
import { expect, it } from "vitest";

// macOS and Windows do not tell `Questions` from `questions`, so an import would find the wrong one and the page would not compile there.
it("no two modules have names that differ only in case", () => {
  const files = Object.keys(import.meta.glob("./**/*.{ts,tsx}")), name = (file: string) => file.replace(/\.tsx?$/, "").toLowerCase();
  expect(files.length).toBeGreaterThan(20);
  expect(files.filter((file) => files.some((other) => other !== file && name(other) === name(file)))).toEqual([]);
});
