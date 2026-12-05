from datetime import date, timedelta
from unittest.mock import MagicMock, patch
from html import unescape


import pytest

from app import app
from services.geocoding import (
    GeocodingError,
    LocationNotFoundError,
)


@pytest.fixture
def client():
    app.config["TESTING"] = True

    with app.test_client() as test_client:
        yield test_client


def valid_journey_data():
    return {
        "origin": "Edinburgh Waverley",
        "destination": "Edinburgh Napier University",
        "travel_date": (
            date.today() + timedelta(days=1)
        ).isoformat(),
        "departure_time": "09:30",
        "max_detour": "15",
        "passengers": "2",
    }


def mock_authenticated_user():
    return {
        "id": 42,
        "clerk_user_id": "user_test123",
        "display_name": "Test Student",
        "email": "student@example.com",
        "university": "Edinburgh Napier University",
        "verification_status": "pending",
        "account_status": "active",
    }


def mock_geocoding_results():
    return [
        {
            "latitude": 55.9521,
            "longitude": -3.1889,
            "display_name": "Edinburgh Waverley, Edinburgh",
        },
        {
            "latitude": 55.9225,
            "longitude": -3.1722,
            "display_name": "Edinburgh Napier University, Edinburgh",
        },
    ]


def test_homepage_loads(client):
    response = client.get("/")

    assert response.status_code == 200
    assert b"SmartRide" in response.data


def test_find_ride_page_loads(client):
    response = client.get("/find-ride")

    assert response.status_code == 200
    assert b"Your journey details" in response.data


def test_health_endpoint(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.get_json() == {
        "application": "SmartRide",
        "status": "healthy",
    }


def test_edit_journey_preserves_values(client):
    response = client.get(
        "/find-ride",
        query_string={
            "origin": "Edinburgh Waverley",
            "destination": "Arthur's Seat",
            "travel_date": "2026-10-24",
            "departure_time": "12:43",
            "max_detour": "5",
            "passengers": "4",
            "edit": "1",
        },
    )

    assert response.status_code == 200
    assert b'value="Edinburgh Waverley"' in response.data
    assert b'value="Arthur&#39;s Seat"' in response.data
    assert b'value="12:43"' in response.data
    assert b'value="2026-10-24"' in response.data


def test_find_ride_rejects_missing_locations(client):
    response = client.get(
        "/find-ride",
        query_string={
            "origin": "",
            "destination": "",
            "travel_date": (
                date.today() + timedelta(days=1)
            ).isoformat(),
            "departure_time": "12:43",
            "max_detour": "5",
            "passengers": "4",
        },
    )

    assert response.status_code == 400
    assert b"Starting location and destination are required." in response.data


def test_find_ride_rejects_past_date(client):
    response = client.get(
        "/find-ride",
        query_string={
            "origin": "Edinburgh Waverley",
            "destination": "Arthur's Seat",
            "travel_date": "2020-01-01",
            "departure_time": "12:43",
            "max_detour": "5",
            "passengers": "4",
        },
    )

    assert response.status_code == 400
    assert b"Travel date cannot be in the past." in response.data


def test_find_ride_rejects_invalid_passenger_count(client):
    response = client.get(
        "/find-ride",
        query_string={
            "origin": "Edinburgh Waverley",
            "destination": "Arthur's Seat",
            "travel_date": (
                date.today() + timedelta(days=1)
            ).isoformat(),
            "departure_time": "12:43",
            "max_detour": "5",
            "passengers": "10",
        },
    )

    assert response.status_code == 400
    assert b"Please select a valid passenger count." in response.data


def test_db_health_endpoint_success(client):
    mock_connection = MagicMock()
    mock_cursor = MagicMock()
    mock_connection.cursor.return_value.__enter__.return_value = mock_cursor
    mock_cursor.fetchone.return_value = {"database_name": "test"}

    with patch("app.get_db_connection", return_value=mock_connection):
        response = client.get("/db-health")

    assert response.status_code == 200
    assert response.get_json() == {
        "application": "SmartRide",
        "database_status": "connected",
        "database": "test",
    }

    mock_cursor.execute.assert_called_once_with(
        "SELECT DATABASE() AS database_name"
    )
    mock_connection.close.assert_called_once()


def test_db_health_endpoint_failure(client):
    with patch(
        "app.get_db_connection",
        side_effect=Exception("Simulated database failure"),
    ):
        response = client.get("/db-health")

    assert response.status_code == 503
    assert response.get_json() == {
        "application": "SmartRide",
        "database_status": "unavailable",
    }


def test_find_ride_post_requires_sign_in(client):
    with patch(
        "app.get_authenticated_clerk_user_id",
        return_value=None,
    ) as mock_auth:
        response = client.post(
            "/find-ride",
            data=valid_journey_data(),
        )

    assert response.status_code == 401
    assert b"Please sign in before submitting a journey." in response.data
    mock_auth.assert_called_once()


def test_find_ride_post_rejects_authentication_failure(client):
    with patch(
        "app.get_authenticated_clerk_user_id",
        side_effect=Exception("Authentication failure"),
    ):
        response = client.post(
            "/find-ride",
            data=valid_journey_data(),
        )

    assert response.status_code == 401
    assert b"Unable to verify your account" in response.data


def test_find_ride_post_requires_existing_profile(client):
    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=None,
        ),
    ):
        response = client.post(
            "/find-ride",
            data=valid_journey_data(),
        )

    assert response.status_code == 403
    assert b"complete your SmartRide profile" in response.data


