"""Tests for SmartRide's server-side Geoapify geocoding integration."""

from unittest.mock import Mock

import pytest
import requests

from services import geocoding
from services.geocoding import (
    GeocodingConfigurationError,
    GeocodingError,
    LocationNotFoundError,
    autocomplete_locations,
    clear_geocoding_cache,
    geocode_address,
    reverse_geocode_coordinates,
)


class FakeResponse:
    def __init__(self, payload=None, status_code=200, json_error=None):
        self.payload = payload if payload is not None else {"results": []}
        self.status_code = status_code
        self.ok = 200 <= status_code < 400
        self.json_error = json_error

    def json(self):
        if self.json_error:
            raise self.json_error
        return self.payload


def geo_result(**overrides):
    result = {
        "name": "Edinburgh Napier University - Merchiston Campus",
        "country": "United Kingdom",
        "country_code": "gb",
        "state": "Scotland",
        "city": "City of Edinburgh",
        "postcode": "EH10 5DT",
        "street": "Colinton Road",
        "housenumber": "10",
        "lat": 55.9332295,
        "lon": -3.2139792,
        "formatted": (
            "Edinburgh Napier University - Merchiston Campus, "
            "10 Colinton Road, Edinburgh, EH10 5DT, United Kingdom"
        ),
        "result_type": "amenity",
        "category": "education.university",
    }
    result.update(overrides)
    return result


@pytest.fixture(autouse=True)
def reset_geocoding_state(monkeypatch):
    clear_geocoding_cache()
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-geoapify-key")
    yield
    clear_geocoding_cache()


def mock_get(monkeypatch, payload=None, status_code=200, json_error=None):
    response = FakeResponse(payload, status_code, json_error)
    get = Mock(return_value=response)
    monkeypatch.setattr(geocoding.requests, "get", get)
    return get


def test_geocode_address_success(monkeypatch):
    get = mock_get(monkeypatch, {"results": [geo_result()]})

    result = geocode_address("Edinburgh Napier University")

    assert result["latitude"] == pytest.approx(55.9332295)
    assert result["longitude"] == pytest.approx(-3.2139792)
    assert "Merchiston Campus" in result["display_name"]
    args, kwargs = get.call_args
    assert args[0].endswith("/search")
    assert kwargs["params"]["text"] == "Edinburgh Napier University"
    assert kwargs["params"]["filter"] == "countrycode:gb"
    assert kwargs["params"]["apiKey"] == "test-geoapify-key"


def test_geocode_address_uses_geoapify_configuration(monkeypatch):
    get = mock_get(monkeypatch, {"results": [geo_result()]})

    geocode_address("Merchiston Campus")

    assert get.call_args.args[0] == "https://api.geoapify.com/v1/geocode/search"


def test_geocode_address_uses_cache(monkeypatch):
    get = mock_get(monkeypatch, {"results": [geo_result()]})

    first = geocode_address("Edinburgh Napier University")
    second = geocode_address("Edinburgh Napier University")

    assert first == second
    assert get.call_count == 1


def test_geocode_address_cache_ignores_case_and_outer_spaces(monkeypatch):
    get = mock_get(monkeypatch, {"results": [geo_result()]})

    first = geocode_address("Edinburgh Napier University")
    second = geocode_address("  EDINBURGH NAPIER UNIVERSITY  ")

    assert first == second
    assert get.call_count == 1


def test_geocode_address_returns_copy_of_cached_result(monkeypatch):
    mock_get(monkeypatch, {"results": [geo_result()]})
    first = geocode_address("Edinburgh Napier University")
    first["display_name"] = "changed"

    second = geocode_address("Edinburgh Napier University")

    assert second["display_name"] != "changed"


@pytest.mark.parametrize("address", ["", "   ", None, 123])
def test_geocode_address_rejects_invalid_address(address):
    with pytest.raises(ValueError):
        geocode_address(address)


def test_geocode_address_rejects_address_over_255_characters():
    with pytest.raises(ValueError, match="255"):
        geocode_address("x" * 256)


