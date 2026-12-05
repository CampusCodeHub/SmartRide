from unittest.mock import MagicMock, patch
from db import create_ride_offer

import pytest

from db import (
    create_ride_request,
    get_or_create_user,
    get_user_by_clerk_id,
    get_driver_ride_payments,
    get_driver_ride_cost_adjustments,
)


@pytest.fixture
def mock_database():
    connection = MagicMock()
    cursor = MagicMock()

    connection.cursor.return_value.__enter__.return_value = cursor
    cursor.lastrowid = 42

    with patch("db.get_db_connection", return_value=connection):
        yield connection, cursor


def test_create_ride_request_success(mock_database):
    connection, cursor = mock_database

    request_id = create_ride_request(
        passenger_id=1,
        origin="Edinburgh Waverley",
        destination="Edinburgh Napier University",
        origin_latitude=55.9521,
        origin_longitude=-3.1889,
        destination_latitude=55.9225,
        destination_longitude=-3.1722,
        travel_date="2026-11-15",
        departure_time="09:30",
        passenger_count=2,
        max_detour_minutes=15,
    )

    assert request_id == 42

    cursor.execute.assert_called_once()

    sql, values = cursor.execute.call_args.args

    assert "INSERT INTO ride_requests" in sql
    assert "origin_latitude" in sql
    assert "origin_longitude" in sql
    assert "destination_latitude" in sql
    assert "destination_longitude" in sql

    assert values == (
        1,
        "Edinburgh Waverley",
        55.9521,
        -3.1889,
        "Edinburgh Napier University",
        55.9225,
        -3.1722,
        "2026-11-15",
        "09:30",
        2,
        15,
        0,
        0,
        None,
    )

    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()
    connection.close.assert_called_once()


def test_create_ride_request_rolls_back_on_failure(mock_database):
    connection, cursor = mock_database

    cursor.execute.side_effect = Exception("Simulated insert failure")

    with pytest.raises(Exception, match="Simulated insert failure"):
        create_ride_request(
            passenger_id=1,
            origin="Edinburgh Waverley",
            destination="Edinburgh Napier University",
            origin_latitude=55.9521,
            origin_longitude=-3.1889,
            destination_latitude=55.9225,
            destination_longitude=-3.1722,
            travel_date="2026-11-15",
            departure_time="09:30",
            passenger_count=2,
            max_detour_minutes=15,
        )

    connection.commit.assert_not_called()
    connection.rollback.assert_called_once()
    connection.close.assert_called_once()


def test_create_ride_request_rejects_invalid_latitude(mock_database):
    connection, cursor = mock_database

    with pytest.raises(ValueError, match="Invalid origin latitude"):
        create_ride_request(
            passenger_id=1,
            origin="Edinburgh Waverley",
            destination="Edinburgh Napier University",
            origin_latitude=95,
            origin_longitude=-3.1889,
            destination_latitude=55.9225,
            destination_longitude=-3.1722,
            travel_date="2026-11-15",
            departure_time="09:30",
            passenger_count=2,
            max_detour_minutes=15,
        )

    connection.commit.assert_not_called()
    connection.rollback.assert_not_called()
    connection.close.assert_not_called()
    cursor.execute.assert_not_called()


def test_create_ride_request_rejects_invalid_longitude(mock_database):
    connection, cursor = mock_database

    with pytest.raises(ValueError, match="Invalid origin longitude"):
        create_ride_request(
            passenger_id=1,
            origin="Edinburgh Waverley",
            destination="Edinburgh Napier University",
            origin_latitude=55.9521,
            origin_longitude=200,
            destination_latitude=55.9225,
            destination_longitude=-3.1722,
            travel_date="2026-11-15",
            departure_time="09:30",
            passenger_count=2,
            max_detour_minutes=15,
        )

    cursor.execute.assert_not_called()
    connection.commit.assert_not_called()


def test_create_ride_request_rejects_non_numeric_coordinates(mock_database):
    connection, cursor = mock_database

    with pytest.raises(ValueError, match="Invalid origin latitude"):
        create_ride_request(
            passenger_id=1,
            origin="Edinburgh Waverley",
            destination="Edinburgh Napier University",
            origin_latitude="not-a-coordinate",
            origin_longitude=-3.1889,
            destination_latitude=55.9225,
            destination_longitude=-3.1722,
            travel_date="2026-11-15",
            departure_time="09:30",
            passenger_count=2,
            max_detour_minutes=15,
        )

    cursor.execute.assert_not_called()
    connection.commit.assert_not_called()


