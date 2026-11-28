from unittest.mock import MagicMock, patch

import pytest
import requests

from services.geocoding import (
    GeocodingConfigurationError,
    GeocodingError,
    LocationNotFoundError,
    clear_geocoding_cache,
    geocode_address,
)


@pytest.fixture(autouse=True)
def reset_geocoding_state(monkeypatch):
    """Reset cache and environment before every test."""
    clear_geocoding_cache()

    monkeypatch.setenv(
        "NOMINATIM_USER_AGENT",
        "SmartRide/1.0 (contact: test@example.com)",
    )

    monkeypatch.delenv("PHOTON_USER_AGENT", raising=False)

    monkeypatch.setenv(
        "PHOTON_URL",
        "https://photon.komoot.io/api/",
    )

    with patch("services.geocoding._wait_for_rate_limit"):
        yield

    clear_geocoding_cache()


def mock_successful_response():
    """Create a realistic Photon GeoJSON response."""
    response = MagicMock()

    response.json.return_value = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [-3.1889, 55.9521],
                },
                "properties": {
                    "name": "Edinburgh Waverley",
                    "city": "Edinburgh",
                    "state": "Scotland",
                    "country": "United Kingdom",
                    "countrycode": "GB",
                    "postcode": "EH1",
                    "osm_key": "railway",
                    "osm_value": "station",
                },
            }
        ],
    }

    response.raise_for_status.return_value = None

    return response


def test_geocode_address_success():
    response = mock_successful_response()

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ) as mock_get:

        result = geocode_address("Edinburgh Waverley")

    assert result == {
        "latitude": 55.9521,
        "longitude": -3.1889,
        "display_name": (
            "Edinburgh Waverley, Edinburgh, EH1, "
            "Scotland, United Kingdom"
        ),
    }

    mock_get.assert_called_once()

    args, kwargs = mock_get.call_args

    assert args[0] == "https://photon.komoot.io/api/"

    params = dict(kwargs["params"])

    assert params["q"] == "Edinburgh Waverley"
    assert params["limit"] == "1"
    assert params["lang"] == "en"
    assert params["countrycode"] == "GB"

    assert kwargs["headers"]["User-Agent"] == (
        "SmartRide/1.0 (contact: test@example.com)"
    )

    assert kwargs["headers"]["Accept"] == "application/json"
    assert kwargs["timeout"] == 10


def test_geocode_address_uses_photon_configuration(monkeypatch):
    monkeypatch.setenv(
        "PHOTON_URL",
        "https://custom-photon.example/api/",
    )

    response = mock_successful_response()

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ) as mock_get:

        geocode_address("Edinburgh Waverley")

    assert mock_get.call_args.args[0] == (
        "https://custom-photon.example/api/"
    )


def test_geocode_address_prefers_photon_user_agent(monkeypatch):
    monkeypatch.setenv(
        "PHOTON_USER_AGENT",
        "SmartRide/2.0 (contact: support@example.com)",
    )

    response = mock_successful_response()

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ) as mock_get:

        geocode_address("Edinburgh Waverley")

    assert mock_get.call_args.kwargs["headers"]["User-Agent"] == (
        "SmartRide/2.0 (contact: support@example.com)"
    )


def test_geocode_address_uses_cache():
    response = mock_successful_response()

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ) as mock_get:

        first_result = geocode_address("Edinburgh Waverley")
        second_result = geocode_address("Edinburgh Waverley")

    assert first_result == second_result
    mock_get.assert_called_once()


def test_geocode_address_cache_ignores_case_and_outer_spaces():
    response = mock_successful_response()

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ) as mock_get:

        first_result = geocode_address("Edinburgh Waverley")
        second_result = geocode_address(" edinburgh waverley ")

    assert first_result == second_result
    mock_get.assert_called_once()


def test_geocode_address_returns_copy_of_cached_result():
    response = mock_successful_response()

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        first_result = geocode_address("Edinburgh Waverley")
        first_result["display_name"] = "Changed value"

        second_result = geocode_address("Edinburgh Waverley")

    assert second_result["display_name"] == (
        "Edinburgh Waverley, Edinburgh, EH1, "
        "Scotland, United Kingdom"
    )


@pytest.mark.parametrize(
    "address",
    [
        "",
        " ",
        None,
        123,
    ],
)
def test_geocode_address_rejects_invalid_address(address):
    with pytest.raises(ValueError, match="valid address"):
        geocode_address(address)


def test_geocode_address_rejects_address_over_255_characters():
    with pytest.raises(ValueError, match="255 characters"):
        geocode_address("A" * 256)


def test_geocode_address_requires_user_agent(monkeypatch):
    monkeypatch.delenv("PHOTON_USER_AGENT", raising=False)
    monkeypatch.delenv("NOMINATIM_USER_AGENT", raising=False)

    with pytest.raises(
        GeocodingConfigurationError,
        match="PHOTON_USER_AGENT",
    ):
        geocode_address("Edinburgh Waverley")


def test_geocode_address_rejects_placeholder_user_agent(monkeypatch):
    monkeypatch.setenv(
        "NOMINATIM_USER_AGENT",
        "SmartRide/1.0 (contact: YOUR_REAL_CONTACT_EMAIL)",
    )

    with pytest.raises(
        GeocodingConfigurationError,
        match="placeholder",
    ):
        geocode_address("Edinburgh Waverley")