def test_geocode_address_requires_geoapify_api_key(monkeypatch):
    monkeypatch.delenv("GEOAPIFY_API_KEY")

    with pytest.raises(GeocodingConfigurationError, match="GEOAPIFY_API_KEY"):
        geocode_address("Edinburgh")


def test_geocode_address_rejects_placeholder_api_key(monkeypatch):
    monkeypatch.setenv("GEOAPIFY_API_KEY", "YOUR_GEOAPIFY_API_KEY")

    with pytest.raises(GeocodingConfigurationError):
        geocode_address("Edinburgh")


def test_geocode_address_rejects_blank_country_code():
    with pytest.raises(ValueError, match="country code"):
        geocode_address("Edinburgh", country_codes=" ")


def test_geocode_address_rejects_invalid_country_code():
    with pytest.raises(ValueError, match="two-letter"):
        geocode_address("Edinburgh", country_codes="great-britain")


def test_geocode_address_supports_multiple_country_codes(monkeypatch):
    get = mock_get(monkeypatch, {"results": [geo_result()]})

    geocode_address("Edinburgh", country_codes="gb,ie")

    assert get.call_args.kwargs["params"]["filter"] == "countrycode:gb,ie"


def test_geocode_address_handles_no_results(monkeypatch):
    mock_get(monkeypatch, {"results": []})

    with pytest.raises(LocationNotFoundError):
        geocode_address("A place that does not exist")


def test_geocode_address_handles_network_failure(monkeypatch):
    get = Mock(side_effect=requests.exceptions.ConnectionError("offline"))
    monkeypatch.setattr(geocoding.requests, "get", get)

    with pytest.raises(GeocodingError, match="Unable to contact") as exc:
        geocode_address("Edinburgh")
    assert exc.value.__cause__ is None


def test_geocode_address_handles_timeout(monkeypatch):
    get = Mock(side_effect=requests.exceptions.Timeout("slow"))
    monkeypatch.setattr(geocoding.requests, "get", get)

    with pytest.raises(GeocodingError, match="timed out"):
        geocode_address("Edinburgh")


@pytest.mark.parametrize("status_code", [401, 403])
def test_geocode_address_handles_rejected_api_key(monkeypatch, status_code):
    mock_get(monkeypatch, status_code=status_code)

    with pytest.raises(GeocodingConfigurationError, match="rejected"):
        geocode_address("Edinburgh")


def test_geocode_address_handles_rate_limit(monkeypatch):
    mock_get(monkeypatch, status_code=429)

    with pytest.raises(GeocodingError, match="busy"):
        geocode_address("Edinburgh")


def test_geocode_address_handles_server_error(monkeypatch):
    mock_get(monkeypatch, status_code=503)

    with pytest.raises(GeocodingError, match="temporarily unavailable"):
        geocode_address("Edinburgh")


def test_geocode_address_handles_invalid_json(monkeypatch):
    mock_get(monkeypatch, json_error=ValueError("not json"))

    with pytest.raises(GeocodingError, match="invalid response"):
        geocode_address("Edinburgh")


def test_geocode_address_handles_unexpected_response(monkeypatch):
    mock_get(monkeypatch, {"unexpected": []})

    with pytest.raises(GeocodingError, match="unexpected response"):
        geocode_address("Edinburgh")


@pytest.mark.parametrize(
    "lat,lon",
    [(95, -3.2), (55.9, 200), (float("nan"), -3.2), (55.9, float("inf")), ("bad", -3.2)],
)
def test_geocode_address_rejects_invalid_coordinates(monkeypatch, lat, lon):
    mock_get(monkeypatch, {"results": [geo_result(lat=lat, lon=lon)]})

    with pytest.raises(LocationNotFoundError):
        geocode_address("Edinburgh")


def test_geocode_address_rejects_result_from_wrong_country(monkeypatch):
    mock_get(monkeypatch, {"results": [geo_result(country_code="us", country="United States")]})

    with pytest.raises(LocationNotFoundError):
        geocode_address("Edinburgh")


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), "invalid"])
def test_geocode_address_rejects_invalid_timeout(timeout):
    with pytest.raises(ValueError, match="Timeout"):
        geocode_address("Edinburgh", timeout=timeout)


