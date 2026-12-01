#!/usr/bin/env python3
"""Weather fetch wrapper with verified NWS HeatRisk and optional unofficial PWS observations."""
from __future__ import annotations

import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

import fetch_weather_v3 as patched

base = patched.base

# NWS can omit structured temperature, dewpoint, humidity, or wind values
# while preserving those same official measurements in the raw METAR.
# Recover only explicitly reported METAR fields; never infer a missing
# observation or convert a truly missing field to a reassuring zero.
_original_nws_fetch = base.fetch_nws_station


def _metar_celsius(token: str) -> int:
    return -int(token[1:]) if token.startswith("M") else int(token)


def fetch_nws_station_with_metar_fallback(station: dict[str, Any]) -> dict[str, Any] | None:
    reading = _original_nws_fetch(station)
    if not reading:
        return reading

    raw = reading.get("raw_message")
    if not isinstance(raw, str) or not raw.strip():
        return reading

    # METAR body only. Do not mistake T-groups or other RMK metadata for
    # the standard temperature/dewpoint or surface wind group.
    main = re.split(r"\s+RMK\b", raw.upper(), maxsplit=1)[0]
    recovered: list[str] = []

    # The two-digit Celsius temp/dewpoint group directly precedes the
    # altimeter group in routine METAR observations: 07/03 A3001.
    td = re.search(r"\b(M?\d{2})/(M?\d{2}|//)\s+(?:A\d{4}|Q\d{4})\b", main)
    if td:
        if reading.get("temperature_f") is None:
            reading["temperature_f"] = base.c_to_f(_metar_celsius(td.group(1)))
            recovered.append("temperature")
        if td.group(2) != "//" and reading.get("dewpoint_f") is None:
            reading["dewpoint_f"] = base.c_to_f(_metar_celsius(td.group(2)))
            recovered.append("dewpoint")

    if reading.get("relative_humidity_pct") is None:
        temp_f = reading.get("temperature_f")
        dew_f = reading.get("dewpoint_f")
        if temp_f is not None and dew_f is not None:
            temp_c = (temp_f - 32.0) * 5.0 / 9.0
            dew_c = (dew_f - 32.0) * 5.0 / 9.0
            # Standard Magnus approximation from explicit METAR temperatures.
            if -90 <= dew_c <= temp_c <= 65:
                rh = 100.0 * math.exp(
                    17.625 * dew_c / (243.04 + dew_c)
                    - 17.625 * temp_c / (243.04 + temp_c)
                )
                reading["relative_humidity_pct"] = max(0.0, min(100.0, rh))
                recovered.append("humidity from METAR temperature/dewpoint")

    wind = re.search(r"\b(?:\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?KT\b", main)
    if wind:
        if reading.get("wind_speed_mph") is None:
            reading["wind_speed_mph"] = int(wind.group(1)) * 1.15077945
            recovered.append("wind speed")
        if reading.get("wind_gust_mph") is None and wind.group(2):
            reading["wind_gust_mph"] = int(wind.group(2)) * 1.15077945
            recovered.append("wind gust")

    if (
        reading.get("heat_index_f") is None
        and reading.get("temperature_f") is not None
        and reading.get("relative_humidity_pct") is not None
    ):
        reading["heat_index_f"] = base.heat_index_fahrenheit(
            reading["temperature_f"], reading["relative_humidity_pct"]
        )

    if recovered:
        reading["metar_fields_recovered"] = recovered
        print(f"NWS {station['id']}: recovered {', '.join(recovered)} from official raw METAR")
    return reading


base.fetch_nws_station = fetch_nws_station_with_metar_fallback


# Future HeatRisk is displayed for planning, never today's decision.
HEATRISK_NEXT: dict[str, Any] | None = None
HEATRISK_NAMES = ["Green / Little to none", "Yellow / Minor", "Orange / Moderate", "Red / Major", "Magenta / Extreme"]


def parse_heat_risk_pixel(payload: Any) -> int | None:
    """Return only the ArcGIS Identify top-level pixel value when it is 0-4.

    ArcGIS ImageServer Identify documents the top-level value property as
    the identified pixel value. Do not recurse through metadata, catalog item
    attributes, object IDs, or other numeric fields.
    """
    if not isinstance(payload, dict):
        return None

    raw = payload.get("value")
    if isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned or cleaned.lower() in {"nodata", "no data", "null", "nan"}:
            return None
        if "," in cleaned or " " in cleaned:
            return None
        raw = cleaned

    try:
        numeric = float(raw)
    except (TypeError, ValueError):
        return None

    rounded = round(numeric)
    if abs(numeric - rounded) > 1e-6 or not 0 <= rounded <= 4:
        return None
    return int(rounded)


