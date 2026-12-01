/**
 * Independent watchdog for the MUSD weather dashboard.
 * Store a fine-grained GitHub token as WEATHER_GITHUB_TOKEN (Actions read/write).
 * No public route is required; scheduled() is the only active entrypoint.
 */
const REPO = "marcbommarito/weather";
const SNAPSHOT = "https://marcbommarito.github.io/weather/data/latest.json";
const GITHUB = "https://api.github.com/repos/" + REPO;
const MAX_AGE_MINUTES = 18;
const IN_FLIGHT_MINUTES = 15;

async function github(path, token, init = {}) {
  return fetch(GITHUB + path, {
    ...init,
    headers: {
      "Accept": "application/vnd.github+json",
      "Authorization": "Bearer " + token,
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "musd-weather-watchdog",
      ...(init.headers || {}),
    },
  });
}

async function checkFreshness() {
  try {
    const response = await fetch(SNAPSHOT + "?watchdog=" + Date.now(), {
      headers: { "Cache-Control": "no-cache" },
      cf: { cacheTtl: 0, cacheEverything: false },
      signal: AbortSignal.timeout(12000),
    });
    if (!response.ok) return { stale: true, reason: "snapshot HTTP " + response.status };
    const data = await response.json();
    if (!data || data.sample || typeof data.generated_at !== "string") {
      return { stale: true, reason: "missing or demo snapshot" };
    }
    const stamp = Date.parse(data.generated_at);
    const age = (Date.now() - stamp) / 60000;
    if (!Number.isFinite(age) || age < -2) return { stale: true, reason: "invalid timestamp" };
    return { stale: age > MAX_AGE_MINUTES, reason: "snapshot age " + age.toFixed(1) + " minutes" };
  } catch (error) {
    return { stale: true, reason: "snapshot check failed: " + String(error) };
  }
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil((async () => {
      const token = env.WEATHER_GITHUB_TOKEN;
      if (!token) throw new Error("WEATHER_GITHUB_TOKEN has not been configured");
      const weather = await checkFreshness();
      if (!weather.stale) {
        console.log("No dispatch needed: " + weather.reason);
        return;
      }
      // API is checked before dispatch to avoid piling up duplicate jobs.
      const runs = await github("/actions/workflows/pages.yml/runs?per_page=15", token);
      if (!runs.ok) throw new Error("Cannot inspect GitHub runs: HTTP " + runs.status);
      const response = await runs.json();
      const recent = (response.workflow_runs || []).some(run => {
        const started = Date.parse(run.created_at);
        return Number.isFinite(started) &&
          Date.now() - started < IN_FLIGHT_MINUTES * 60000 &&
          (run.status === "queued" || run.status === "pending" || run.status === "in_progress");
      });
      if (recent) {
        console.log("Skipped: a recent GitHub workflow is already queued or running.");
        return;
      }
      const dispatched = await github("/actions/workflows/pages.yml/dispatches", token, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ref: "main" }),
      });
      if (dispatched.status !== 204) {
        throw new Error("GitHub workflow dispatch failed: HTTP " + dispatched.status);
      }
      console.log("Dispatched pages.yml because " + weather.reason);
    })());
  },
};