def test_autocomplete_returns_geojson_features(monkeypatch):
    get = mock_get(monkeypatch, {"results": [geo_result()]})

    result = autocomplete_locations("Edinburgh Napier University")

    assert len(result["features"]) == 1
    feature = result["features"][0]
    assert feature["type"] == "Feature"
    assert feature["geometry"]["coordinates"] == pytest.approx([-3.2139792, 55.9332295])
    assert feature["properties"]["countrycode"] == "gb"
    assert get.call_args.args[0].endswith("/autocomplete")
    assert get.call_args.kwargs["params"]["filter"] == "countrycode:gb"


def test_autocomplete_returns_empty_for_short_query(monkeypatch):
    get = Mock()
    monkeypatch.setattr(geocoding.requests, "get", get)

    assert autocomplete_locations("ab") == {"features": []}
    get.assert_not_called()


def test_autocomplete_rejects_invalid_query():
    with pytest.raises(ValueError):
        autocomplete_locations(" ")


def test_autocomplete_rejects_query_over_150_characters():
    with pytest.raises(ValueError, match="150"):
        autocomplete_locations("x" * 151)


def test_autocomplete_caps_result_limit(monkeypatch):
    get = mock_get(monkeypatch, {"results": []})

    autocomplete_locations("Edinburgh", limit=50)

    assert get.call_args.kwargs["params"]["limit"] == 10


def test_autocomplete_filters_results_outside_allowed_country(monkeypatch):
    mock_get(monkeypatch, {"results": [
        geo_result(country_code="gb"),
        geo_result(country_code="us", country="United States"),
    ]})

    result = autocomplete_locations("Edinburgh")

    assert len(result["features"]) == 1
    assert result["features"][0]["properties"]["countrycode"] == "gb"


def test_autocomplete_handles_unexpected_response(monkeypatch):
    mock_get(monkeypatch, {"features": []})

    with pytest.raises(GeocodingError, match="unexpected response"):
        autocomplete_locations("Edinburgh")


def test_reverse_geocode_returns_geojson_feature(monkeypatch):
    get = mock_get(monkeypatch, {"results": [geo_result()]})

    result = reverse_geocode_coordinates("55.9332295", "-3.2139792")

    assert len(result["features"]) == 1
    assert get.call_args.args[0].endswith("/reverse")
    params = get.call_args.kwargs["params"]
    assert params["lat"] == pytest.approx(55.9332295)
    assert params["lon"] == pytest.approx(-3.2139792)
    assert params["apiKey"] == "test-geoapify-key"


def test_reverse_geocode_returns_empty_when_no_result(monkeypatch):
    mock_get(monkeypatch, {"results": []})

    assert reverse_geocode_coordinates(55.9, -3.2) == {"features": []}


@pytest.mark.parametrize("lat,lon", [(95, 0), (0, 200), ("bad", 0), (float("nan"), 0)])
def test_reverse_geocode_rejects_invalid_coordinates(lat, lon):
    with pytest.raises(ValueError):
        reverse_geocode_coordinates(lat, lon)


def test_reverse_geocode_cache_returns_copy(monkeypatch):
    get = mock_get(monkeypatch, {"results": [geo_result()]})
    first = reverse_geocode_coordinates(55.9332295, -3.2139792)
    first["features"][0]["properties"]["name"] = "changed"

    second = reverse_geocode_coordinates(55.9332295, -3.2139792)

    assert second["features"][0]["properties"]["name"] != "changed"
    assert get.call_count == 1


def test_reverse_geocode_rejects_result_from_wrong_country(monkeypatch):
    mock_get(monkeypatch, {"results": [geo_result(country_code="us", country="United States")]})

    assert reverse_geocode_coordinates(55.9, -3.2) == {"features": []}


def test_clear_geocoding_cache(monkeypatch):
    get = mock_get(monkeypatch, {"results": [geo_result()]})

    geocode_address("Edinburgh Napier University")
    clear_geocoding_cache()
    geocode_address("Edinburgh Napier University")

    assert get.call_count == 2
