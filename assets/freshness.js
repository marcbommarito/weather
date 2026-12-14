'use strict';

const WeatherFreshness = (() => {
  function timestamp(value) {
    // Do not interpret a missing timezone as the viewer's local timezone.
    return typeof value === 'string' && /(?:Z|[+-]\d{2}:\d{2})$/i.test(value)
      ? Date.parse(value) : NaN;
  }

  function station(observation, thresholds, now = Date.now()) {
    const time = timestamp(observation?.observed_at);
    if (!Number.isFinite(time) || time > now) {
      return {label: 'Unavailable', age: null, current: false};
    }
    const age = (now - time) / 60000;
    const cutoff = thresholds?.stationStaleMinutes ?? 120;
    return age > cutoff
      ? {label: 'Stale', age, current: false}
      : {label: 'Current', age, current: true};
  }

  function assess(data, config, now = Date.now(), refreshFailed = false) {
    const generated = timestamp(data.generated_at);
    const cadence = Number(config.refreshMinutes) > 0 ? Number(config.refreshMinutes) : 15;
    const invalid = !Number.isFinite(generated) || generated > now;
    const next = invalid ? null : generated + cadence * 60000;
    const delayed = !invalid && now >= generated + 2 * cadence * 60000;
    const rows = data.stations || [];
    const issues = [];
    if (invalid) issues.push('The snapshot timestamp is invalid or in the future.');
    if (delayed) {
      const ageMinutes = Math.floor((now - generated) / 60000);
      issues.push(`The last weather update was ${ageMinutes} minutes ago (expected about every ${cadence} minutes). Automatic publishing is delayed; refreshing this page cannot generate a new observation snapshot.`);
    }
    if (refreshFailed) issues.push('The latest refresh could not be checked.');
    if (data.sample) issues.push('This snapshot contains sample data.');
    if (!Number.isFinite(data.summary?.aqi?.value) || data.errors?.some(e => /^EPA AirNow:/i.test(e))) {
      issues.push('AirNow air quality data is unavailable or incomplete.');
    }
    if (!rows.some(s => /CIMIS/i.test(s.network || '')) || data.errors?.some(e => /^CIMIS:/i.test(e))) {
      issues.push('CIMIS station data is unavailable or incomplete.');
    }
    if (data.errors?.some(e => /^NWS/i.test(e))) issues.push('A National Weather Service request failed.');
    if (!rows.length || rows.some(s => !station(s, config.thresholds, now).current)) {
      issues.push('Some official station observations are stale or unavailable.');
    }
    // A returned observation may legitimately omit individual weather fields.
    // Report the affected stations and fields instead of implying that an
    // entire station failed to report. Staleness is handled separately above.
    const incomplete = rows.filter(s => station(s, config.thresholds, now).current)
      .map(s => {
        const missing = [
          ['temperature_f', 'temperature'],
          ['relative_humidity_pct', 'humidity'],
          ['wind_speed_mph', 'wind speed']
        ].filter(([field]) => !Number.isFinite(s[field])).map(([, label]) => label);
        return missing.length ? {id: s.id, label: `${s.name || s.id || 'Unknown station'}: ${missing.join(', ')}`} : null;
      }).filter(Boolean);
    // Keep March Air Reserve Base in the coverage assessment, but omit it from the banner.
    const reportedMissing = incomplete.filter(s => s.id !== 'KRIV').map(s => s.label);
    if (reportedMissing.length) {
      issues.push(`Missing measurements in reporting official stations — ${reportedMissing.join('; ')}. Other reported values remain available.`);
    }
    if (data.evaluation?.data_status !== 'Operational') issues.push('The snapshot reports incomplete official coverage.');

    const historical = invalid || delayed || refreshFailed || !!data.sample;
    const hasIssues = issues.length > 0 || incomplete.length > 0;
    return {next, delayed, historical, issues, hasIssues,
      status: invalid ? 'Data unavailable' : delayed ? 'Data delayed'
        : hasIssues ? 'Partial data' : 'Operational'};
  }

  return {station, assess, timestamp};
})();