def test_find_ride_post_rejects_inactive_account(client):
    inactive_user = mock_authenticated_user()
    inactive_user["account_status"] = "suspended"

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=inactive_user,
        ),
    ):
        response = client.post(
            "/find-ride",
            data=valid_journey_data(),
        )

    assert response.status_code == 403
    assert b"account is not currently active" in response.data


def test_find_ride_post_saves_authenticated_journey(client):
    user = mock_authenticated_user()
    locations = mock_geocoding_results()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.geocode_address",
            side_effect=locations,
        ) as mock_geocode,
        patch(
            "app.create_ride_request",
            return_value=101,
        ) as mock_create,
    ):
        response = client.post(
            "/find-ride",
            data=valid_journey_data(),
        )

    assert response.status_code == 201
    assert b"Journey saved!" in response.data
    assert b"Request #101 saved successfully." in response.data

    assert mock_geocode.call_count == 2

    mock_create.assert_called_once_with(
        passenger_id=42,
        origin="Edinburgh Waverley",
        destination="Edinburgh Napier University",
        origin_latitude=55.9521,
        origin_longitude=-3.1889,
        destination_latitude=55.9225,
        destination_longitude=-3.1722,
        travel_date=(
            date.today() + timedelta(days=1)
        ).isoformat(),
        departure_time="09:30",
        passenger_count=2,
        max_detour_minutes=15,
    )


def test_find_ride_post_handles_unknown_location(client):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.geocode_address",
            side_effect=LocationNotFoundError("Not found"),
        ),
        patch("app.create_ride_request") as mock_create,
    ):
        response = client.post(
            "/find-ride",
            data=valid_journey_data(),
        )

    assert response.status_code == 400
    response_text = unescape(response.get_data(as_text=True)).lower()
    assert "couldn't find one of those locations" in response_text
    mock_create.assert_not_called()


def test_find_ride_post_handles_geocoding_service_failure(client):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.geocode_address",
            side_effect=GeocodingError("Service unavailable"),
        ),
        patch("app.create_ride_request") as mock_create,
    ):
        response = client.post(
            "/find-ride",
            data=valid_journey_data(),
        )

    assert response.status_code == 503
    assert b"temporarily unavailable" in response.data
    mock_create.assert_not_called()


def test_find_ride_post_handles_database_failure(client):
    user = mock_authenticated_user()
    locations = mock_geocoding_results()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.geocode_address",
            side_effect=locations,
        ),
        patch(
            "app.create_ride_request",
            side_effect=Exception("Database failure"),
        ),
    ):
        response = client.post(
            "/find-ride",
            data=valid_journey_data(),
        )

    assert response.status_code == 500
    response_text = unescape(response.get_data(as_text=True)).lower()
    assert "couldn't save your journey" in response_text


