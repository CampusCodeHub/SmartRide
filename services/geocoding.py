"""Geoapify-backed geocoding helpers for SmartRide.

The API key is read only on the server from GEOAPIFY_API_KEY. Browser clients
must call the same-origin Flask endpoints rather than Geoapify directly.
"""

import copy
import math
import os
import threading

import requests
from dotenv import load_dotenv

load_dotenv()

GEOCODING_BASE_URL = "https://api.geoapify.com/v1/geocode"
DEFAULT_TIMEOUT = 8
DEFAULT_AUTOCOMPLETE_LIMIT = 6

_cache = {}
_cache_lock = threading.Lock()


class GeocodingError(Exception):
    """Base exception for geocoding failures."""


class LocationNotFoundError(GeocodingError):
    """Raised when the geocoding provider cannot find the requested location."""


class GeocodingConfigurationError(GeocodingError):
    """Raised when Geoapify is not configured correctly."""


def _get_api_key():
    api_key = os.getenv("GEOAPIFY_API_KEY", "").strip()
    if not api_key or api_key.lower() in {"your_api_key", "your_geoapify_api_key"}:
        raise GeocodingConfigurationError(
            "GEOAPIFY_API_KEY is missing or has not been configured."
        )
    return api_key


def _normalise_country_codes(country_codes):
    """Validate and normalise one or more ISO 3166-1 alpha-2 country codes."""
    if not isinstance(country_codes, str) or not country_codes.strip():
        raise ValueError("A valid country code is required.")

    codes = [
        code.strip().lower()
        for code in country_codes.split(",")
        if code.strip()
    ]
    if not codes or any(
        len(code) != 2 or not code.isalpha() or not code.isascii()
        for code in codes
    ):
        raise ValueError("Country codes must be two-letter ISO country codes.")

    return tuple(dict.fromkeys(codes))


def _validated_timeout(timeout):
    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        raise ValueError("Timeout must be a positive number.") from None

    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Timeout must be a positive number.")
    return timeout


def _request_geoapify(endpoint, params, timeout=DEFAULT_TIMEOUT):
    """Call Geoapify without allowing its key or URL into raised exceptions."""
    api_key = _get_api_key()
    timeout = _validated_timeout(timeout)

    request_params = dict(params)
    request_params["apiKey"] = api_key

    try:
        response = requests.get(
            f"{GEOCODING_BASE_URL}/{endpoint}",
            params=request_params,
            headers={
                "Accept": "application/json",
                "Accept-Language": "en-GB,en",
            },
            timeout=(3.05, timeout),
        )
    except requests.exceptions.Timeout:
        raise GeocodingError(
            "The location service timed out. Please try again."
        ) from None
    except requests.exceptions.RequestException:
        # Do not chain the Requests exception: its URL may contain the API key.
        raise GeocodingError(
            "Unable to contact the location service. Please try again."
        ) from None

    status = response.status_code
    if status in (401, 403):
        raise GeocodingConfigurationError(
            "Geoapify rejected the configured API key. Check the Vercel environment variable."
        )
    if status == 429:
        raise GeocodingError(
            "The location service is busy. Please wait a moment and try again."
        )
    if status >= 500:
        raise GeocodingError(
            "The location service is temporarily unavailable."
        )
    if not response.ok:
        raise GeocodingError(
            "The location service could not complete that search."
        )

    try:
        data = response.json()
    except (ValueError, requests.exceptions.JSONDecodeError):
        raise GeocodingError(
            "The location service returned an invalid response."
        ) from None

    if not isinstance(data, dict):
        raise GeocodingError(
            "The location service returned an unexpected response."
        )

    return data


def _result_to_feature(result, allowed_country_codes=None):
    """Convert a Geoapify result to the small GeoJSON shape used by SmartRide."""
    if not isinstance(result, dict):
        return None

    country_code = str(result.get("country_code") or "").strip().lower()
    country_name = str(result.get("country") or "").strip().casefold()

    if allowed_country_codes:
        if country_code:
            if country_code not in allowed_country_codes:
                return None
        elif country_name not in {"united kingdom", "uk"}:
            return None

    try:
        latitude = float(result.get("lat"))
        longitude = float(result.get("lon"))
    except (TypeError, ValueError):
        return None

    if (
        not math.isfinite(latitude)
        or not -90 <= latitude <= 90
        or not math.isfinite(longitude)
        or not -180 <= longitude <= 180
    ):
        return None

    properties = {
        "name": result.get("name"),
        "country": result.get("country"),
        "countrycode": country_code,
        "country_code": country_code,
        "state": result.get("state"),
        "city": result.get("city"),
        "town": result.get("town"),
        "village": result.get("village"),
        "municipality": result.get("municipality"),
        "district": result.get("district"),
        "suburb": result.get("suburb"),
        "postcode": result.get("postcode"),
        "street": result.get("street"),
        "housenumber": result.get("housenumber"),
        "formatted": result.get("formatted"),
        "address_line1": result.get("address_line1"),
        "address_line2": result.get("address_line2"),
        "result_type": result.get("result_type"),
        "category": result.get("category"),
    }

    return {
        "type": "Feature",
        "properties": properties,
        "geometry": {
            "type": "Point",
            # GeoJSON requires longitude first, latitude second.
            "coordinates": [longitude, latitude],
        },
    }