def test_create_ride_request_rejects_infinite_coordinates(mock_database):
    connection, cursor = mock_database

    with pytest.raises(ValueError, match="Invalid origin latitude"):
        create_ride_request(
            passenger_id=1,
            origin="Edinburgh Waverley",
            destination="Edinburgh Napier University",
            origin_latitude=float("inf"),
            origin_longitude=-3.1889,
            destination_latitude=55.9225,
            destination_longitude=-3.1722,
            travel_date="2026-11-15",
            departure_time="09:30",
            passenger_count=2,
            max_detour_minutes=15,
        )

    cursor.execute.assert_not_called()
    connection.commit.assert_not_called()


def test_get_or_create_user_success(mock_database):
    connection, cursor = mock_database

    expected_user = {
        "id": 42,
        "clerk_user_id": "user_test123",
        "display_name": "Test Student",
        "email": "student@example.com",
        "university": "Edinburgh Napier University",
        "verification_status": "pending",
        "account_status": "active",
    }

    cursor.fetchone.return_value = expected_user

    user = get_or_create_user(
        clerk_user_id="user_test123",
        email="STUDENT@example.com",
        display_name="Test Student",
        university="Edinburgh Napier University",
    )

    assert user == expected_user
    assert cursor.execute.call_count == 2

    insert_sql, insert_values = cursor.execute.call_args_list[0].args

    assert "INSERT INTO users" in insert_sql
    assert "ON DUPLICATE KEY UPDATE" in insert_sql

    assert insert_values == (
        "user_test123",
        "Test Student",
        "student@example.com",
        "Edinburgh Napier University",
    )

    select_sql, select_values = cursor.execute.call_args_list[1].args

    assert "SELECT" in select_sql
    assert "WHERE clerk_user_id = %s" in select_sql
    assert select_values == ("user_test123",)

    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()
    connection.close.assert_called_once()


def test_get_or_create_user_returns_existing_user(mock_database):
    connection, cursor = mock_database

    existing_user = {
        "id": 12,
        "clerk_user_id": "user_existing123",
        "display_name": "Existing Student",
        "email": "existing@example.com",
        "university": "Edinburgh Napier University",
        "verification_status": "pending",
        "account_status": "active",
    }

    cursor.fetchone.return_value = existing_user

    user = get_or_create_user(
        clerk_user_id="user_existing123",
        email="existing@example.com",
        display_name="Existing Student",
        university="Edinburgh Napier University",
    )

    assert user["id"] == 12
    assert user["clerk_user_id"] == "user_existing123"
    assert cursor.execute.call_count == 2

    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()
    connection.close.assert_called_once()


def test_get_or_create_user_rejects_invalid_clerk_id():
    with pytest.raises(ValueError, match="valid Clerk user ID"):
        get_or_create_user(
            clerk_user_id="invalid_id",
            email="student@example.com",
            display_name="Test Student",
            university="Edinburgh Napier University",
        )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("email", "", "email address is required"),
        ("display_name", " ", "display name is required"),
        ("university", "", "university is required"),
    ],
)
def test_get_or_create_user_rejects_missing_profile_fields(
    field, value, message
):
    profile = {
        "clerk_user_id": "user_test123",
        "email": "student@example.com",
        "display_name": "Test Student",
        "university": "Edinburgh Napier University",
    }

    profile[field] = value

    with pytest.raises(ValueError, match=message):
        get_or_create_user(**profile)


def test_get_or_create_user_rolls_back_on_database_failure(mock_database):
    connection, cursor = mock_database

    cursor.execute.side_effect = Exception("Simulated database failure")

    with pytest.raises(Exception, match="Simulated database failure"):
        get_or_create_user(
            clerk_user_id="user_test123",
            email="student@example.com",
            display_name="Test Student",
            university="Edinburgh Napier University",
        )

    connection.commit.assert_not_called()
    connection.rollback.assert_called_once()
    connection.close.assert_called_once()


def test_get_user_by_clerk_id_success(mock_database):
    connection, cursor = mock_database

    expected_user = {
        "id": 42,
        "clerk_user_id": "user_test123",
        "display_name": "Test Student",
        "email": "student@example.com",
        "university": "Edinburgh Napier University",
        "verification_status": "pending",
        "account_status": "active",
    }

    cursor.fetchone.return_value = expected_user

    user = get_user_by_clerk_id("user_test123")

    assert user == expected_user

    cursor.execute.assert_called_once()

    sql, values = cursor.execute.call_args.args

    assert "SELECT" in sql
    assert "FROM users" in sql
    assert "WHERE clerk_user_id = %s" in sql
    assert values == ("user_test123",)

    connection.close.assert_called_once()
    connection.commit.assert_not_called()


def test_get_user_by_clerk_id_returns_none_when_not_found(mock_database):
    connection, cursor = mock_database

    cursor.fetchone.return_value = None

    user = get_user_by_clerk_id("user_missing123")

    assert user is None

    cursor.execute.assert_called_once()

    sql, values = cursor.execute.call_args.args

    assert "FROM users" in sql
    assert "WHERE clerk_user_id = %s" in sql
    assert values == ("user_missing123",)

    connection.close.assert_called_once()


