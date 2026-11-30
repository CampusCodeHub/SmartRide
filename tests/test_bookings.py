from unittest.mock import MagicMock, patch

import pytest

from db import (
    cancel_ride_booking,
    cancel_ride_offer,
    cancel_ride_request,
)


@pytest.fixture
def mock_database():
    connection = MagicMock()
    cursor = MagicMock()

    connection.cursor.return_value.__enter__.return_value = cursor
    cursor.rowcount = 1

    with patch("db.get_db_connection", return_value=connection):
        yield connection, cursor


def get_sql_calls(cursor):
    return [
        (call.args[0], call.args[1] if len(call.args) > 1 else ())
        for call in cursor.execute.call_args_list
    ]


def test_cancel_confirmed_booking_releases_seats_and_reopens_request(
    mock_database,
):
    connection, cursor = mock_database

    cursor.fetchone.side_effect = [
        {"ride_request_id": 10, "ride_offer_id": 20},
        {
            "id": 10,
            "passenger_id": 30,
            "status": "booked",
        },
        {"id": 20, "status": "open", "driver_id": 40},
        {
            "id": 5,
            "ride_request_id": 10,
            "ride_offer_id": 20,
            "passenger_count": 2,
            "status": "confirmed",
        },
    ]

    result = cancel_ride_booking(
        booking_id=5,
        passenger_id=30,
        reason="Change of travel plans",
    )

    assert result == {
        "booking_id": 5,
        "ride_request_id": 10,
        "ride_offer_id": 20,
        "booking_status": "cancelled",
        "request_status": "open",
    }

    sql_calls = get_sql_calls(cursor)

    assert any(
        "SET reserved_seats = reserved_seats - %s" in sql
        for sql, _ in sql_calls
    )

    assert any(
    "status = 'cancelled'" in sql
    and "UPDATE ride_bookings" in sql
    for sql, _ in sql_calls
)

    assert any(
        "SET status = 'open'" in sql
        and "UPDATE ride_requests" in sql
        for sql, _ in sql_calls
    )

    event_calls = [
        values
        for sql, values in sql_calls
        if "INSERT INTO ride_cancellation_events" in sql
    ]

    assert len(event_calls) == 1
    assert event_calls[0][0] == "passenger_cancelled_booking"
    assert event_calls[0][4] == 30
    assert event_calls[0][5] == "passenger"
    assert event_calls[0][6] == "Change of travel plans"

    notification_calls = [
        values
        for sql, values in sql_calls
        if "INSERT INTO user_notifications" in sql
    ]
    assert len(notification_calls) == 1
    assert notification_calls[0] == (40, 5)

    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()
    connection.close.assert_called_once()


def test_cancel_pending_booking_does_not_release_seats(mock_database):
    connection, cursor = mock_database

    cursor.fetchone.side_effect = [
        {"ride_request_id": 10, "ride_offer_id": 20},
        {
            "id": 10,
            "passenger_id": 30,
            "status": "booking_pending",
        },
        {"id": 20, "status": "open", "driver_id": 40},
        {
            "id": 5,
            "ride_request_id": 10,
            "ride_offer_id": 20,
            "passenger_count": 2,
            "status": "pending",
        },
    ]

    result = cancel_ride_booking(
        booking_id=5,
        passenger_id=30,
        reason="Found another journey",
    )

    assert result["booking_status"] == "cancelled"
    assert result["request_status"] == "open"

    sql_calls = get_sql_calls(cursor)

    assert not any(
        "reserved_seats = reserved_seats -" in sql
        for sql, _ in sql_calls
    )

    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()


def test_passenger_cannot_cancel_another_users_booking(mock_database):
    connection, cursor = mock_database

    cursor.fetchone.side_effect = [
        {"ride_request_id": 10, "ride_offer_id": 20},
        {
            "id": 10,
            "passenger_id": 999,
            "status": "booked",
        },
    ]

    with pytest.raises(
        ValueError,
        match="not authorised",
    ):
        cancel_ride_booking(
            booking_id=5,
            passenger_id=30,
            reason="Test cancellation",
        )

    assert cursor.execute.call_count == 2
    connection.commit.assert_not_called()
    connection.rollback.assert_called_once()
    connection.close.assert_called_once()


