import math
import os
import re
import threading
import time

import requests
from dotenv import load_dotenv

load_dotenv()

DEFAULT_TIMEOUT = 10
DEFAULT_PHOTON_URL = "https://photon.komoot.io/api/"
DEFAULT_RESULT_LIMIT = 1

# In-memory cache. Each serverless instance has its own cache.
_cache = {}
_cache_lock = threading.Lock()

# Best-effort rate limiting within this Python process.
_rate_limit_lock = threading.Lock()
_last_request_time = 0.0


class GeocodingError(Exception):
    """Base exception for geocoding failures."""


class LocationNotFoundError(GeocodingError):
    """Raised when Photon cannot find the requested location."""


class GeocodingConfigurationError(GeocodingError):
    """Raised when geocoding configuration is missing or invalid."""


def _wait_for_rate_limit():
    """
    Keep requests from this Python process reasonably spaced.

    This is not a global rate limiter across Vercel instances.
    """
    global _last_request_time

    with _rate_limit_lock:
        now = time.monotonic()
        elapsed = now - _last_request_time
        delay = max(0.0, 1.1 - elapsed)

        if delay:
            time.sleep(delay)

        _last_request_time = time.monotonic()


def _get_configuration():
    """
    Read the Photon endpoint and application identity.

    PHOTON_URL is optional. The public Photon endpoint is used by default.

    PHOTON_USER_AGENT is optional. The existing NOMINATIM_USER_AGENT
    setting is also accepted for backwards compatibility.
    """
    endpoint = os.getenv(
        "PHOTON_URL",
        DEFAULT_PHOTON_URL,
    ).strip()

    user_agent = (
        os.getenv("PHOTON_USER_AGENT", "").strip()
        or os.getenv("NOMINATIM_USER_AGENT", "").strip()
    )

    if not endpoint:
        raise GeocodingConfigurationError(
            "PHOTON_URL is not configured."
        )

    if not endpoint.startswith(("https://", "http://")):
        raise GeocodingConfigurationError(
            "PHOTON_URL must be a valid HTTP or HTTPS URL."
        )

    if not user_agent:
        raise GeocodingConfigurationError(
            "Set PHOTON_USER_AGENT or NOMINATIM_USER_AGENT "
            "to identify the SmartRide application."
        )

    if "YOUR_REAL_CONTACT_EMAIL" in user_agent:
        raise GeocodingConfigurationError(
            "Replace the placeholder in your geocoding User-Agent "
            "with a real application contact."
        )

    return endpoint, user_agent


def _normalise_country_codes(country_codes):
    """Validate and normalise one or more ISO 3166-1 alpha-2 codes."""
    if not isinstance(country_codes, str) or not country_codes.strip():
        raise ValueError("A valid country code is required.")

    codes = [
        code.strip().lower()
        for code in country_codes.split(",")
        if code.strip()
    ]

    if not codes:
        raise ValueError("A valid country code is required.")

    if any(not re.fullmatch(r"[a-z]{2}", code) for code in codes):
        raise ValueError(
            "Country codes must be two-letter ISO country codes."
        )

    return tuple(dict.fromkeys(codes))


def _format_display_name(properties):
    """
    Build a readable address from Photon feature properties.

    Photon returns structured address components rather than the
    Nominatim display_name field.
    """
    parts = []

    def add_part(value):
        if not isinstance(value, str):
            return

        value = value.strip()

        if not value:
            return

        if value.casefold() not in {
            part.casefold() for part in parts
        }:
            parts.append(value)

    add_part(properties.get("name"))

    street = properties.get("street")
    house_number = properties.get("housenumber")

    if street and house_number:
        add_part(f"{house_number} {street}")
    elif street:
        add_part(street)

    # Prefer the most useful locality available.
    locality = (
        properties.get("city")
        or properties.get("town")
        or properties.get("village")
        or properties.get("municipality")
        or properties.get("district")
    )
    add_part(locality)

    add_part(properties.get("suburb"))
    add_part(properties.get("postcode"))
    add_part(properties.get("state"))
    add_part(properties.get("country"))

    return ", ".join(parts)