def test_get_user_by_clerk_id_rejects_invalid_clerk_id():
    with pytest.raises(ValueError, match="valid Clerk user ID"):
        get_user_by_clerk_id("invalid_id")


def test_get_user_by_clerk_id_closes_connection_on_failure(mock_database):
    connection, cursor = mock_database

    cursor.execute.side_effect = Exception("Simulated database failure")

    with pytest.raises(Exception, match="Simulated database failure"):
        get_user_by_clerk_id("user_test123")

    connection.close.assert_called_once()


def test_create_ride_offer_success(mock_database):
    connection, cursor = mock_database

    offer_id = create_ride_offer(
        driver_id=42,
        origin="Edinburgh Waverley",
        destination="Edinburgh Napier University",
        origin_latitude=55.9521,
        origin_longitude=-3.1889,
        destination_latitude=55.9225,
        destination_longitude=-3.1722,
        travel_date="2026-11-15",
        departure_time="09:30",
        available_seats=3,
        max_detour_minutes=15,
    )

    assert offer_id == 42

    cursor.execute.assert_called_once()

    sql, values = cursor.execute.call_args.args

    assert "INSERT INTO ride_offers" in sql
    assert "available_seats" in sql
    assert "max_detour_minutes" in sql

    assert values == (
    42,
    None,  # vehicle_id defaults to NULL when no vehicle is selected
    "Edinburgh Waverley",
    55.9521,
    -3.1889,
    "Edinburgh Napier University",
    55.9225,
    -3.1722,
    "2026-11-15",
    "09:30",
    3,
    15,
    None,
    "GBP",
    0,
    0,
    None,
)

    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()
    connection.close.assert_called_once()


def test_create_ride_offer_rolls_back_on_failure(mock_database):
    connection, cursor = mock_database

    cursor.execute.side_effect = Exception("Simulated insert failure")

    with pytest.raises(Exception, match="Simulated insert failure"):
        create_ride_offer(
            driver_id=42,
            origin="Edinburgh Waverley",
            destination="Edinburgh Napier University",
            origin_latitude=55.9521,
            origin_longitude=-3.1889,
            destination_latitude=55.9225,
            destination_longitude=-3.1722,
            travel_date="2026-11-15",
            departure_time="09:30",
            available_seats=3,
            max_detour_minutes=15,
        )

    connection.commit.assert_not_called()
    connection.rollback.assert_called_once()
    connection.close.assert_called_once()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("driver_id", 0, "valid driver ID"),
        ("available_seats", 0, "Available seats"),
        ("available_seats", 6, "Available seats"),
        ("max_detour_minutes", 7, "maximum detour"),
    ],
)
def test_create_ride_offer_rejects_invalid_values(
    mock_database, field, value, message
):
    arguments = {
        "driver_id": 42,
        "origin": "Edinburgh Waverley",
        "destination": "Edinburgh Napier University",
        "origin_latitude": 55.9521,
        "origin_longitude": -3.1889,
        "destination_latitude": 55.9225,
        "destination_longitude": -3.1722,
        "travel_date": "2026-11-15",
        "departure_time": "09:30",
        "available_seats": 3,
        "max_detour_minutes": 15,
    }

    arguments[field] = value

    with pytest.raises(ValueError, match=message):
        create_ride_offer(**arguments)

    connection, cursor = mock_database
    cursor.execute.assert_not_called()
    connection.commit.assert_not_called()
    connection.close.assert_not_called()


def test_create_ride_request_saves_matching_preferences(mock_database):
    connection, cursor = mock_database
    create_ride_request(
        passenger_id=1, origin="A", destination="B",
        origin_latitude=55.95, origin_longitude=-3.19,
        destination_latitude=55.90, destination_longitude=-3.10,
        travel_date="2026-11-30", departure_time="10:00",
        passenger_count=1, max_detour_minutes=10,
        women_only=True, accessibility_required=True,
        accessibility_needs=["foldable_wheelchair_storage", "extra_boarding_time"],
    )
    _, values = cursor.execute.call_args.args
    assert values[-3:] == (1, 1, '["extra_boarding_time", "foldable_wheelchair_storage"]')
    connection.commit.assert_called_once()


def test_create_ride_offer_saves_matching_preferences(mock_database):
    connection, cursor = mock_database
    create_ride_offer(
        driver_id=42, origin="A", destination="B",
        origin_latitude=55.95, origin_longitude=-3.19,
        destination_latitude=55.90, destination_longitude=-3.10,
        travel_date="2026-11-30", departure_time="10:00",
        available_seats=3, max_detour_minutes=10,
        women_only=True, accessibility_supported=True,
        accessibility_capabilities=["wheelchair_accessible_vehicle"],
    )
    _, values = cursor.execute.call_args.args
    assert values[-3:] == (1, 1, '["wheelchair_accessible_vehicle"]')
    connection.commit.assert_called_once()