def test_find_ride_post_rejects_invalid_data_before_authentication(client):
    journey = valid_journey_data()
    journey["passengers"] = "10"

    with patch("app.get_authenticated_clerk_user_id") as mock_auth:
        response = client.post(
            "/find-ride",
            data=journey,
        )

    assert response.status_code == 400
    assert b"Please select a valid passenger count." in response.data
    mock_auth.assert_not_called()


# ---------------------------------------------------------------------------
# Driver ride-offer route tests
# ---------------------------------------------------------------------------

def valid_ride_offer_data():
    return {
        "origin": "Edinburgh Waverley",
        "destination": "Edinburgh Napier University",
        "travel_date": (
            date.today() + timedelta(days=1)
        ).isoformat(),
        "departure_time": "09:30",
        "available_seats": "3",
        "max_detour": "15",
        "estimated_total_cost": "60.00",
    }


def test_offer_ride_page_loads(client):
    response = client.get("/offer-ride")

    assert response.status_code == 200
    assert b"Create a ride offer" in response.data
    assert b"Publish ride offer" in response.data


def test_offer_ride_post_requires_sign_in(client):
    with patch(
        "app.get_authenticated_clerk_user_id",
        return_value=None,
    ) as mock_auth:
        response = client.post(
            "/offer-ride",
            data=valid_ride_offer_data(),
        )

    assert response.status_code == 401
    mock_auth.assert_called_once()


def test_offer_ride_post_rejects_authentication_failure(client):
    with patch(
        "app.get_authenticated_clerk_user_id",
        side_effect=Exception("Authentication failure"),
    ):
        response = client.post(
            "/offer-ride",
            data=valid_ride_offer_data(),
        )

    assert response.status_code == 401


def test_offer_ride_post_requires_existing_profile(client):
    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=None,
        ),
        patch("app.geocode_address") as mock_geocode,
        patch("app.create_ride_offer") as mock_create,
    ):
        response = client.post(
            "/offer-ride",
            data=valid_ride_offer_data(),
        )

    assert response.status_code == 403
    mock_geocode.assert_not_called()
    mock_create.assert_not_called()


def test_offer_ride_post_rejects_inactive_account(client):
    inactive_user = mock_authenticated_user()
    inactive_user["account_status"] = "suspended"

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=inactive_user,
        ),
        patch("app.geocode_address") as mock_geocode,
        patch("app.create_ride_offer") as mock_create,
    ):
        response = client.post(
            "/offer-ride",
            data=valid_ride_offer_data(),
        )

    assert response.status_code == 403
    mock_geocode.assert_not_called()
    mock_create.assert_not_called()


def test_offer_ride_post_allows_pending_verification(client):
    from decimal import Decimal
    user = mock_authenticated_user()
    assert user["verification_status"] == "pending"

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.geocode_address",
            side_effect=mock_geocoding_results(),
        ),
        patch(
            "app.create_ride_offer",
            return_value=202,
        ) as mock_create,
    ):
        response = client.post(
            "/offer-ride",
            data=valid_ride_offer_data(),
        )

    assert response.status_code == 201
    assert b"Ride offer confirmed!" in response.data
    assert b"Ride offer #202 saved successfully." in response.data

    mock_create.assert_called_once_with(
        driver_id=42,
        origin="Edinburgh Waverley",
        destination="Edinburgh Napier University",
        origin_latitude=55.9521,
        origin_longitude=-3.1889,
        destination_latitude=55.9225,
        destination_longitude=-3.1722,
        travel_date=(
            date.today() + timedelta(days=1)
        ).isoformat(),
        departure_time="09:30",
        available_seats=3,
        max_detour_minutes=15,
        estimated_total_cost=Decimal("60.00"),
        currency="GBP",
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("origin", ""),
        ("destination", ""),
        ("travel_date", "2020-01-01"),
        ("travel_date", "not-a-date"),
        ("departure_time", "25:90"),
        ("available_seats", "0"),
        ("available_seats", "6"),
        ("max_detour", "7"),
    ],
)
def test_offer_ride_post_rejects_invalid_data_before_authentication(
    client,
    field,
    value,
):
    offer = valid_ride_offer_data()
    offer[field] = value

    with patch("app.get_authenticated_clerk_user_id") as mock_auth:
        response = client.post(
            "/offer-ride",
            data=offer,
        )

    assert response.status_code == 400
    mock_auth.assert_not_called()


