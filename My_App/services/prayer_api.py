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
    schedule = _schedule_status(times_24h, gregorian_date, timezone_name)
    hijri_date = _format_hijri_date(hijri)

    return {
        "date": date_data.get("readable") or _display_date(gregorian_date, timezone_name),
        "hijri_date": hijri_date,
        "times": display_times,
        "raw_times": times_24h,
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
            "Dhuhr": "12:00",
            "Asr": "15:30",
            "Maghrib": "18:30",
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


def _safe_coordinate(value, default, minimum, maximum):
    try:
        coordinate = float(Decimal(str(value)))
    except (InvalidOperation, TypeError, ValueError):
        return default
    if coordinate < minimum or coordinate > maximum:
        return default
    return coordinate


def _extract_hhmm(value):
    match = re.search(r"\b(\d{1,2}):(\d{2})\b", str(value or ""))
    if not match:
        return ""
    hour = int(match.group(1))
    minute = int(match.group(2))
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


def _zone(timezone_name):
    try:
        return ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo(settings.DEFAULT_PRAYER_TIMEZONE)
