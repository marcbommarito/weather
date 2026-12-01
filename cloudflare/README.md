# Cloudflare weather watchdog

The worker is an independent scheduler for the MUSD weather dashboard. It checks
the published weather JSON every 15 minutes and dispatches GitHub Actions only
when that snapshot is more than 18 minutes old (or cannot be checked). It avoids
dispatching when another GitHub workflow is already queued or running.

## Initial activation (Cloudflare account owner)

1. Sign in to the Cloudflare account where the worker should live.
2. From the `cloudflare/` directory, run `npx wrangler login`, then `npx wrangler deploy`.
3. Create a **fine-grained GitHub personal access token** restricted to
   `marcbommarito/weather` with **Actions: Read and write** permission.
   Do not commit the token or share it in chat.
4. Run `npx wrangler secret put WEATHER_GITHUB_TOKEN` from `cloudflare/`;
   paste the token when prompted.
5. Confirm that the deployed Worker lists the cron schedule
   `4,19,34,49 * * * *` under **Triggers** in the Cloudflare dashboard.
6. After the next scheduled event, inspect Worker logs for either
   "No dispatch needed", "Skipped", or "Dispatched pages.yml".
   Confirm a `workflow_dispatch` run exists in GitHub Actions if the
   published snapshot was overdue.

No public HTTP route is required. The Worker does not handle browser traffic.
Its only active entrypoint is `scheduled()`.

## Verification and limitations

- GitHub's own schedule remains in place as an additional fallback.
- A scheduled Cloudflare event is not proof that a fresh weather snapshot
  was published. Verify both the GitHub deploy job and the public JSON's
  `generated_at` timestamp.
- Invalid credentials and GitHub API errors produce Worker errors in logs.
- Cron triggers can take a few minutes to become active after deployment.
- The Worker is deployed separately from GitHub Pages; committing these files
  does **not** activate a Cloudflare Worker.
