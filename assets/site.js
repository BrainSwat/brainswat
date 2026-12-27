// Three small things: the theme, copying a command, and the story and the recording that play once they are in view.
(() => {
  const root = document.documentElement, KEY = "bswat-site-theme";
  document.getElementById("theme")?.addEventListener("click", () => {
    const now = root.dataset.theme ?? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"), next = now === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try { localStorage.setItem(KEY, next); } catch { /* private window: it holds until the page is left */ }
    films();
  });
  const top = document.querySelector(".top"), stuck = () => top.classList.toggle("stuck", scrollY > 8);
  addEventListener("scroll", stuck, { passive: true }); stuck();
  for (const b of document.querySelectorAll(".copy")) b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); } catch { const r = document.createRange(); r.selectNodeContents(b.previousElementSibling); getSelection().removeAllRanges(); getSelection().addRange(r); return; }
    b.classList.add("done"); setTimeout(() => b.classList.remove("done"), 1400);
  });
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const videos = [...document.querySelectorAll("video")];
  function films() { for (const v of videos) { const seen = v.dataset.seen === "1" && getComputedStyle(v).display !== "none"; if (seen && !calm) v.play().catch(() => undefined); else v.pause(); } }
  for (const v of videos) { if (calm) v.controls = true; new IntersectionObserver(([e]) => { v.dataset.seen = e.isIntersecting ? "1" : ""; films(); }, { threshold: .15 }).observe(v); }
  if (videos.length) new IntersectionObserver(films).observe(videos[0].parentElement);
  // each step of the story shows when its card is reached
  const stage = document.querySelector(".stage");
  if (stage && !calm) {
    const steps = [...stage.querySelectorAll("[class*=' s']")].map((el) => [el, Number(/\bs(\d)\b/.exec(el.getAttribute("class"))?.[1])]).filter(([, n]) => !Number.isNaN(n));
    const wide = matchMedia("(min-width: 1181px)").matches, spots = steps.filter(([el]) => el instanceof HTMLElement);
    let shown = -1;
    const upTo = (n) => { for (let k = shown + 1; k <= n; k++) for (const [el, s] of steps) if (s === k) setTimeout(() => el.classList.add("on"), (k - shown - 1) * 260); shown = Math.max(shown, n); };
    const seen = new IntersectionObserver((all) => { for (const e of all) if (e.isIntersecting) upTo(spots.find(([el]) => el === e.target)[1]); }, { rootMargin: wide ? "0px 0px -28% 0px" : "0px 0px -8% 0px" });
    for (const [el] of spots) seen.observe(el);
  }
})();
