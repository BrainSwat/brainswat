// The address that opens a filled-in problem report on GitHub (the form is .github/ISSUE_TEMPLATE/bug.yml).
import { SHELL } from "./frame";
import { T } from "./i18n";

/** Signed out, GitHub answers a report of about 6,400 characters and fails at 6,900 (tried on 2026-12-27). The window
    program hands an address to Windows, which takes 2,081. */
export const LONGEST = SHELL === "windows" ? 2000 : 6000;

/** What does not fit is left out, from the end of the facts first; the person's own words are never cut: when they are too
    long by themselves, the form says where they go. `whole`: everything is in it; else the person has to paste the text. */
export function issueUrl(form: string, { words, facts, version, system }: { words: string; facts: string; version: string; system: string }, longest = LONGEST): { url: string; whole: boolean } {
  const url = (what: string, files: string) => `${form}?${new URLSearchParams({ template: "bug.yml", what, version, system, ...(files && { files }) })}`;
  const all = url(words, facts);
  if (all.length <= longest) return { url: all, whole: true };
  const lines = facts.split("\n");
  while (lines.pop() !== undefined) {
    const some = url(words, lines.length ? `${lines.join("\n")}\n…` : "");
    if (some.length <= longest) return { url: some, whole: false };
  }
  return { url: url(T("（太长了，放不进链接。已经复制好，粘贴到这里。）", "(Too long for the link. It is copied: paste it here.)"), ""), whole: false };
}