def test_offer_ride_post_handles_unknown_location(client):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.geocode_address",
            side_effect=LocationNotFoundError("Not found"),
        ),
        patch("app.create_ride_offer") as mock_create,
    ):
        response = client.post(
            "/offer-ride",
            data=valid_ride_offer_data(),
        )

    assert response.status_code == 400
    mock_create.assert_not_called()


def test_offer_ride_post_handles_geocoding_service_failure(client):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.geocode_address",
            side_effect=GeocodingError("Service unavailable"),
        ),
        patch("app.create_ride_offer") as mock_create,
    ):
        response = client.post(
            "/offer-ride",
            data=valid_ride_offer_data(),
        )

    assert response.status_code == 503
    mock_create.assert_not_called()


def test_offer_ride_post_handles_database_failure(client):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.geocode_address",
            side_effect=mock_geocoding_results(),
        ),
        patch(
            "app.create_ride_offer",
            side_effect=Exception("Database failure"),
        ),
    ):
        response = client.post(
            "/offer-ride",
            data=valid_ride_offer_data(),
        )

    assert response.status_code == 500


# ---------------------------------------------------------------------------
# Ride cancellation API tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("path", "operation"),
    [
        ("/api/bookings/5/cancel", "app.cancel_ride_booking"),
        ("/api/ride-requests/7/cancel", "app.cancel_ride_request"),
        ("/api/ride-offers/9/cancel", "app.cancel_ride_offer"),
    ],
)
def test_cancellation_routes_require_sign_in(
    client,
    path,
    operation,
):
    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value=None,
        ),
        patch(operation) as mock_cancel,
    ):
        response = client.post(
            path,
            json={"reason": "Change of plans"},
        )

    assert response.status_code == 401
    mock_cancel.assert_not_called()


@pytest.mark.parametrize(
    ("path", "operation", "expected_result", "expected_arguments"),
    [
        (
            "/api/bookings/5/cancel",
            "app.cancel_ride_booking",
            {
                "booking_id": 5,
                "ride_request_id": 7,
                "ride_offer_id": 9,
                "booking_status": "cancelled",
                "request_status": "open",
            },
            {
                "booking_id": 5,
                "passenger_id": 42,
                "reason": "Change of plans",
            },
        ),
        (
            "/api/ride-requests/7/cancel",
            "app.cancel_ride_request",
            {
                "ride_request_id": 7,
                "ride_offer_id": 9,
                "booking_id": 5,
                "request_status": "cancelled",
            },
            {
                "request_id": 7,
                "passenger_id": 42,
                "reason": "Change of plans",
            },
        ),
        (
            "/api/ride-offers/9/cancel",
            "app.cancel_ride_offer",
            {
                "ride_offer_id": 9,
                "offer_status": "cancelled",
                "cancelled_booking_count": 2,
                "reopened_request_count": 2,
                "reserved_seats": 0,
            },
            {
                "offer_id": 9,
                "driver_id": 42,
                "reason": "Change of plans",
            },
        ),
    ],
)
def test_cancellation_routes_success(
    client,
    path,
    operation,
    expected_result,
    expected_arguments,
):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            operation,
            return_value=expected_result,
        ) as mock_cancel,
    ):
        response = client.post(
            path,
            json={"reason": "Change of plans"},
        )

    assert response.status_code == 200

    data = response.get_json()

    assert data["success"] is True
    assert data["cancellation"] == expected_result

    mock_cancel.assert_called_once_with(**expected_arguments)


@pytest.mark.parametrize(
    ("path", "operation"),
    [
        ("/api/bookings/5/cancel", "app.cancel_ride_booking"),
        ("/api/ride-requests/7/cancel", "app.cancel_ride_request"),
        ("/api/ride-offers/9/cancel", "app.cancel_ride_offer"),
    ],
)
def test_cancellation_routes_reject_missing_reason(
    client,
    path,
    operation,
):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(operation) as mock_cancel,
    ):
        response = client.post(
            path,
            json={"reason": "   "},
        )

    assert response.status_code == 400
    assert "cancellation reason" in response.get_json()["error"].lower()
    mock_cancel.assert_not_called()


