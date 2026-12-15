"""Regression tests for vehicle ownership and ride-offer capacity rules.

These tests mock the database connection. They verify the application data-access
logic without requiring a live TiDB database.
"""
from unittest.mock import MagicMock, patch

import pytest

from db import create_ride_offer, create_vehicle


@pytest.fixture
def vehicle_database():
    connection = MagicMock()
    cursor = MagicMock()
    connection.cursor.return_value.__enter__.return_value = cursor
    cursor.lastrowid = 901
    with patch("db.get_db_connection", return_value=connection):
        yield connection, cursor


def _offer_kwargs(**overrides):
    values = {
        "driver_id": 42,
        "origin": "Edinburgh Waverley",
        "destination": "Edinburgh Napier University",
        "origin_latitude": 55.9521,
        "origin_longitude": -3.1889,
        "destination_latitude": 55.9225,
        "destination_longitude": -3.1722,
        "travel_date": "2026-12-20",
        "departure_time": "09:30",
        "available_seats": 3,
        "max_detour_minutes": 15,
        "vehicle_id": 7,
    }
    values.update(overrides)
    return values


def test_create_ride_offer_checks_owned_active_vehicle_and_saves_vehicle_id(vehicle_database):
    connection, cursor = vehicle_database
    cursor.fetchone.return_value = {"id": 7, "passenger_capacity": 4}

    offer_id = create_ride_offer(**_offer_kwargs())

    assert offer_id == 901
    assert cursor.execute.call_count == 2
    vehicle_sql, vehicle_params = cursor.execute.call_args_list[0].args
    assert "FROM vehicles" in vehicle_sql
    assert "driver_id = %s" in vehicle_sql
    assert "is_active = 1" in vehicle_sql
    assert vehicle_params == (7, 42)

    insert_sql, insert_values = cursor.execute.call_args_list[1].args
    assert "INSERT INTO ride_offers" in insert_sql
    assert insert_values[0] == 42
    assert insert_values[1] == 7  # vehicle_id is persisted on the offer
    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()
    connection.close.assert_called_once()


@pytest.mark.parametrize("vehicle_record", [None])
def test_create_ride_offer_rejects_vehicle_not_owned_or_inactive(vehicle_database, vehicle_record):
    connection, cursor = vehicle_database
    cursor.fetchone.return_value = vehicle_record

    with pytest.raises(ValueError, match="active vehicle registered to your account"):
        create_ride_offer(**_offer_kwargs())

    # The offer INSERT must never happen after ownership/active-state validation fails.
    assert cursor.execute.call_count == 1
    assert "FROM vehicles" in cursor.execute.call_args.args[0]
    connection.commit.assert_not_called()
    connection.rollback.assert_called_once()
    connection.close.assert_called_once()


def test_create_ride_offer_rejects_seats_above_vehicle_capacity(vehicle_database):
    connection, cursor = vehicle_database
    cursor.fetchone.return_value = {"id": 7, "passenger_capacity": 2}

    with pytest.raises(ValueError, match="cannot exceed the selected vehicle's passenger capacity"):
        create_ride_offer(**_offer_kwargs(available_seats=3))

    assert cursor.execute.call_count == 1
    connection.commit.assert_not_called()
    connection.rollback.assert_called_once()
    connection.close.assert_called_once()


def test_create_vehicle_rejects_invalid_capacity_before_database_write(vehicle_database):
    connection, cursor = vehicle_database

    with pytest.raises(ValueError, match="Passenger capacity must be between 1 and 8"):
        create_vehicle(
            driver_id=42,
            make="Toyota",
            model="Corolla",
            model_year=2022,
            colour="Blue",
            registration_number="AB12 CDE",
            passenger_capacity=0,
            body_type="saloon",
        )

    cursor.execute.assert_not_called()
    connection.commit.assert_not_called()
    connection.close.assert_not_called()