def test_withdraw_request_cancels_confirmed_booking_and_releases_seats(
    mock_database,
):
    connection, cursor = mock_database

    cursor.fetchone.side_effect = [
        {
            "id": 10,
            "passenger_id": 30,
            "status": "booked",
        },
        {"id": 20, "status": "open"},
        {
            "id": 5,
            "passenger_count": 2,
            "status": "confirmed",
        },
    ]

    cursor.fetchall.return_value = [
        {
            "id": 5,
            "ride_offer_id": 20,
            "passenger_count": 2,
            "status": "confirmed",
        }
    ]

    result = cancel_ride_request(
        request_id=10,
        passenger_id=30,
        reason="No longer travelling",
    )

    assert result == {
        "ride_request_id": 10,
        "ride_offer_id": 20,
        "booking_id": 5,
        "request_status": "cancelled",
    }

    sql_calls = get_sql_calls(cursor)

    assert any(
        "reserved_seats = reserved_seats - %s" in sql
        for sql, _ in sql_calls
    )

    assert any(
        "UPDATE ride_bookings" in sql
        and "SET" in sql
        and "status = 'cancelled'" in sql
        for sql, _ in sql_calls
    )

    assert any(
        "UPDATE ride_requests" in sql
        and "status = 'cancelled'" in sql
        for sql, _ in sql_calls
    )

    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()


def test_driver_cancels_offer_and_reopens_affected_requests(
    mock_database,
):
    connection, cursor = mock_database

    initial_bookings = [
        {"id": 5, "ride_request_id": 10},
        {"id": 6, "ride_request_id": 11},
    ]

    locked_requests = [
        {"id": 10, "status": "booking_pending"},
        {"id": 11, "status": "booked"},
    ]

    active_bookings = [
        {
            "id": 5,
            "ride_request_id": 10,
            "passenger_count": 1,
            "status": "pending",
        },
        {
            "id": 6,
            "ride_request_id": 11,
            "passenger_count": 2,
            "status": "confirmed",
        },
    ]

    cursor.fetchall.side_effect = [
        initial_bookings,
        locked_requests,
        active_bookings,
    ]

    cursor.fetchone.return_value = {
        "id": 20,
        "driver_id": 40,
        "status": "open",
    }

    result = cancel_ride_offer(
        offer_id=20,
        driver_id=40,
        reason="Vehicle unavailable",
    )

    assert result == {
        "ride_offer_id": 20,
        "offer_status": "cancelled",
        "cancelled_booking_count": 2,
        "reopened_request_count": 2,
        "reserved_seats": 0,
    }

    sql_calls = get_sql_calls(cursor)

    request_reopen_calls = [
        values
        for sql, values in sql_calls
        if (
            "UPDATE ride_requests" in sql
            and "SET status = 'open'" in sql
        )
    ]

    assert len(request_reopen_calls) == 2

    assert any(
        "UPDATE ride_offers" in sql
        and "status = 'cancelled'" in sql
        and "reserved_seats = 0" in sql
        for sql, _ in sql_calls
    )

    event_calls = [
        values
        for sql, values in sql_calls
        if "INSERT INTO ride_cancellation_events" in sql
    ]

    # Two booking cancellation events plus one offer cancellation event.
    assert len(event_calls) == 3

    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()
    connection.close.assert_called_once()


@pytest.mark.parametrize(
    "reason",
    [
        "",
        "   ",
        "x" * 501,
        None,
    ],
)
def test_cancellation_rejects_invalid_reason(reason):
    with pytest.raises(ValueError):
        cancel_ride_booking(
            booking_id=5,
            passenger_id=30,
            reason=reason,
        )
