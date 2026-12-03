// Telegram's webview and GitHub Pages cache index.html for up to 10 minutes. On start and whenever
// the app comes back to the foreground, compare our build id with the published version.json and
// reload once if a newer release is out. Telegram restores initData after a reload by itself.
declare const __BUILD_ID__: string;

const FLAG = 'uh-reloaded-for';
const MIN_GAP_MS = 60_000;
let lastCheck = 0;

async function check() {
  if (Date.now() - lastCheck < MIN_GAP_MS) return;
  lastCheck = Date.now();
  try {
    const r = await fetch(`version.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!r.ok) return;
    const { build } = (await r.json()) as { build?: string };
    if (!build || build === __BUILD_ID__) return;
    // Never loop: reload at most once per published build.
    if (sessionStorage.getItem(FLAG) === build) return;
    sessionStorage.setItem(FLAG, build);
    // Do not interrupt typing or a multi-step form; try again on the next foreground.
    const busy = document.querySelector('[data-no-reload]');
    if (busy || document.activeElement instanceof HTMLInputElement || document.activeElement instanceof HTMLTextAreaElement) {
      sessionStorage.removeItem(FLAG);
      return;
    }
    location.reload();
  } catch {
    /* offline or storage blocked: keep the current version */
  }
}

export function watchForUpdates() {
  if (!import.meta.env.PROD || import.meta.env.MODE === 'demo') return;
  void check();
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') void check();
  });
}
