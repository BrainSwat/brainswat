/** Calls `run` soon after it is asked for, however many ask meanwhile, one at a time and at most once in `gap` ms. A steady
 *  stream of requests (agents at work send events all the time) never puts it off. */
export function paced(run: () => Promise<unknown>, soon = 250, gap = 1000): { ask: () => void; stop: () => void } {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let running = false;
  let again = false;
  let ended = -Infinity;
  let stopped = false;
  const go = () => {
    timer = undefined;
    running = true;
    void run().catch(() => undefined).finally(() => {
      running = false;
      ended = Date.now();
      if (again) { again = false; ask(); }
    });
  };
  const ask = () => {
    if (stopped || timer !== undefined) return;
    if (running) { again = true; return; }
    timer = setTimeout(go, Math.max(soon, ended + gap - Date.now()));
  };
  return { ask, stop: () => { stopped = true; clearTimeout(timer); timer = undefined; } };
}
