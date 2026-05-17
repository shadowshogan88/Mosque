import logging
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests
from django.conf import settings
from django.core.cache import cache

from My_App.models import SiteSetting


logger = logging.getLogger(__name__)

PRAYER_NAMES = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")
SUN_NAMES = ("Sunrise", "Sunset")


def get_daily_prayer_times(lat=None, lon=None, method=None, school=None):
    latitude = _safe_coordinate(lat, settings.DEFAULT_PRAYER_LAT, -90, 90)
    longitude = _safe_coordinate(lon, settings.DEFAULT_PRAYER_LON, -180, 180)
    method = str(method or settings.ISLAMIC_API_METHOD)
    school = str(school or settings.ISLAMIC_API_SCHOOL)

    cache_key = f"prayer:{round(latitude, 4)}:{round(longitude, 4)}:{method}:{school}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        data = _fetch_prayer_data(latitude, longitude, method, school)
    except Exception as exc:
        logger.warning("IslamicAPI prayer request failed: %s", exc)
        data = fallback_prayer_data(latitude, longitude, str(exc))

    try:
        data["fasting"] = _fetch_fasting_data(latitude, longitude, method, data)
    except Exception as exc:
        logger.warning("IslamicAPI fasting request failed: %s", exc)
        data["fasting"] = fallback_fasting_data(data, str(exc))

    cache.set(cache_key, data, settings.PRAYER_CACHE_TIMEOUT)
    return data


