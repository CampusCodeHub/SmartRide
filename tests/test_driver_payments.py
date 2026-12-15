from datetime import date, time
from decimal import Decimal
from unittest.mock import patch

import pytest

from app import app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def test_driver_payments_api_returns_only_authenticated_drivers_records(client):
    driver = {"id": 42, "account_status": "active"}
    payment = {
        "id": 71,
        "ride_offer_id": 18,
        "ride_request_id": 31,
        "passenger_count": 2,
        "estimated_total_cost": Decimal("49.96"),
        "gross_passenger_share": Decimal("33.30"),
        "service_fee_amount": Decimal("1.67"),
        "driver_net_amount": Decimal("31.63"),
        "currency": "GBP",
        "payment_status": "paid_demo",
        "passenger_name": "Passenger One",
        "origin_address": "Edinburgh",
        "destination_address": "Glasgow",
        "travel_date": date(2026, 12, 3),
        "departure_time": time(20, 0),
        "created_at": None,
        "updated_at": None,
    }
    adjustment = {
        "adjustment_payment_id": 91,
        "adjustment_id": 12,
        "passenger_name": "Passenger One",
        "gross_passenger_share": Decimal("4.00"),
        "service_fee_amount": Decimal("0.20"),
        "driver_net_amount": Decimal("3.80"),
        "payment_status": "pending",
        "currency": "GBP",
        "origin_address": "Edinburgh",
        "destination_address": "Glasgow",
        "travel_date": date(2026, 12, 3),
        "departure_time": time(20, 0),
        "additional_total_cost": Decimal("6.00"),
        "incident_type": "traffic",
        "description": "Unexpected diversion",
    }

    with (
        patch("app.get_current_active_user", return_value=(driver, None)),
        patch("app.get_driver_ride_payments", return_value=[payment]) as get_payments,
        patch("app.get_driver_ride_cost_adjustments", return_value=[adjustment]) as get_adjustments,
    ):
        response = client.get("/api/my-driver-ride-payments")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["demo_only"] is True
    assert payload["payment_count"] == 1
    assert payload["adjustment_count"] == 1
    assert payload["payments"][0]["passenger_name"] == "Passenger One"
    assert payload["payments"][0]["driver_net_amount"] == "31.63"
    assert payload["adjustments"][0]["driver_net_amount"] == "3.80"
    get_payments.assert_called_once_with(driver_id=42)
    get_adjustments.assert_called_once_with(driver_id=42)


def test_driver_payments_api_returns_auth_error_without_loading_records(client):
    auth_error = (app.response_class("Please sign in.", status=401), 401)
    with (
        patch("app.get_current_active_user", return_value=(None, auth_error)),
        patch("app.get_driver_ride_payments") as get_payments,
        patch("app.get_driver_ride_cost_adjustments") as get_adjustments,
    ):
        response = client.get("/api/my-driver-ride-payments")

    assert response.status_code == 401
    get_payments.assert_not_called()
    get_adjustments.assert_not_called()


def test_driver_payments_api_handles_database_failure(client):
    driver = {"id": 42, "account_status": "active"}
    with (
        patch("app.get_current_active_user", return_value=(driver, None)),
        patch("app.get_driver_ride_payments", side_effect=RuntimeError("database unavailable")),
    ):
        response = client.get("/api/my-driver-ride-payments")

    assert response.status_code == 500
    assert response.get_json()["demo_only"] is True
    assert "Unable to retrieve" in response.get_json()["error"]
