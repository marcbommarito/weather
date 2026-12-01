# MUSD Extreme Weather Decision Dashboard

A GitHub Pages-ready dashboard for Menifee Union School District that combines official weather observations, NWS warnings and forecasts, optional EPA AirNow AQI, optional California DWR CIMIS station data, and district-configured action thresholds.

## What the dashboard does

- Pulls current observations from **KF70 French Valley**, **KHMT Hemet-Ryan**, and **KRIV March ARB** through the National Weather Service API.
- Pulls active NWS alerts for the district reference point and the next 24 hours of hourly forecasts.
- Attempts to retrieve the current-day NWS HeatRisk value. If that lookup is unavailable, the dashboard clearly directs staff to verify HeatRisk manually.
- Optionally pulls current AQI from EPA AirNow when an API key is configured.
- Optionally pulls hourly CIMIS data for stations 240, 179, 239, 62, and 237 when a CIMIS AppKey is configured.
- Pulls nearby **CWOP/APRS volunteer weather instruments** through the no-key WxAlerts public station endpoint. Shows actual station IDs, locations, ages, and the nearest original Menifee neighborhood; no subscription is required. These observations are supplemental only.
- Calculates the highest applicable district action level and explains why that level was selected.
- Displays missing and stale feeds as unavailable rather than treating them as safe.

## Important limitation

This package does **not** include a real-time lightning-strike proximity feed. NWS thunderstorm forecasts and warnings are displayed, but a licensed service is needed for strike-distance alerts and an automated all-clear countdown.

## Deploy to GitHub Pages

1. Create a new GitHub repository, preferably named `musd-weather-dashboard`.
2. Upload the contents of this folder to the repository root and use `main` as the default branch.
3. Open **Settings → Pages**.
4. Under **Build and deployment**, select **GitHub Actions** as the source.
5. Open **Actions** and run **Update weather data** once.
6. Run **Deploy dashboard to GitHub Pages** if it has not already run automatically.
7. The deployment action will display the public Pages URL.

GitHub's official Pages workflow uses `configure-pages@v5`, `upload-pages-artifact@v4`, and `deploy-pages@v4`.

## Enable AQI

1. Register for a free AirNow API key.
2. In the GitHub repository, open **Settings → Secrets and variables → Actions**.
3. Create a repository secret named `AIRNOW_API_KEY`.
4. Run the weather update workflow again.

## Enable CIMIS

1. Register for a CIMIS account and request an AppKey.
2. Create a repository secret named `CIMIS_APP_KEY`.
3. Run the weather update workflow again.

## Free CWOP/APRS neighborhood observations

The current Weather Company PWS API key is **not used**. On each published weather build, `scripts/fetch_weather_v4.py` makes one server-side request to the documented `https://api.wxalerts.org/stations` endpoint, with `sources=aprs`, `units=us`, and a bounding box around the nine original Menifee neighborhood reference points. Up to nine **distinct actual instruments** within six miles of those references are selected from reports at most 90 minutes old. If only four instruments are reporting, the dashboard shows four, not nine duplicates.

Readings are displayed by real `cwop:` or `aprs:` identifiers, actual coordinates and timestamps. Neighborhood matching is geographic, not a claim that these are the original Weather Underground stations. Invalid readings or provider-withheld measurements are omitted, and this source cannot affect the official decision level. Public display includes visible **Data: WxAlerts (wxalerts.org)** attribution as the API terms require.

If WxAlerts is unavailable or no qualifying instruments report, the unofficial section shows that limitation without changing official weather-source availability. The district should still validate long-term coverage before relying on the data for facilities planning.

## Customize the district thresholds

Edit `config.json`. The main numeric thresholds are:

- `heatIndexF`: caution, modify, inclement, severe
- `aqi`: category starting values
- `windGustMph`: caution, modify, inclement, severe
- `precipProbabilityPct`: caution, modify, inclement, severe
- `stationStaleMinutes`: maximum age before an observation is marked stale

The included wind, heat-index and precipitation thresholds are **draft local operating settings**, not statements of statutory thresholds. Review them with the Risk Manager, Health Services, Athletics, Emergency Management, and legal counsel before formal adoption.

## Update frequency

**Update and deploy weather dashboard** (`.github/workflows/pages.yml`) is the only weather publishing workflow. Its staggered cron entries provide a run opportunity roughly every five minutes, but scheduled runs only publish when the public snapshot is more than 14 minutes old or cannot be checked. Both schedules are best effort: [GitHub may delay or drop scheduled runs](https://docs.github.com/en/actions/how-tos/troubleshoot-workflows#scheduled-workflows-running-at-unexpected-times). Successful runs may intentionally skip publishing if a fallback finds recent data.

For an on-demand refresh, open **Actions → Update and deploy weather dashboard → Run workflow**, select **main**, and wait for the `deploy` job. The dashboard's **Refresh display** button fetches the latest published snapshot; it does not start a build.

Verify cadence by recording the public snapshot age and timestamps independently of Actions. From another machine, run `python3 scripts/check_published_freshness.py --max-age-minutes 30` periodically. Compare changes in `generated_at` against successful **deploy** job times, not just workflow start times. An updated snapshot does not guarantee that each upstream observation is recent; also check the station timestamps.

## Local preview

From the repository folder:

```bash
python -m http.server 8000
```

Then open `http://localhost:8000`.

## Decision logic

The overall level is the highest available level from:

- NWS HeatRisk (0–4)
- AQI category thresholds
- current heat index or temperature fallback
- current wind gust or wind-speed fallback
- next-six-hour precipitation probability and thunderstorm forecast
- active NWS alert severity, with tornado, flash-flood, and extreme-wind warnings elevated to level 4

The dashboard is decision support only. It does not independently close schools, cancel events, or replace an adopted district protocol.

## Data-source notes

- NWS observations can be delayed by quality-control processing.
- AirNow observations are preliminary and intended for AQI reporting and forecasting.
- CIMIS data are updated hourly and require an AppKey for API access.
- CWOP/APRS volunteer weather stations are a supplemental neighborhood layer only and **never** influence the official decision calculation. When no live stations are available, the original neighborhood points are shown as geographic references, not weather observations.

## License

MIT License. Review the source agencies' data-use terms and attribution requirements.