def heat_risk_catalog_valid_time(payload: Any) -> str | None:
    """Best-effort extraction of the selected raster valid time for diagnostics."""
    if not isinstance(payload, dict):
        return None
    catalog = payload.get("catalogItems")
    if not isinstance(catalog, dict):
        return None
    features = catalog.get("features")
    if not isinstance(features, list) or not features:
        return None
    first = features[0]
    if not isinstance(first, dict):
        return None
    attrs = first.get("attributes")
    if not isinstance(attrs, dict):
        return None

    raw = attrs.get("idp_validtime")
    if raw in (None, ""):
        return None
    if isinstance(raw, (int, float)):
        try:
            return datetime.fromtimestamp(float(raw) / 1000.0, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return str(raw)
    return str(raw)


def fetch_heat_risk_verified() -> dict[str, Any] | None:
    """Fetch today's HeatRisk using the actual identified raster pixel only."""
    global HEATRISK_NEXT
    HEATRISK_NEXT = None
    center = base.CONFIG["district"]["center"]
    local_date = datetime.now(base.TZ).date()

    # HeatRisk is time enabled. Select the raster closest to today's 12 UTC
    # instead of relying on the service's default Northwest mosaic ordering.
    target_valid_time = f"{local_date:%Y/%m/%d} 12:00:00"
    # The service timestamps each daily raster at 12:00 UTC. The Identify
    # endpoint supports an explicit Unix-millisecond instant; relying solely
    # on by-attribute mosaic sorting can select tomorrow's overlapping raster.
    target_valid_dt = datetime.fromisoformat(f"{local_date.isoformat()}T12:00:00+00:00")
    target_valid_epoch_ms = int(target_valid_dt.timestamp() * 1000)
    mosaic_rule = {
        "mosaicMethod": "esriMosaicAttribute",
        "sortField": "idp_validtime",
        "sortValue": target_valid_time,
        "ascending": True,
        "mosaicOperation": "MT_FIRST",
    }
    params = {
        "f": "json",
        "geometry": json.dumps({
            "x": center["lon"],
            "y": center["lat"],
            "spatialReference": {"wkid": 4326},
        }),
        "geometryType": "esriGeometryPoint",
        "time": str(target_valid_epoch_ms),
        "mosaicRule": json.dumps(mosaic_rule),
        "returnGeometry": "false",
        "returnCatalogItems": "true",
        "returnAllPixelValues": "false",
    }

    endpoint = "https://mapservices.weather.noaa.gov/experimental/rest/services/NWS_HeatRisk/ImageServer/identify"
    payload = base.safe_get("NWS HeatRisk", endpoint, params)
    level = parse_heat_risk_pixel(payload)
    if level is None:
        # Some ArcGIS ImageServer versions return NoData for an exact instant,
        # even when a daily raster exists. Inspect the overlapping catalog,
        # then lock identify to the exact matching raster ID. Never substitute
        # the unfiltered value: it may belong to tomorrow's grid.
        catalog_params = {
            key: value for key, value in params.items()
            if key not in {"time", "mosaicRule"}
        }
        catalog_params["maxItemCount"] = "100"
        catalog_payload = base.safe_get("NWS HeatRisk catalog", endpoint, catalog_params)
        catalog = (catalog_payload or {}).get("catalogItems")
        features = catalog.get("features", []) if isinstance(catalog, dict) else []
        matches = []
        future_matches = []
        date_samples = []
        for feature in features if isinstance(features, list) else []:
            if not isinstance(feature, dict):
                continue
            attributes = feature.get("attributes")
            if not isinstance(attributes, dict):
                continue
            valid_iso = heat_risk_catalog_valid_time(
                {"catalogItems": {"features": [feature]}}
            )
            valid_dt = base.parse_dt(valid_iso) if valid_iso else None
            object_id = next(
                (value for name, value in attributes.items()
                 if name.lower().replace("_", "") == "objectid"),
                None,
            )
            if valid_dt is not None:
                date_samples.append(valid_dt.astimezone(timezone.utc).date().isoformat())
            if valid_dt is not None and object_id is not None:
                valid_date = valid_dt.astimezone(timezone.utc).date()
                if valid_date == local_date:
                    matches.append(object_id)
                elif valid_date > local_date:
                    future_matches.append((valid_date, object_id))

        print(
            f"NWS HeatRisk direct instant={payload.get('value') if isinstance(payload, dict) else None!r}; "
            f"catalog_dates={sorted(set(date_samples))}; matching_raster_ids={matches}"
        )
        for raster_id in matches:
            locked_params = dict(catalog_params)
            locked_params.pop("maxItemCount", None)
            locked_params["mosaicRule"] = json.dumps({
                "mosaicMethod": "esriMosaicLockRaster",
                "lockRasterIds": [raster_id],
                "mosaicOperation": "MT_FIRST",
            })
            candidate = base.safe_get("NWS HeatRisk locked raster", endpoint, locked_params)
            candidate_level = parse_heat_risk_pixel(candidate)
            candidate_valid = heat_risk_catalog_valid_time(candidate)
            candidate_dt = base.parse_dt(candidate_valid) if candidate_valid else None
            if (
                candidate_level is not None
                and candidate_dt is not None
                and candidate_dt.astimezone(timezone.utc).date() == local_date
            ):
                payload, level = candidate, candidate_level
                break

    if level is None:
        # Tomorrow's grid is planning context only, never a decision driver.
        for forecast_date, raster_id in sorted(future_matches):
            forecast_params = dict(catalog_params)
            forecast_params.pop("maxItemCount", None)
            forecast_params["mosaicRule"] = json.dumps({
                "mosaicMethod": "esriMosaicLockRaster",
                "lockRasterIds": [raster_id],
                "mosaicOperation": "MT_FIRST",
            })
            forecast_payload = base.safe_get(
                "NWS HeatRisk next forecast", endpoint, forecast_params
            )
            forecast_level = parse_heat_risk_pixel(forecast_payload)
            forecast_valid = heat_risk_catalog_valid_time(forecast_payload)
            forecast_dt = base.parse_dt(forecast_valid) if forecast_valid else None
            if (
                forecast_level is not None
                and forecast_dt is not None
                and forecast_dt.astimezone(timezone.utc).date() == forecast_date
            ):
                HEATRISK_NEXT = {
                    "level": forecast_level,
                    "display": f"{forecast_level} — {HEATRISK_NAMES[forecast_level]}",
                    "valid_date": forecast_date.isoformat(),
                    "valid_time": forecast_valid,
                    "decision_use": False,
                }
                print(
                    f"NWS HeatRisk next available forecast: "
                    f"{forecast_date.isoformat()} level={forecast_level}; "
                    "not used in today's decision."
                )
                break
        print("NWS HeatRisk: no verifiable current-day raster pixel was available.")
        return None

    valid_time = heat_risk_catalog_valid_time(payload)
    selected_dt = base.parse_dt(valid_time) if valid_time else None
    if selected_dt is None:
        print(
            "NWS HeatRisk: verified pixel was returned, but the selected "
            "raster valid time could not be verified. Ignoring HeatRisk."
        )
        return None

    selected_utc_date = selected_dt.astimezone(timezone.utc).date()
    if selected_utc_date != local_date:
        print(
            "NWS HeatRisk: selected raster is not for today; "
            f"target_utc_date={local_date.isoformat()} selected_utc_date={selected_utc_date.isoformat()}. "
            "Ignoring stale/future HeatRisk."
        )
        return None

    print(
        f"NWS HeatRisk verified pixel: {level}; "
        f"target={target_valid_time}; selected_valid_time={valid_time}"
    )
    return {
        "level": level,
        "display": f"{level} — {HEATRISK_NAMES[level]}",
        "note": "NWS experimental current-day HeatRisk · verified raster pixel",
        "valid_time": valid_time,
        "source_value": payload.get("value"),
    }


def fetch_cwop_candidates(reference_stations: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
    """Get CWOP/APRS reports in one public WxAlerts API call (no key required).

    This is supplemental, volunteer-supplied data. It is never appended to
    base.stations or used by the decision evaluation.
    """
    if not reference_stations:
        return [], "No neighborhood reference locations are configured."

    west = min(float(s["lon"]) for s in reference_stations) - 0.06
    south = min(float(s["lat"]) for s in reference_stations) - 0.05
    east = max(float(s["lon"]) for s in reference_stations) + 0.06
    north = max(float(s["lat"]) for s in reference_stations) + 0.05
    params = urllib.parse.urlencode({
        "bbox": ",".join(f"{value:.5f}" for value in (west, south, east, north)),
        "sources": "aprs",
        "domain": "land",
        "max_age_minutes": "90",
        "limit": "500",
        "detail": "full",
        "units": "us",
    })
    endpoint = "https://api.wxalerts.org/stations"
    req = urllib.request.Request(
        f"{endpoint}?{params}",
        headers={
            "Accept": "application/json",
            "User-Agent": "MUSD-Weather-Dashboard/1.0 (public district weather display; menifeeusd.org)",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return [], f"WxAlerts CWOP station service returned HTTP {exc.code}."
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return [], f"WxAlerts CWOP station service is temporarily unavailable ({type(exc).__name__})."

    if not isinstance(payload, dict) or not isinstance(payload.get("stations"), list):
        return [], "WxAlerts did not return the expected station list."
    if payload.get("units", {}).get("system") != "us":
        return [], "WxAlerts returned unexpected measurement units; observations were not used."
    if payload.get("truncated"):
        print("CWOP/APRS discovery results were truncated; selected stations may be incomplete.")
    return payload["stations"], None


def _cwop_number(value: Any, minimum: float, maximum: float) -> float | None:
    try:
        converted = float(value)
        return converted if math.isfinite(converted) and minimum <= converted <= maximum else None
    except (TypeError, ValueError):
        return None


def _crowflies_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat_a, lat_b = math.radians(lat1), math.radians(lat2)
    dlat, dlon = lat_b - lat_a, math.radians(lon2 - lon1)
    chord = math.sin(dlat / 2) ** 2 + math.cos(lat_a) * math.cos(lat_b) * math.sin(dlon / 2) ** 2
    return 3958.7613 * 2 * math.asin(min(1, math.sqrt(chord)))


def select_cwop_stations(
    candidates: list[dict[str, Any]],
    reference_stations: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Match distinct nearby instruments to the original nine geographic areas.

    Never label an instrument as an original Weather Underground station.
    Preserve its own CWOP/APRS identity and true coordinates.
    """
    valid: list[dict[str, Any]] = []
    for item in candidates:
        if not isinstance(item, dict) or item.get("source") != "aprs":
            continue
        station_id = str(item.get("station_id") or "")
        if not station_id.startswith(("cwop:", "aprs:")):
            continue
        lat = _cwop_number(item.get("lat"), -90, 90)
        lon = _cwop_number(item.get("lon"), -180, 180)
        observation = item.get("observed_at")
        age = base.age_minutes(observation)
        if lat is None or lon is None or age is None or not -3 <= age <= 90:
            continue
        # The provider withholds inconsistent values; honor those exclusions.
        withheld = set(item.get("withheld") or [])
        temp = _cwop_number(item.get("temperature"), -60, 140) if "temperature" not in withheld else None
        humidity = _cwop_number(item.get("relative_humidity"), 0, 100) if "relative_humidity" not in withheld else None
        wind = _cwop_number(item.get("wind_speed"), 0, 170) if "wind_speed" not in withheld else None
        precip = _cwop_number(item.get("precip_1h"), 0, 20) if "precip_1h" not in withheld else None
        # Exclude stations with no currently useful neighborhood measurement.
        if all(measurement is None for measurement in (temp, humidity, wind, precip)):
            continue
        valid.append({
            "raw": item, "id": station_id, "lat": lat, "lon": lon,
            "observed_at": observation, "age": max(0.0, age),
            "temp": temp, "humidity": humidity, "wind": wind, "precip": precip,
            "withheld": sorted(withheld),
        })

    # Prioritize coverage across the configured neighborhoods. A single
    # instrument can only fill one row; don't falsely show nine independent
    # observations if the API returns only two physical stations.
    assignments: list[tuple[float, int, int, dict[str, Any]]] = []
    for ref_index, reference in enumerate(reference_stations):
        ref_lat, ref_lon = float(reference["lat"]), float(reference["lon"])
        for candidate_index, candidate in enumerate(valid):
            distance = _crowflies_miles(ref_lat, ref_lon, candidate["lat"], candidate["lon"])
            if distance <= 6.0:
                assignments.append((distance, ref_index, candidate_index, candidate))
    assignments.sort(key=lambda pair: (pair[0], pair[3]["age"], pair[3]["id"]))

    used_refs: set[int] = set()
    used_ids: set[str] = set()
    selected: list[tuple[int, dict[str, Any]]] = []
    for distance, ref_index, _, station in assignments:
        if ref_index in used_refs or station["id"] in used_ids:
            continue
        reference = reference_stations[ref_index]
        raw = station["raw"]
        lat, lon = station["lat"], station["lon"]
        dewpoint = _cwop_number(raw.get("dewpoint"), -70, 130)
        gust = _cwop_number(raw.get("wind_gust"), 0, 200)
        direction = _cwop_number(raw.get("wind_direction"), 0, 360)
        pressure = _cwop_number(raw.get("pressure_sea_level"), 24, 34)
        if "dewpoint" in station["withheld"]:
            dewpoint = None
        if "wind_gust" in station["withheld"]:
            gust = None
        if "wind_direction" in station["withheld"]:
            direction = None
        if "pressure_sea_level" in station["withheld"]:
            pressure = None
        heat_index = (
            base.heat_index_fahrenheit(station["temp"], station["humidity"])
            if station["temp"] is not None and station["humidity"] is not None
            else None
        )

        selected.append((ref_index, {
            "id": station["id"],
            "name": f"{station['id'].split(':', 1)[1]} · near {reference['name']}",
            "network": "CWOP / APRS (unofficial)",
            "provider": "WxAlerts",
            "matched_neighborhood": reference["name"],
            "distance_miles": round(distance, 2),
            "lat": lat,
            "lon": lon,
            "observed_at": station["observed_at"],
            "age_minutes": station["age"],
            "stale": False,
            "temperature_f": station["temp"],
            "heat_index_f": heat_index,
            "wind_chill_f": None,
            "dewpoint_f": dewpoint,
            "relative_humidity_pct": station["humidity"],
            "wind_direction_deg": direction,
            "wind_speed_mph": station["wind"],
            "wind_gust_mph": gust,
            "pressure_inhg": pressure,
            "precip_last_hour_in": station["precip"],
            "precip_rate_in_per_hr": None,
            "withheld_fields": station["withheld"],
            "source_url": f"https://api.wxalerts.org/stations/{urllib.parse.quote(station['id'], safe=':')}?units=us",
            "decision_use": False,
        }))
        used_refs.add(ref_index)
        used_ids.add(station["id"])
        if len(selected) >= len(reference_stations):
            break

    selected.sort(key=lambda entry: entry[0])
    missed = [s["name"] for i, s in enumerate(reference_stations) if i not in used_refs]
    return [entry[1] for entry in selected], missed


def add_unofficial_observations() -> None:
    """Append supplemental CWOP/APRS observations after official decision evaluation."""
    path = base.OUTPUT_PATH
    if not path.exists():
        return

    data = json.loads(path.read_text(encoding="utf-8"))
    if HEATRISK_NEXT is not None:
        summary = data.setdefault("summary", {})
        summary["heat_risk_next"] = HEATRISK_NEXT
        current_risk = summary.get("heat_risk") or {}
        if current_risk.get("level") is None:
            summary["heat_risk"] = {
                "level": None,
                "display": "Unavailable for today",
                "note": (
                    "NOAA no longer offers today's HeatRisk grid. "
                    f"The next available forecast is for {HEATRISK_NEXT['valid_date']}."
                ),
            }
    station_defs = base.CONFIG.get("stations", {}).get("referencePersonal", [])
    candidates, error = fetch_cwop_candidates(station_defs)
    rows, unmatched = select_cwop_stations(candidates, station_defs)

    if error:
        note = error + " Neighborhood locations remain geographic references only."
    elif rows:
        note = (
            f"{len(rows)} distinct live CWOP/APRS instruments matched to "
            f"{len(station_defs)} original Menifee neighborhood reference locations "
            "(within 6 miles, observations at most 90 minutes old). "
            "Physical station identities and exact locations may differ."
        )
    else:
        note = (
            "No reporting CWOP/APRS stations met the freshness, distance and "
            "measurement criteria near the configured Menifee neighborhoods."
        )

    data["unofficial_status"] = {
        "provider": "WxAlerts / CWOP-APRS",
        "configured": True,
        "returned": len(rows),
        "configured_stations": len(station_defs),
        "unmatched_neighborhoods": unmatched,
        "note": note,
        "source_url": "https://wxalerts.org/",
        "attribution": "CWOP/APRS community observations via WxAlerts (wxalerts.org)",
        "decision_use": False,
    }
    data["unofficial_stations"] = rows

    for item in data.get("coverage", []):
        if item.get("name") == "Personal weather stations":
            item["name"] = "CWOP/APRS neighborhood stations (unofficial)"
            item["status"] = "available" if rows else "partial"
            item["detail"] = note + " Not included in the official decision calculation."

    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"CWOP/APRS supplemental instruments: {len(rows)} distinct stations; {len(candidates)} candidates")
    for row in rows:
        print(
            f"CWOP/APRS selected: {row['id']} near {row['matched_neighborhood']} "
            f"distance_mi={row['distance_miles']} age_min={row['age_minutes']:.0f} "
            f"temp_f={row['temperature_f']} humidity={row['relative_humidity_pct']}"
        )


base.fetch_heat_risk = fetch_heat_risk_verified


if __name__ == "__main__":
    exit_code = base.main()
    patched.improve_coverage()
    add_unofficial_observations()
    raise SystemExit(exit_code)
