'use strict';

(() => {
  let attempts = 0;
  const maxAttempts = 60;

  const escapeHtmlLocal = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[char]));

  function fmt(value, suffix = '', digits = 0) {
    const number = value == null || value === '' ? NaN : Number(value);
    if (!Number.isFinite(number)) return '—';
    return `${number.toFixed(digits)}${suffix}`;
  }

  function renderUnofficial() {
    attempts += 1;
    const target = document.getElementById('unofficialStationContent');
    if (!target) return;

    if (typeof DATA === 'undefined' || !DATA || typeof CONFIG === 'undefined' || !CONFIG) {
      if (attempts < maxAttempts) window.setTimeout(renderUnofficial, 250);
      return;
    }

    const status = DATA.unofficial_status || {};
    const rows = Array.isArray(DATA.unofficial_stations) ? DATA.unofficial_stations : [];

    if (!rows.length) {
      const note = status.note || 'No live CWOP/APRS neighborhood observations are available.';
      target.innerHTML = `<div class="panel"><div class="no-data"><strong>No live CWOP/APRS readings available.</strong><br>${escapeHtmlLocal(note)}<br><a href="https://wxalerts.org/" target="_blank" rel="noopener noreferrer">Source: WxAlerts (wxalerts.org)</a> · Unofficial community observations, not decision inputs.</div></div>`;
      return;
    }

    target.innerHTML = `
      <p class="fine-print">${escapeHtmlLocal(status.note || 'Reporting CWOP/APRS stations near Menifee neighborhoods.')}</p>
      <div class="table-wrap panel" style="margin:0">
        <table>
          <caption>Latest live CWOP/APRS neighborhood stations · distinct instruments</caption>
          <thead>
            <tr>
              <th scope="col">Station</th>
              <th scope="col">Observed</th>
              <th scope="col">Temp.</th>
              <th scope="col">Feels like</th>
              <th scope="col">Humidity</th>
              <th scope="col">Wind</th>
              <th scope="col">Gust</th>
              <th scope="col">Rain (1h)</th>
              <th scope="col">Freshness</th>
            </tr>
          </thead>
          <tbody>
            ${rows.map((station) => {
              const {label, age, current} = WeatherFreshness.station(station, CONFIG.thresholds);
              const freshness = `<span class="${current ? 'fresh' : 'stale'}">${label}</span>`;
              const observed = typeof formatDateTime === 'function'
                ? formatDateTime(station.observed_at)
                : (station.observed_at || 'Unavailable');
              const feels = station.heat_index_f ?? station.wind_chill_f ?? station.temperature_f;
              return `<tr>
                <th scope="row">${escapeHtmlLocal(station.name || station.id || 'CWOP/APRS station')}<br><span class="fine-print">${escapeHtmlLocal(station.id || '')} · Actual station location · ${Number.isFinite(station.distance_miles) ? station.distance_miles.toFixed(1) + ' mi from reference point' : 'Distance unknown'}</span></th>
                <td>${escapeHtmlLocal(observed)}</td>
                <td>${fmt(station.temperature_f, '°F')}</td>
                <td>${fmt(feels, '°F')}</td>
                <td>${fmt(station.relative_humidity_pct, '%')}</td>
                <td>${fmt(station.wind_speed_mph, ' mph')} ${station.wind_direction_deg != null && Number.isFinite(Number(station.wind_direction_deg)) ? `/ ${Math.round(Number(station.wind_direction_deg))}°` : ''}</td>
                <td>${fmt(station.wind_gust_mph, ' mph')}</td>
                <td>${fmt(station.precip_last_hour_in, ' in', 2)}</td>
                <td>${freshness}<br><span class="fine-print">${age != null ? `${Math.round(age)} min old` : 'Unknown age'}</span></td>
              </tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
      <p class="fine-print" style="margin:.65rem 0 0">Data: <a href="https://wxalerts.org/" target="_blank" rel="noopener noreferrer">WxAlerts (wxalerts.org)</a> · CWOP/APRS volunteer instruments. Neighborhood names indicate nearest reference areas, not the identity of the original Weather Underground stations. These unverified readings are supplemental only and never used in the dashboard decision calculation.</p>`;
  }

  document.addEventListener('dashboard-data-updated', renderUnofficial);
  window.setInterval(() => {
    if (typeof DATA !== 'undefined' && DATA?.unofficial_stations?.length) renderUnofficial();
  }, 60000);
  window.addEventListener('load', () => window.setTimeout(renderUnofficial, 350));
})();