def test_get_user_smartpoints_uses_existing_legacy_column_names(mock_database):
    from db import get_user_smartpoints

    connection, cursor = mock_database
    cursor.fetchone.return_value = {"balance": 20}
    cursor.fetchall.return_value = [
        {
            "points": 10,
            "reason": "trip_completed",
            "description": "Trip completed",
            "booking_id": 91,
        }
    ]

    result = get_user_smartpoints(7)

    assert result["balance"] == 20
    assert result["transactions"][0]["points"] == 10

    sql_statements = [call.args[0] for call in cursor.execute.call_args_list]
    assert any("SUM(points_change)" in sql for sql in sql_statements)
    assert any("transaction_type AS reason" in sql for sql in sql_statements)
    assert any("COALESCE(ride_booking_id, booking_id)" in sql for sql in sql_statements)
    assert not any("SUM(points)" in sql for sql in sql_statements)

    connection.close.assert_called_once()


def test_complete_booking_awards_smartpoints_using_compatible_schema(mock_database):
    from db import complete_ride_booking

    connection, cursor = mock_database
    cursor.rowcount = 1
    cursor.fetchone.side_effect = [
        {"ride_request_id": 7, "ride_offer_id": 8},
        {"id": 7, "passenger_id": 10, "status": "in_progress"},
        {"id": 8, "driver_id": 20, "status": "open"},
        {"id": 9, "status": "in_progress"},
        {"active_count": 1},
        {"id": 9, "status": "completed"},
    ]

    result = complete_ride_booking(booking_id=9, driver_id=20)

    assert result["status"] == "completed"
    sql_calls = [call.args[0] for call in cursor.execute.call_args_list]
    point_awards = [sql for sql in sql_calls if "INSERT INTO smartpoints_transactions" in sql]

    assert len(point_awards) == 2  # one award for the passenger and one for the driver
    assert "ride_booking_id" in point_awards[0]
    assert "points_change" in point_awards[0]
    assert "transaction_type" in point_awards[0]
    assert "points, reason" not in point_awards[0]

    # The same parameterised INSERT executes for both driver and passenger.
    insert_calls = [
        call for call in cursor.execute.call_args_list
        if "INSERT INTO smartpoints_transactions" in call.args[0]
    ]
    assert [call.args[1][:2] for call in insert_calls] == [(10, 9), (20, 9)]

    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()

def test_live_location_rejects_accuracy_worse_than_one_kilometre():
    from db import save_driver_live_location

    with patch("db.get_db_connection") as mock_connection:
        with pytest.raises(ValueError, match="Location accuracy is too low"):
            save_driver_live_location(
                booking_id=1,
                driver_id=20,
                latitude=55.9533,
                longitude=-3.1883,
                accuracy_metres=5000,
            )

        mock_connection.assert_not_called()



def test_get_driver_ride_payments_is_scoped_to_driver(mock_database):
    connection, cursor = mock_database
    expected = [{"id": 71, "driver_id": 42, "passenger_name": "Passenger One"}]
    cursor.fetchall.return_value = expected

    result = get_driver_ride_payments(driver_id=42)

    assert result == expected
    sql, values = cursor.execute.call_args.args
    assert "FROM ride_payments AS p" in sql
    assert "WHERE p.driver_id = %s" in sql
    assert "o.driver_id = %s" in sql
    assert values == (42, 42)
    connection.close.assert_called_once()


def test_get_driver_ride_cost_adjustments_is_scoped_to_driver(mock_database):
    connection, cursor = mock_database
    expected = [{"adjustment_payment_id": 91, "driver_id": 42}]
    cursor.fetchall.return_value = expected

    result = get_driver_ride_cost_adjustments(driver_id=42)

    assert result == expected
    sql, values = cursor.execute.call_args.args
    assert "FROM ride_cost_adjustment_passengers AS ap" in sql
    assert "WHERE a.driver_id = %s" in sql
    assert "o.driver_id = %s" in sql
    assert values == (42, 42)
    connection.close.assert_called_once()


@pytest.mark.parametrize("invalid_driver_id", [0, -1, True, "42", None])
def test_driver_payment_queries_reject_invalid_driver_id(invalid_driver_id):
    with patch("db.get_db_connection") as get_connection:
        with pytest.raises(ValueError, match="valid driver ID"):
            get_driver_ride_payments(invalid_driver_id)
        with pytest.raises(ValueError, match="valid driver ID"):
            get_driver_ride_cost_adjustments(invalid_driver_id)

    get_connection.assert_not_called()