def _fetch_prayer_data(latitude, longitude, method, school):
    api_key = settings.ISLAMIC_API_KEY
    if not api_key:
        raise RuntimeError("ISLAMIC_API_KEY is not configured")

    response = requests.get(
        settings.ISLAMIC_API_ENDPOINT,
        params={
            "lat": latitude,
            "lon": longitude,
            "method": method,
            "school": school,
            "api_key": api_key,
        },
        headers={"Accept": "application/json"},
        timeout=8,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("status") != "success":
        raise RuntimeError(payload.get("message") or "IslamicAPI returned an error")
    return normalize_prayer_data(payload.get("data") or {}, latitude, longitude)


def _fetch_fasting_data(latitude, longitude, method, prayer_data):
    api_key = settings.ISLAMIC_API_KEY
    if not api_key:
        raise RuntimeError("ISLAMIC_API_KEY is not configured")

    response = requests.get(
        settings.ISLAMIC_FASTING_ENDPOINT,
        params={
            "lat": latitude,
            "lon": longitude,
            "method": method,
            "api_key": api_key,
        },
        headers={"Accept": "application/json"},
        timeout=8,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("status") != "success":
        raise RuntimeError(payload.get("message") or "IslamicAPI returned an error")
    return normalize_fasting_data(payload.get("data") or {}, prayer_data)


def normalize_prayer_data(api_data, latitude=None, longitude=None, is_fallback=False, error=""):
    raw_times = api_data.get("times") or {}
    date_data = api_data.get("date") or {}
    hijri = date_data.get("hijri") or {}
    gregorian = date_data.get("gregorian") or {}
    timezone_data = api_data.get("timezone") or {}
    qibla = api_data.get("qibla") or {}
    qibla_direction = (qibla.get("direction") or {}).get("degrees")
    timezone_name = timezone_data.get("name") or settings.DEFAULT_PRAYER_TIMEZONE
    gregorian_date = gregorian.get("date") or datetime.now(_zone(timezone_name)).strftime("%Y-%m-%d")

    times_24h = {
        name: _extract_hhmm(raw_times.get(name, ""))
        for name in PRAYER_NAMES
    }
    display_times = {
        name: _display_time(value)
        for name, value in times_24h.items()
        if value
    }
    sun_times_24h = {
        name: _extract_hhmm(raw_times.get(name, ""))
        for name in SUN_NAMES
    }
    display_sun_times = {
        name: _display_time(value)
        for name, value in sun_times_24h.items()
        if value
    }
    schedule = _schedule_status(times_24h, gregorian_date, timezone_name)
    hijri_date = _format_hijri_date(hijri)

    return {
        "date": date_data.get("readable") or _display_date(gregorian_date, timezone_name),
        "raw_date": gregorian_date,
        "hijri_date": hijri_date,
        "times": display_times,
        "raw_times": times_24h,
        "sun_times": display_sun_times,
        "sun_times_raw": sun_times_24h,
        "jummah_time": SiteSetting.get_value("jummah-time", "01:10 PM"),
        "qibla_direction": _format_qibla(qibla_direction),
        "timezone": timezone_name,
        "current_prayer": schedule["current_prayer"],
        "next_prayer": schedule["next_prayer"],
        "next_prayer_at": schedule["next_prayer_at"],
        "is_fallback": is_fallback,
        "error": error,
        "location": {
            "lat": latitude if latitude is not None else settings.DEFAULT_PRAYER_LAT,
            "lon": longitude if longitude is not None else settings.DEFAULT_PRAYER_LON,
        },
    }


def fallback_prayer_data(latitude=None, longitude=None, error=""):
    timezone_name = settings.DEFAULT_PRAYER_TIMEZONE
    now = datetime.now(_zone(timezone_name))
    fallback_api_data = {
        "times": {
            "Fajr": "04:00",
            "Sunrise": "05:15",
            "Dhuhr": "12:00",
            "Asr": "15:30",
            "Maghrib": "18:30",
            "Sunset": "18:30",
            "Isha": "20:00",
        },
        "date": {
            "readable": now.strftime("%d %B %Y"),
            "gregorian": {"date": now.strftime("%Y-%m-%d")},
            "hijri": {},
        },
        "qibla": {"direction": {"degrees": 277.57}},
        "timezone": {"name": timezone_name},
    }
    return normalize_prayer_data(fallback_api_data, latitude, longitude, True, error)


def normalize_fasting_data(api_data, prayer_data, is_fallback=False, error=""):
    fasting_row = _first_fasting_row(api_data)
    time_data = fasting_row.get("time") or fasting_row.get("times") or {}
    date_data = fasting_row.get("date") or api_data.get("date") or {}
    gregorian = date_data.get("gregorian") if isinstance(date_data, dict) else {}
    if not isinstance(gregorian, dict):
        gregorian = {}
    timezone_name = prayer_data.get("timezone") or settings.DEFAULT_PRAYER_TIMEZONE
    gregorian_date = (
        date_data
        if isinstance(date_data, str)
        else gregorian.get("date")
        or prayer_data.get("raw_date")
        or datetime.now(_zone(timezone_name)).strftime("%Y-%m-%d")
    )
    raw_prayers = prayer_data.get("raw_times") or {}
    raw_sun = prayer_data.get("sun_times_raw") or {}

    sehri = (
        _extract_hhmm(time_data.get("sahur"))
        or _extract_hhmm(time_data.get("sehri"))
        or _extract_hhmm(time_data.get("suhoor"))
        or raw_prayers.get("Fajr")
        or "04:00"
    )
    iftar = (
        _extract_hhmm(time_data.get("iftar"))
        or raw_prayers.get("Maghrib")
        or "18:30"
    )
    sunrise = raw_sun.get("Sunrise") or "05:15"
    sunset = raw_sun.get("Sunset") or raw_prayers.get("Maghrib") or iftar
    status = _fasting_status(sehri, iftar, sunrise, sunset, gregorian_date, timezone_name)

    return {
        "date": (
            date_data.get("readable")
            if isinstance(date_data, dict)
            else None
        ) or prayer_data.get("date") or _display_date(gregorian_date, timezone_name),
        "times": {
            "Sehri": _display_time(sehri),
            "Iftar": _display_time(iftar),
        },
        "raw_times": {
            "Sehri": sehri,
            "Iftar": iftar,
        },
        "sun_times": {
            "Sunrise": _display_time(sunrise),
            "Sunset": _display_time(sunset),
        },
        "sun_times_raw": {
            "Sunrise": sunrise,
            "Sunset": sunset,
        },
        "next_event": status["next_event"],
        "next_event_at": status["next_event_at"],
        "progress_start_at": status["progress_start_at"],
        "progress_end_at": status["progress_end_at"],
        "is_fallback": is_fallback,
        "error": error,
    }


def fallback_fasting_data(prayer_data, error=""):
    return normalize_fasting_data({}, prayer_data, True, error)


def _first_fasting_row(api_data):
    fasting_rows = api_data.get("fasting") if isinstance(api_data, dict) else None
    if isinstance(fasting_rows, list) and fasting_rows:
        return fasting_rows[0] or {}
    if isinstance(fasting_rows, dict):
        return fasting_rows
    return api_data if isinstance(api_data, dict) else {}


def _safe_coordinate(value, default, minimum, maximum):
    try:
        coordinate = float(Decimal(str(value)))
    except (InvalidOperation, TypeError, ValueError):
        return default
    if coordinate < minimum or coordinate > maximum:
        return default
    return coordinate


def _extract_hhmm(value):
    text = str(value or "")
    match = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
    if not match:
        return ""
    hour = int(match.group(1))
    minute = int(match.group(2))
    period_match = re.search(r"\b(AM|PM)\b", text, flags=re.IGNORECASE)
    if period_match:
        period = period_match.group(1).upper()
        if period == "PM" and hour < 12:
            hour += 12
        elif period == "AM" and hour == 12:
            hour = 0
    if hour > 23 or minute > 59:
        return ""
    return f"{hour:02d}:{minute:02d}"


def _display_time(value):
    if not value:
        return ""
    return datetime.strptime(value, "%H:%M").strftime("%I:%M %p").lstrip("0")


def _display_date(date_text, timezone_name):
    try:
        date_value = datetime.strptime(date_text, "%Y-%m-%d")
    except ValueError:
        date_value = datetime.now(_zone(timezone_name))
    return date_value.strftime("%d %B %Y")


def _format_hijri_date(hijri):
    if not hijri:
        return ""
    day = hijri.get("day", "")
    month = (hijri.get("month") or {}).get("en", "")
    year = hijri.get("year", "")
    suffix = (hijri.get("designation") or {}).get("abbreviated", "AH")
    return " ".join(part for part in [day, month, year, suffix] if part)


def _format_qibla(degrees):
    if degrees is None:
        return ""
    try:
        return f"{float(degrees):.2f}° from North"
    except (TypeError, ValueError):
        return str(degrees)


def _schedule_status(times_24h, gregorian_date, timezone_name):
    timezone = _zone(timezone_name)
    now = datetime.now(timezone)
    try:
        base_date = datetime.strptime(gregorian_date, "%Y-%m-%d").date()
    except ValueError:
        base_date = now.date()

    prayers = []
    for prayer_name, hhmm in times_24h.items():
        if not hhmm:
            continue
        hour, minute = [int(part) for part in hhmm.split(":")]
        prayers.append((prayer_name, datetime.combine(base_date, datetime.min.time(), timezone).replace(hour=hour, minute=minute)))

    if not prayers:
        return {"current_prayer": "", "next_prayer": "", "next_prayer_at": ""}

    previous = prayers[-1][0]
    for index, (prayer_name, prayer_at) in enumerate(prayers):
        if now < prayer_at:
            return {
                "current_prayer": previous,
                "next_prayer": prayer_name,
                "next_prayer_at": prayer_at.isoformat(),
            }
        previous = prayer_name

    next_name, next_at = prayers[0]
    return {
        "current_prayer": previous,
        "next_prayer": next_name,
        "next_prayer_at": (next_at + timedelta(days=1)).isoformat(),
    }


def _fasting_status(sehri, iftar, sunrise, sunset, gregorian_date, timezone_name):
    timezone = _zone(timezone_name)
    now = datetime.now(timezone)
    try:
        base_date = datetime.strptime(gregorian_date, "%Y-%m-%d").date()
    except ValueError:
        base_date = now.date()

    sehri_at = _datetime_for_hhmm(base_date, sehri, timezone)
    iftar_at = _datetime_for_hhmm(base_date, iftar, timezone)
    sunrise_at = _datetime_for_hhmm(base_date, sunrise, timezone)
    sunset_at = _datetime_for_hhmm(base_date, sunset, timezone)

    if now < sehri_at:
        next_event = "Sehri"
        next_at = sehri_at
    elif now < iftar_at:
        next_event = "Iftar"
        next_at = iftar_at
    else:
        next_event = "Sehri"
        next_at = sehri_at + timedelta(days=1)

    return {
        "next_event": next_event,
        "next_event_at": next_at.isoformat(),
        "progress_start_at": sunrise_at.isoformat(),
        "progress_end_at": sunset_at.isoformat(),
    }


def _datetime_for_hhmm(base_date, hhmm, timezone):
    hour, minute = [int(part) for part in hhmm.split(":")]
    return datetime.combine(base_date, datetime.min.time(), timezone).replace(hour=hour, minute=minute)


def _zone(timezone_name):
    try:
        return ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo(settings.DEFAULT_PRAYER_TIMEZONE)