def test_geocode_address_rejects_invalid_endpoint(monkeypatch):
    monkeypatch.setenv(
        "PHOTON_URL",
        "ftp://invalid.example/api/",
    )

    with pytest.raises(
        GeocodingConfigurationError,
        match="HTTP or HTTPS",
    ):
        geocode_address("Edinburgh Waverley")


def test_geocode_address_rejects_blank_country_code():
    with pytest.raises(ValueError, match="country code"):
        geocode_address(
            "Edinburgh Waverley",
            country_codes=" ",
        )


def test_geocode_address_rejects_invalid_country_code():
    with pytest.raises(ValueError, match="two-letter"):
        geocode_address(
            "Edinburgh Waverley",
            country_codes="great-britain",
        )


def test_geocode_address_supports_multiple_country_codes():
    response = mock_successful_response()

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ) as mock_get:

        geocode_address(
            "Edinburgh Waverley",
            country_codes="gb,ie",
        )

    params = mock_get.call_args.kwargs["params"]

    country_values = [
        value
        for key, value in params
        if key == "countrycode"
    ]

    assert country_values == ["GB", "IE"]


def test_geocode_address_handles_no_results():
    response = MagicMock()
    response.json.return_value = {
        "type": "FeatureCollection",
        "features": [],
    }
    response.raise_for_status.return_value = None

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(LocationNotFoundError):
            geocode_address("Unknown fictional location")


def test_geocode_address_handles_network_failure():
    with patch(
        "services.geocoding.requests.get",
        side_effect=requests.exceptions.Timeout,
    ):

        with pytest.raises(
            GeocodingError,
            match="Unable to contact",
        ):
            geocode_address("Edinburgh Waverley")


def test_geocode_address_handles_http_error():
    response = MagicMock()
    response.raise_for_status.side_effect = (
        requests.exceptions.HTTPError("Service unavailable")
    )

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(
            GeocodingError,
            match="Unable to contact",
        ):
            geocode_address("Edinburgh Waverley")


def test_geocode_address_handles_rate_limit():
    response = MagicMock()

    http_error = requests.exceptions.HTTPError(
        "Too many requests"
    )
    http_error.response = MagicMock()
    http_error.response.status_code = 429

    response.raise_for_status.side_effect = http_error

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(
            GeocodingError,
            match="location service is busy",
        ):
            geocode_address("Edinburgh Waverley")


def test_geocode_address_handles_server_error():
    response = MagicMock()

    http_error = requests.exceptions.HTTPError(
        "Server error"
    )
    http_error.response = MagicMock()
    http_error.response.status_code = 503

    response.raise_for_status.side_effect = http_error

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(
            GeocodingError,
            match="temporarily unavailable",
        ):
            geocode_address("Edinburgh Waverley")


def test_geocode_address_handles_invalid_json():
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.side_effect = ValueError("Invalid JSON")

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(
            GeocodingError,
            match="invalid response",
        ):
            geocode_address("Edinburgh Waverley")


def test_geocode_address_handles_unexpected_response():
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = []

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(
            GeocodingError,
            match="unexpected response",
        ):
            geocode_address("Edinburgh Waverley")


@pytest.mark.parametrize(
    ("longitude", "latitude"),
    [
        (-3.1889, 95),
        (200, 55.9521),
        (float("nan"), 55.9521),
        (-3.1889, float("inf")),
        ("invalid", 55.9521),
    ],
)
def test_geocode_address_rejects_invalid_coordinates(
    longitude,
    latitude,
):
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [longitude, latitude],
                },
                "properties": {
                    "name": "Test location",
                    "countrycode": "GB",
                },
            }
        ],
    }

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(
            GeocodingError,
            match="invalid coordinates",
        ):
            geocode_address("Test location")


def test_geocode_address_handles_missing_geometry():
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "name": "Test location",
                    "countrycode": "GB",
                },
            }
        ],
    }

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(
            GeocodingError,
            match="invalid location details",
        ):
            geocode_address("Test location")


def test_geocode_address_handles_missing_place_name():
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [-3.1889, 55.9521],
                },
                "properties": {
                    "countrycode": "GB",
                },
            }
        ],
    }

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(
            GeocodingError,
            match="invalid coordinates",
        ):
            geocode_address("Test location")


def test_geocode_address_rejects_result_from_wrong_country():
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [13.405, 52.52],
                },
                "properties": {
                    "name": "Berlin",
                    "country": "Germany",
                    "countrycode": "DE",
                },
            }
        ],
    }

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ):

        with pytest.raises(LocationNotFoundError):
            geocode_address("Berlin", country_codes="gb")


@pytest.mark.parametrize(
    "timeout",
    [
        0,
        -1,
        float("inf"),
        "invalid",
    ],
)
def test_geocode_address_rejects_invalid_timeout(timeout):
    with pytest.raises(ValueError, match="positive number"):
        geocode_address(
            "Edinburgh Waverley",
            timeout=timeout,
        )


def test_clear_geocoding_cache():
    response = mock_successful_response()

    with patch(
        "services.geocoding.requests.get",
        return_value=response,
    ) as mock_get:

        geocode_address("Edinburgh Waverley")
        clear_geocoding_cache()
        geocode_address("Edinburgh Waverley")

    assert mock_get.call_count == 2