@pytest.mark.parametrize(
    ("path", "operation"),
    [
        ("/api/bookings/5/cancel", "app.cancel_ride_booking"),
        ("/api/ride-requests/7/cancel", "app.cancel_ride_request"),
        ("/api/ride-offers/9/cancel", "app.cancel_ride_offer"),
    ],
)
def test_cancellation_routes_reject_overlong_reason(
    client,
    path,
    operation,
):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(operation) as mock_cancel,
    ):
        response = client.post(
            path,
            json={"reason": "x" * 501},
        )

    assert response.status_code == 400
    mock_cancel.assert_not_called()


def test_cancellation_route_returns_conflict_for_invalid_state(client):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.cancel_ride_booking",
            side_effect=ValueError("This booking can no longer be cancelled."),
        ),
    ):
        response = client.post(
            "/api/bookings/5/cancel",
            json={"reason": "Change of plans"},
        )

    assert response.status_code == 409
    assert response.get_json()["success"] is False
    assert "no longer be cancelled" in response.get_json()["error"]



# ------------------------------------------------------------------
# Passenger-facing driver-offer matching and booking integration
# ------------------------------------------------------------------

def test_passenger_driver_offer_match_page_loads(client):
    response = client.get("/ride-requests/321/matches")

    assert response.status_code == 200
    assert b"Compatible driver offers" in response.data
    assert b'data-request-id="321"' in response.data
    assert b'data-booking-url="' in response.data
    assert b"ride-request-matches.js" in response.data


def test_passenger_matching_api_requires_sign_in(client):
    with patch(
        "app.get_authenticated_clerk_user_id",
        return_value=None,
    ):
        response = client.get("/api/ride-requests/321/matches")

    assert response.status_code == 401


def test_passenger_matching_api_requires_student_verification(client):
    user = mock_authenticated_user()

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch("app.find_matching_offers_for_request") as mock_matches,
    ):
        response = client.get("/api/ride-requests/321/matches")

    assert response.status_code == 403
    mock_matches.assert_not_called()


def test_passenger_matching_api_returns_road_verified_offers(client):
    user = mock_authenticated_user()
    user["verification_status"] = "demo_verified"

    matching_result = {
        "matches": [
            {
                "offer_id": 55,
                "driver_name": "Test Driver",
                "road_route_status": "accepted",
                "road_route_verified": True,
                "passenger_detour_within_limit": True,
            }
        ],
        "verified_match_count": 1,
        "rejected_match_count": 0,
        "pending_verification_count": 0,
        "message": "One compatible offer found.",
    }

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.find_matching_offers_for_request",
            return_value=matching_result,
        ) as mock_matches,
    ):
        response = client.get("/api/ride-requests/321/matches")

    assert response.status_code == 200
    data = response.get_json()
    assert data["success"] is True
    assert data["ride_request_id"] == 321
    assert data["match_count"] == 1
    assert data["verified_match_count"] == 1
    assert data["matches"][0]["offer_id"] == 55
    mock_matches.assert_called_once_with(
        ride_request_id=321,
        passenger_id=42,
        verify_road_routes=True,
    )


def test_passenger_booking_rejects_offer_without_verified_match(client):
    user = mock_authenticated_user()
    user["verification_status"] = "demo_verified"

    matching_result = {
        "matches": [
            {
                "offer_id": 55,
                "road_route_status": "unavailable",
                "road_route_verified": False,
                "passenger_detour_within_limit": None,
            }
        ],
        "verified_match_count": 0,
        "rejected_match_count": 0,
        "pending_verification_count": 1,
        "message": "Route verification unavailable.",
    }

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.find_matching_offers_for_request",
            return_value=matching_result,
        ),
        patch("app.create_ride_booking") as mock_create,
    ):
        response = client.post(
            "/api/ride-requests/321/bookings",
            json={"offer_id": 55},
        )

    assert response.status_code == 409
    assert "not currently a verified match" in response.get_json()["error"]
    mock_create.assert_not_called()