def _extract_location(feature, clean_address, allowed_country_codes):
    """Validate one Photon feature and convert it to SmartRide's format."""
    if not isinstance(feature, dict):
        raise GeocodingError(
            "The geocoding service returned an invalid location."
        )

    properties = feature.get("properties")
    geometry = feature.get("geometry")

    if not isinstance(properties, dict) or not isinstance(geometry, dict):
        raise GeocodingError(
            "The geocoding service returned invalid location details."
        )

    returned_country = properties.get("countrycode")

    # Photon already receives countrycode filters. This additional
    # check protects against unexpected results when a code is present.
    if (
        isinstance(returned_country, str)
        and returned_country.strip()
        and returned_country.strip().lower() not in allowed_country_codes
    ):
        raise LocationNotFoundError(
            f"No location could be found for '{clean_address}'."
        )

    coordinates = geometry.get("coordinates")

    if (
        not isinstance(coordinates, (list, tuple))
        or len(coordinates) < 2
    ):
        raise GeocodingError(
            "The geocoding service returned invalid coordinates."
        )

    try:
        # GeoJSON coordinate order is longitude, latitude.
        longitude = float(coordinates[0])
        latitude = float(coordinates[1])

        display_name = _format_display_name(properties)

        if (
            not math.isfinite(latitude)
            or not -90 <= latitude <= 90
            or not math.isfinite(longitude)
            or not -180 <= longitude <= 180
            or not display_name
        ):
            raise ValueError("Invalid location data.")

    except (TypeError, ValueError) as error:
        raise GeocodingError(
            "The geocoding service returned invalid coordinates."
        ) from error

    return {
        "latitude": latitude,
        "longitude": longitude,
        "display_name": display_name,
    }


def geocode_address(
    address,
    country_codes="gb",
    timeout=DEFAULT_TIMEOUT,
):
    """
    Convert a user-entered address into geographic coordinates using Photon.

    Returns:
        {
            "latitude": float,
            "longitude": float,
            "display_name": str
        }

    Raises:
        ValueError: Invalid input.
        LocationNotFoundError: No matching location found.
        GeocodingConfigurationError: Missing or invalid configuration.
        GeocodingError: Network or response failure.
    """
    if not isinstance(address, str) or not address.strip():
        raise ValueError("A valid address is required.")

    clean_address = address.strip()

    if len(clean_address) > 255:
        raise ValueError("Address must be 255 characters or fewer.")

    normalised_country_codes = _normalise_country_codes(country_codes)

    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        raise ValueError("Timeout must be a positive number.")

    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Timeout must be a positive number.")

    cache_key = (
        clean_address.casefold(),
        normalised_country_codes,
    )

    with _cache_lock:
        cached_result = _cache.get(cache_key)

    if cached_result is not None:
        return cached_result.copy()

    endpoint, user_agent = _get_configuration()

    # Photon accepts repeated countrycode parameters.
    params = [
        ("q", clean_address),
        ("limit", str(DEFAULT_RESULT_LIMIT)),
        ("lang", "en"),
    ]

    for country_code in normalised_country_codes:
        params.append(("countrycode", country_code.upper()))

    headers = {
        "User-Agent": user_agent,
        "Accept": "application/json",
        "Accept-Language": "en-GB,en",
    }

    try:
        _wait_for_rate_limit()

        response = requests.get(
            endpoint,
            params=params,
            headers=headers,
            timeout=timeout,
        )

        response.raise_for_status()
        data = response.json()

    except requests.exceptions.RequestException as error:
        status_code = getattr(
            getattr(error, "response", None),
            "status_code",
            None,
        )

        if status_code == 429:
            message = (
                "The location service is busy. "
                "Please wait a moment and try again."
            )
        elif status_code and status_code >= 500:
            message = (
                "The location service is temporarily unavailable."
            )
        else:
            message = "Unable to contact the location service."

        raise GeocodingError(message) from error

    except (ValueError, TypeError) as error:
        raise GeocodingError(
            "The geocoding service returned an invalid response."
        ) from error

    if not isinstance(data, dict):
        raise GeocodingError(
            "The geocoding service returned an unexpected response."
        )

    features = data.get("features")

    if not isinstance(features, list):
        raise GeocodingError(
            "The geocoding service returned an unexpected response."
        )

    if not features:
        raise LocationNotFoundError(
            f"No location could be found for '{clean_address}'."
        )

    location = _extract_location(
        features[0],
        clean_address,
        normalised_country_codes,
    )

    with _cache_lock:
        _cache[cache_key] = location.copy()

    return location


def clear_geocoding_cache():
    """Clear cached results, primarily for automated tests."""
    with _cache_lock:
        _cache.clear()