def _display_name(result):
    formatted = result.get("formatted")
    if isinstance(formatted, str) and formatted.strip():
        return formatted.strip()

    parts = []
    name = result.get("name")
    if isinstance(name, str) and name.strip():
        parts.append(name.strip())

    street = result.get("street")
    house_number = result.get("housenumber")
    if street and house_number:
        street_part = f"{house_number} {street}"
    else:
        street_part = street

    if isinstance(street_part, str) and street_part.strip():
        parts.append(street_part.strip())

    for key in ("city", "town", "village", "suburb", "postcode", "state", "country"):
        value = result.get(key)
        if isinstance(value, str) and value.strip():
            if value.casefold() not in {part.casefold() for part in parts}:
                parts.append(value.strip())

    return ", ".join(parts)


def geocode_address(address, country_codes="gb", timeout=DEFAULT_TIMEOUT):
    """Resolve a full address to latitude, longitude and a display label."""
    if not isinstance(address, str) or not address.strip():
        raise ValueError("A valid address is required.")

    clean_address = address.strip()
    if len(clean_address) > 255:
        raise ValueError("Address must be 255 characters or fewer.")

    allowed_codes = _normalise_country_codes(country_codes)
    timeout = _validated_timeout(timeout)

    cache_key = ("forward", clean_address.casefold(), allowed_codes)
    with _cache_lock:
        cached = _cache.get(cache_key)
    if cached is not None:
        return cached.copy()

    data = _request_geoapify(
        "search",
        {
            "text": clean_address,
            "limit": 1,
            "lang": "en",
            "format": "json",
            "filter": f"countrycode:{','.join(allowed_codes)}",
        },
        timeout=timeout,
    )

    results = data.get("results")
    if not isinstance(results, list):
        raise GeocodingError(
            "The geocoding service returned an unexpected response."
        )
    if not results:
        raise LocationNotFoundError(
            f"No location could be found for '{clean_address}'."
        )

    result = results[0]
    feature = _result_to_feature(result, allowed_codes)
    if feature is None:
        raise LocationNotFoundError(
            f"No location could be found for '{clean_address}'."
        )

    coordinates = feature["geometry"]["coordinates"]
    location = {
        "latitude": coordinates[1],
        "longitude": coordinates[0],
        "display_name": _display_name(result),
    }
    if not location["display_name"]:
        raise GeocodingError(
            "The geocoding service returned an unreadable address."
        )

    with _cache_lock:
        if len(_cache) > 500:
            _cache.clear()
        _cache[cache_key] = location.copy()

    return location


def autocomplete_locations(query, country_codes="gb", limit=DEFAULT_AUTOCOMPLETE_LIMIT,
                           timeout=DEFAULT_TIMEOUT):
    """Return address suggestions as GeoJSON features for the browser UI."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("A location search query is required.")

    clean_query = query.strip()
    if len(clean_query) < 3:
        return {"features": []}
    if len(clean_query) > 150:
        raise ValueError("Location search must be 150 characters or fewer.")

    allowed_codes = _normalise_country_codes(country_codes)

    try:
        limit = int(limit)
    except (TypeError, ValueError):
        raise ValueError("Result limit must be between 1 and 10.") from None
    limit = max(1, min(limit, 10))

    data = _request_geoapify(
        "autocomplete",
        {
            "text": clean_query,
            "limit": limit,
            "lang": "en",
            "format": "json",
            "filter": f"countrycode:{','.join(allowed_codes)}",
        },
        timeout=timeout,
    )

    results = data.get("results")
    if not isinstance(results, list):
        raise GeocodingError(
            "The autocomplete service returned an unexpected response."
        )

    features = []
    for result in results:
        feature = _result_to_feature(result, allowed_codes)
        if feature is not None:
            features.append(feature)

    return {"features": features}


def reverse_geocode_coordinates(latitude, longitude, country_codes="gb",
                                timeout=DEFAULT_TIMEOUT):
    """Convert device coordinates into one readable location result."""
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        raise ValueError("Valid latitude and longitude are required.") from None

    if (
        not math.isfinite(latitude)
        or not -90 <= latitude <= 90
        or not math.isfinite(longitude)
        or not -180 <= longitude <= 180
    ):
        raise ValueError("The supplied coordinates are outside valid ranges.")

    allowed_codes = _normalise_country_codes(country_codes)
    timeout = _validated_timeout(timeout)

    # Round coordinates for caching, while retaining sufficient precision.
    cache_key = ("reverse", round(latitude, 5), round(longitude, 5), allowed_codes)
    with _cache_lock:
        cached = _cache.get(cache_key)
    if cached is not None:
        return {"features": [copy.deepcopy(cached)]}

    data = _request_geoapify(
        "reverse",
        {
            "lat": latitude,
            "lon": longitude,
            "limit": 1,
            "lang": "en",
            "format": "json",
        },
        timeout=timeout,
    )

    results = data.get("results")
    if not isinstance(results, list):
        raise GeocodingError(
            "The reverse geocoding service returned an unexpected response."
        )

    features = []
    if results:
        feature = _result_to_feature(results[0], allowed_codes)
        if feature is not None:
            features.append(feature)

    if features:
        with _cache_lock:
            if len(_cache) > 500:
                _cache.clear()
            _cache[cache_key] = copy.deepcopy(features[0])

    return {"features": [copy.deepcopy(feature) for feature in features]}


def clear_geocoding_cache():
    """Clear cached results, primarily for automated tests."""
    with _cache_lock:
        _cache.clear()