def test_passenger_booking_rejects_another_offer_id(client):
    user = mock_authenticated_user()
    user["verification_status"] = "demo_verified"

    matching_result = {
        "matches": [
            {
                "offer_id": 55,
                "road_route_status": "accepted",
                "road_route_verified": True,
                "detour_within_limit": True,
                "passenger_detour_within_limit": True,
            }
        ],
        "verified_match_count": 1,
        "rejected_match_count": 0,
        "pending_verification_count": 0,
        "message": "One compatible offer found.",
    }

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.find_matching_offers_for_request",
            return_value=matching_result,
        ),
        patch("app.create_ride_booking") as mock_create,
    ):
        response = client.post(
            "/api/ride-requests/321/bookings",
            json={"offer_id": 56},
        )

    assert response.status_code == 409
    mock_create.assert_not_called()


def test_passenger_booking_creates_pending_booking_for_verified_offer(client):
    user = mock_authenticated_user()
    user["verification_status"] = "demo_verified"

    matching_result = {
        "matches": [
            {
                "offer_id": 55,
                "road_route_status": "accepted",
                "road_route_verified": True,
                "detour_within_limit": True,
                "passenger_detour_within_limit": True,
            }
        ],
        "verified_match_count": 1,
        "rejected_match_count": 0,
        "pending_verification_count": 0,
        "message": "One compatible offer found.",
    }

    booking = {
        "id": 777,
        "ride_request_id": 321,
        "ride_offer_id": 55,
        "passenger_count": 1,
        "status": "pending",
    }

    with (
        patch(
            "app.get_authenticated_clerk_user_id",
            return_value="user_test123",
        ),
        patch(
            "app.get_user_by_clerk_id",
            return_value=user,
        ),
        patch(
            "app.find_matching_offers_for_request",
            return_value=matching_result,
        ) as mock_matches,
        patch(
            "app.create_ride_booking",
            return_value=booking,
        ) as mock_create,
    ):
        response = client.post(
            "/api/ride-requests/321/bookings",
            json={"offer_id": 55},
        )

    assert response.status_code == 201
    data = response.get_json()
    assert data["success"] is True
    assert data["booking_confirmed"] is False
    assert data["booking"]["status"] == "pending"
    mock_matches.assert_called_once()
    mock_create.assert_called_once_with(
        ride_request_id=321,
        ride_offer_id=55,
        passenger_id=42,
    )


# ------------------------------------------------------------------
# Driver availability, live location, reviews and safety API coverage
# ------------------------------------------------------------------

def _authenticated_user_patches(user):
    return (
        patch("app.get_authenticated_clerk_user_id", return_value="user_test123"),
        patch("app.get_user_by_clerk_id", return_value=user),
    )

def test_driver_availability_requires_verified_driver(client):
    user = mock_authenticated_user()
    with (
        patch("app.get_authenticated_clerk_user_id", return_value="user_test123"),
        patch("app.get_user_by_clerk_id", return_value=user),
        patch("app.set_driver_availability") as mock_set,
    ):
        response = client.post("/api/driver/availability", json={"is_available": True})
    assert response.status_code == 403
    mock_set.assert_not_called()

def test_verified_driver_can_set_availability(client):
    user = mock_authenticated_user()
    user["driver_verification_status"] = "demo_verified"
    with (
        patch("app.get_authenticated_clerk_user_id", return_value="user_test123"),
        patch("app.get_user_by_clerk_id", return_value=user),
        patch("app.set_driver_availability", return_value={"is_available": 1, "updated_at": None}) as mock_set,
    ):
        response = client.post("/api/driver/availability", json={"is_available": True})
    assert response.status_code == 200
    assert response.get_json()["is_available"] is True
    mock_set.assert_called_once_with(42, True)

def test_live_location_requires_verified_driver(client):
    user = mock_authenticated_user()
    with (
        patch("app.get_authenticated_clerk_user_id", return_value="user_test123"),
        patch("app.get_user_by_clerk_id", return_value=user),
        patch("app.save_driver_live_location") as mock_save,
    ):
        response = client.post("/api/bookings/15/live-location", json={"latitude": 55.95, "longitude": -3.19})
    assert response.status_code == 403
    mock_save.assert_not_called()

def test_verified_driver_can_share_live_location_for_active_trip(client):
    user = mock_authenticated_user()
    user["driver_verification_status"] = "demo_verified"
    location = {"booking_id": 15, "latitude": 55.95, "longitude": -3.19, "accuracy_metres": 8.0}
    with (
        patch("app.get_authenticated_clerk_user_id", return_value="user_test123"),
        patch("app.get_user_by_clerk_id", return_value=user),
        patch("app.save_driver_live_location", return_value=location) as mock_save,
    ):
        response = client.post("/api/bookings/15/live-location", json={"latitude": 55.95, "longitude": -3.19, "accuracy_metres": 8})
    assert response.status_code == 200
    assert response.get_json()["location"]["booking_id"] == 15
    mock_save.assert_called_once_with(15, 42, 55.95, -3.19, 8)

def test_passenger_waits_for_driver_location_without_not_found_response(client):
    user = mock_authenticated_user()

    with (
        patch("app.get_authenticated_clerk_user_id", return_value="user_test123"),
        patch("app.get_user_by_clerk_id", return_value=user),
        patch("app.get_booking_live_location", return_value=None) as mock_get,
    ):
        response = client.get("/api/bookings/15/live-location")

    assert response.status_code == 200

    assert response.get_json() == {
        "success": True,
        "location": None,
        "message": "Waiting for the driver to share their live location.",
    }

    mock_get.assert_called_once_with(15, 42)

def test_completed_trip_review_endpoint(client):
    user = mock_authenticated_user()
    review = {"id": 8, "booking_id": 15, "reviewee_id": 10, "rating": 5}
    with (
        patch("app.get_authenticated_clerk_user_id", return_value="user_test123"),
        patch("app.get_user_by_clerk_id", return_value=user),
        patch("app.create_ride_review", return_value=review) as mock_review,
    ):
        response = client.post("/api/bookings/15/reviews", json={"rating": 5, "comment": "Friendly and on time."})
    assert response.status_code == 201
    assert response.get_json()["review"]["rating"] == 5
    mock_review.assert_called_once_with(15, 42, 5, "Friendly and on time.")

def test_safety_report_endpoint_records_report_and_emergency_guidance(client):
    user = mock_authenticated_user()
    report = {"id": 4, "status": "received"}
    with (
        patch("app.get_authenticated_clerk_user_id", return_value="user_test123"),
        patch("app.get_user_by_clerk_id", return_value=user),
        patch("app.create_safety_report", return_value=report) as mock_report,
    ):
        response = client.post("/api/bookings/15/safety-reports", json={"category": "route_issue", "description": "The agreed pickup point changed."})
    assert response.status_code == 201
    data = response.get_json()
    assert data["report"]["status"] == "received"
    assert "999 or 112" in data["emergency_note"]
    mock_report.assert_called_once_with(15, 42, "route_issue", "The agreed pickup point changed.")


def test_validate_journey_captures_detailed_accessibility_requirements():
    from app import validate_journey

    data = valid_journey_data()
    data["accessibility_needs"] = [
        "foldable_wheelchair_storage",
        "extra_boarding_time",
    ]
    journey, form_data, error = validate_journey(data)

    assert error is None
    assert journey["accessibility_required"] is True
    assert journey["accessibility_needs"] == [
        "extra_boarding_time",
        "foldable_wheelchair_storage",
    ]
    assert form_data["accessibility_needs"] == journey["accessibility_needs"]


def test_validate_journey_rejects_unknown_accessibility_requirement():
    from app import validate_journey

    data = valid_journey_data()
    data["accessibility_needs"] = ["invented_requirement"]
    journey, form_data, error = validate_journey(data)

    assert journey is None
    assert "valid accessibility requirements" in error.lower()


def test_validate_ride_offer_captures_declared_accessibility_capabilities():
    from app import validate_ride_offer

    data = valid_ride_offer_data()
    data["accessibility_capabilities"] = [
        "wheelchair_accessible_vehicle",
        "step_free_pickup",
    ]
    offer, form_data, error = validate_ride_offer(data)

    assert error is None
    assert offer["accessibility_supported"] is True
    assert offer["accessibility_capabilities"] == [
        "step_free_pickup",
        "wheelchair_accessible_vehicle",
    ]
    assert form_data["accessibility_capabilities"] == offer["accessibility_capabilities"]
