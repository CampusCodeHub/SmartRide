import math
import os
from decimal import (
    Decimal,
    InvalidOperation,
    ROUND_DOWN,
    ROUND_HALF_UP,
)

import pymysql
from dotenv import load_dotenv

load_dotenv()


def get_db_connection():
    """Create a TLS-secured connection to the SmartRide TiDB database."""
    required = (
        "TIDB_HOST",
        "TIDB_PORT",
        "TIDB_USER",
        "TIDB_PASSWORD",
        "TIDB_DATABASE",
    )

    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise RuntimeError(
            "Missing database configuration: " + ", ".join(missing)
        )

    return pymysql.connect(
        host=os.environ["TIDB_HOST"],
        port=int(os.environ["TIDB_PORT"]),
        user=os.environ["TIDB_USER"],
        password=os.environ["TIDB_PASSWORD"],
        database=os.environ["TIDB_DATABASE"],
        connect_timeout=10,
        ssl={"ssl": True},
        cursorclass=pymysql.cursors.DictCursor,
    )


def get_or_create_user(clerk_user_id, email, display_name, university):
    """Create a SmartRide user or return their existing database record."""
    if not clerk_user_id or not clerk_user_id.startswith("user_"):
        raise ValueError("A valid Clerk user ID is required.")

    if not email or not email.strip():
        raise ValueError("An email address is required.")

    if not display_name or not display_name.strip():
        raise ValueError("A display name is required.")

    if not university or not university.strip():
        raise ValueError("A university is required.")

    query = """
        INSERT INTO users (
            clerk_user_id,
            display_name,
            email,
            university
        )
        VALUES (%s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            id = LAST_INSERT_ID(id)
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (
                    clerk_user_id,
                    display_name.strip(),
                    email.strip().lower(),
                    university.strip(),
                ),
            )

            cursor.execute(
                """
                SELECT
                    id,
                    clerk_user_id,
                    display_name,
                    email,
                    university,
                    verification_status,
                    driver_verification_status,
                    account_status,
                    created_at,
                    updated_at
                FROM users
                WHERE clerk_user_id = %s
                """,
                (clerk_user_id,),
            )

            user = cursor.fetchone()

        connection.commit()

        if user is None:
            raise RuntimeError("Unable to retrieve the SmartRide user.")

        return user

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def _validate_coordinates(coordinates):
    """Validate geographic coordinates and return cleaned float values."""
    validated = {}

    for name, (value, minimum, maximum) in coordinates.items():
        try:
            coordinate = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid {name.replace('_', ' ')}.")

        if (
            not math.isfinite(coordinate)
            or not minimum <= coordinate <= maximum
        ):
            raise ValueError(f"Invalid {name.replace('_', ' ')}.")

        validated[name] = coordinate

    return validated


def create_ride_request(
    passenger_id,
    origin,
    destination,
    origin_latitude,
    origin_longitude,
    destination_latitude,
    destination_longitude,
    travel_date,
    departure_time,
    passenger_count,
    max_detour_minutes,
):
    """Save a geographically complete ride request and return its ID."""
    coordinates = {
        "origin_latitude": (origin_latitude, -90, 90),
        "origin_longitude": (origin_longitude, -180, 180),
        "destination_latitude": (destination_latitude, -90, 90),
        "destination_longitude": (destination_longitude, -180, 180),
    }

    validated_coordinates = _validate_coordinates(coordinates)

    query = """
        INSERT INTO ride_requests (
            passenger_id,
            origin_address,
            origin_latitude,
            origin_longitude,
            destination_address,
            destination_latitude,
            destination_longitude,
            travel_date,
            departure_time,
            passenger_count,
            max_detour_minutes,
            status
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'open')
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (
                    passenger_id,
                    origin,
                    validated_coordinates["origin_latitude"],
                    validated_coordinates["origin_longitude"],
                    destination,
                    validated_coordinates["destination_latitude"],
                    validated_coordinates["destination_longitude"],
                    travel_date,
                    departure_time,
                    passenger_count,
                    max_detour_minutes,
                ),
            )

            request_id = cursor.lastrowid

        connection.commit()
        return request_id

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def create_ride_offer(
    driver_id,
    origin,
    destination,
    origin_latitude,
    origin_longitude,
    destination_latitude,
    destination_longitude,
    travel_date,
    departure_time,
    available_seats,
    max_detour_minutes,
    estimated_total_cost=None,
    currency="GBP",
):
    """Save a driver's ride offer, including its estimated trip cost."""

    if (
        isinstance(driver_id, bool)
        or not isinstance(driver_id, int)
        or driver_id <= 0
    ):
        raise ValueError("A valid driver ID is required.")

    if not isinstance(origin, str) or not origin.strip():
        raise ValueError("A starting location is required.")

    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("A destination is required.")

    origin = origin.strip()
    destination = destination.strip()

    if len(origin) > 255 or len(destination) > 255:
        raise ValueError("Locations must be 255 characters or fewer.")

    if (
        isinstance(available_seats, bool)
        or available_seats not in (1, 2, 3, 4, 5)
    ):
        raise ValueError("Available seats must be between 1 and 5.")

    if (
        isinstance(max_detour_minutes, bool)
        or max_detour_minutes not in (5, 10, 15, 20, 30)
    ):
        raise ValueError("Invalid maximum detour time.")

    if estimated_total_cost is not None:
        try:
            estimated_total_cost = Decimal(str(estimated_total_cost))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Estimated trip cost must be a valid amount.")

        if (
            not estimated_total_cost.is_finite()
            or estimated_total_cost <= 0
            or estimated_total_cost > Decimal("99999999.99")
        ):
            raise ValueError(
                "Estimated trip cost must be greater than zero and within the supported limit."
            )

        estimated_total_cost = estimated_total_cost.quantize(
            Decimal("0.01")
        )

    if (
        not isinstance(currency, str)
        or len(currency.strip()) != 3
        or not currency.strip().isalpha()
        or not currency.strip().isascii()
    ):
        raise ValueError("Currency must be a three-letter code.")

    currency = currency.strip().upper()

    coordinates = {
        "origin_latitude": (origin_latitude, -90, 90),
        "origin_longitude": (origin_longitude, -180, 180),
        "destination_latitude": (destination_latitude, -90, 90),
        "destination_longitude": (destination_longitude, -180, 180),
    }

    validated_coordinates = _validate_coordinates(coordinates)

    query = """
        INSERT INTO ride_offers (
            driver_id,
            origin_address,
            origin_latitude,
            origin_longitude,
            destination_address,
            destination_latitude,
            destination_longitude,
            travel_date,
            departure_time,
            available_seats,
            max_detour_minutes,
            estimated_total_cost,
            currency,
            status
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'open')
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (
                    driver_id,
                    origin,
                    validated_coordinates["origin_latitude"],
                    validated_coordinates["origin_longitude"],
                    destination,
                    validated_coordinates["destination_latitude"],
                    validated_coordinates["destination_longitude"],
                    travel_date,
                    departure_time,
                    available_seats,
                    max_detour_minutes,
                    estimated_total_cost,
                    currency,
                ),
            )

            offer_id = cursor.lastrowid

        connection.commit()
        return offer_id

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def get_user_by_clerk_id(clerk_user_id):
    """Retrieve an existing SmartRide user using their Clerk ID."""
    if not clerk_user_id or not clerk_user_id.startswith("user_"):
        raise ValueError("A valid Clerk user ID is required.")

    query = """
        SELECT
            id,
            clerk_user_id,
            display_name,
            email,
            university,
            verification_status,
            driver_verification_status,
            account_status,
            created_at,
            updated_at
        FROM users
        WHERE clerk_user_id = %s
        LIMIT 1
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (clerk_user_id,))
            user = cursor.fetchone()

        return user

    finally:
        connection.close()


def set_demo_verification_status(user_id, verification_type, status):
    """
    Update a simulated student or driver verification status.

    This is for the academic demonstration only.
    It does not perform real university or driving licence verification.
    """

    if (
        isinstance(user_id, bool)
        or not isinstance(user_id, int)
        or user_id <= 0
    ):
        raise ValueError("A valid user ID is required.")

    allowed_fields = {
        "student": {
            "column": "verification_status",
            "statuses": {
                "pending",
                "demo_verified",
                "demo_rejected",
            },
        },
        "driver": {
            "column": "driver_verification_status",
            "statuses": {
                "not_submitted",
                "pending",
                "demo_verified",
                "demo_rejected",
            },
        },
    }

    if verification_type not in allowed_fields:
        raise ValueError("Invalid verification type.")

    configuration = allowed_fields[verification_type]

    if status not in configuration["statuses"]:
        raise ValueError("Invalid demo verification status.")

    # The column name comes only from the fixed allowlist above.
    column = configuration["column"]

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"UPDATE users SET `{column}` = %s WHERE id = %s",
                (status, user_id),
            )

            cursor.execute(
                """
                SELECT
                    id,
                    verification_status,
                    driver_verification_status
                FROM users
                WHERE id = %s
                LIMIT 1
                """,
                (user_id,),
            )

            user = cursor.fetchone()

            if user is None:
                raise ValueError("SmartRide user not found.")

        connection.commit()
        return user

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def get_ride_offer_for_matching(offer_id, driver_id):
    """Retrieve an open ride offer belonging to a specific driver."""

    if (
        isinstance(offer_id, bool)
        or not isinstance(offer_id, int)
        or offer_id <= 0
    ):
        raise ValueError("A valid ride offer ID is required.")

    if (
        isinstance(driver_id, bool)
        or not isinstance(driver_id, int)
        or driver_id <= 0
    ):
        raise ValueError("A valid driver ID is required.")

    query = """
        SELECT
            id,
            driver_id,
            origin_address,
            origin_latitude,
            origin_longitude,
            destination_address,
            destination_latitude,
            destination_longitude,
            travel_date,
            departure_time,
            available_seats,
            reserved_seats,
            (available_seats - reserved_seats) AS remaining_seats,
            max_detour_minutes,
            estimated_total_cost,
            currency,
            status
        FROM ride_offers
        WHERE id = %s
          AND driver_id = %s
          AND status = 'open'
        LIMIT 1
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (offer_id, driver_id))
            return cursor.fetchone()

    finally:
        connection.close()



def get_open_ride_requests_for_matching(
    travel_date,
    exclude_passenger_id=None,
):
    """
    Retrieve open passenger requests for a travel date.

    Only requests belonging to active, student-verified users
    are returned for driver-side matching.
    """

    query = """
        SELECT
            r.id,
            r.passenger_id,
            r.origin_address,
            r.origin_latitude,
            r.origin_longitude,
            r.destination_address,
            r.destination_latitude,
            r.destination_longitude,
            r.travel_date,
            r.departure_time,
            r.passenger_count,
            r.max_detour_minutes,
            r.status

        FROM ride_requests r

        INNER JOIN users u
            ON u.id = r.passenger_id

        WHERE r.travel_date = %s
          AND r.status = 'open'
          AND u.account_status = 'active'
          AND u.verification_status = 'demo_verified'
    """

    parameters = [travel_date]

    if exclude_passenger_id is not None:

        if (
            isinstance(exclude_passenger_id, bool)
            or not isinstance(exclude_passenger_id, int)
            or exclude_passenger_id <= 0
        ):
            raise ValueError("A valid passenger ID is required.")

        query += " AND r.passenger_id <> %s"
        parameters.append(exclude_passenger_id)

    query += " ORDER BY r.departure_time ASC, r.id ASC"

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, tuple(parameters))
            return cursor.fetchall()

    finally:
        connection.close()



def get_user_ride_requests(passenger_id):
    """Retrieve all ride requests belonging to a passenger."""

    if (
        isinstance(passenger_id, bool)
        or not isinstance(passenger_id, int)
        or passenger_id <= 0
    ):
        raise ValueError("A valid passenger ID is required.")

    query = """
        SELECT
            id,
            origin_address,
            destination_address,
            travel_date,
            departure_time,
            passenger_count,
            max_detour_minutes,
            status
        FROM ride_requests
        WHERE passenger_id = %s
        ORDER BY travel_date DESC, departure_time DESC, id DESC
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (passenger_id,))
            return cursor.fetchall()

    finally:
        connection.close()


def get_user_ride_offers(driver_id):
    """Retrieve all ride offers belonging to a driver."""

    if (
        isinstance(driver_id, bool)
        or not isinstance(driver_id, int)
        or driver_id <= 0
    ):
        raise ValueError("A valid driver ID is required.")

    query = """
        SELECT
            id,
            origin_address,
            destination_address,
            travel_date,
            departure_time,
            available_seats,
            max_detour_minutes,
            estimated_total_cost,
            currency,
            status
        FROM ride_offers
        WHERE driver_id = %s
        ORDER BY travel_date DESC, departure_time DESC, id DESC
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (driver_id,))
            return cursor.fetchall()

    finally:
        connection.close()


def calculate_ride_cost_breakdown(
    estimated_total_cost,
    total_passenger_count,
    request_passenger_count,
    service_fee_rate=Decimal("0.05"),
):
    """Calculate an equal per-seat share and the simulated service fee.

    total_passenger_count is the total number of passenger seats selected for
    the group. The driver is counted separately, so the trip cost is divided
    by (total_passenger_count + 1).
    """
    try:
        total_cost = Decimal(str(estimated_total_cost))
        fee_rate = Decimal(str(service_fee_rate))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Invalid ride cost or service fee rate.")

    if not total_cost.is_finite() or total_cost <= 0:
        raise ValueError("Estimated trip cost must be greater than zero.")

    if (
        isinstance(total_passenger_count, bool)
        or not isinstance(total_passenger_count, int)
        or total_passenger_count < 1
    ):
        raise ValueError(
            "The selected group must contain at least one passenger seat."
        )

    if (
        isinstance(request_passenger_count, bool)
        or not isinstance(request_passenger_count, int)
        or request_passenger_count < 1
        or request_passenger_count > total_passenger_count
    ):
        raise ValueError("Invalid passenger count for this ride request.")

    if (
        not fee_rate.is_finite()
        or fee_rate < Decimal("0")
        or fee_rate > Decimal("1")
    ):
        raise ValueError("Service fee rate must be between 0 and 1.")

    total_cost = total_cost.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )

    per_person_share = (
        total_cost / Decimal(total_passenger_count + 1)
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    gross_passenger_share = (
        per_person_share * Decimal(request_passenger_count)
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    service_fee_amount = (
        gross_passenger_share * fee_rate
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    driver_net_amount = (
        gross_passenger_share - service_fee_amount
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "estimated_total_cost": total_cost,
        "per_person_share": per_person_share,
        "gross_passenger_share": gross_passenger_share,
        "service_fee_rate": fee_rate,
        "service_fee_amount": service_fee_amount,
        "driver_net_amount": driver_net_amount,
        "currency": "GBP",
    }


def create_ride_payment(
    ride_offer_id,
    ride_request_id,
    driver_id,
    passenger_id,
    passenger_count,
    estimated_total_cost,
    total_passenger_count,
    service_fee_rate=Decimal("0.05"),
    currency="GBP",
):
    """Create or refresh one simulated cost-sharing record for a match.

    This records amounts for the academic prototype only. It does not collect
    money, process cards, or initiate a real payment.
    """
    identifiers = {
        "ride offer ID": ride_offer_id,
        "ride request ID": ride_request_id,
        "driver ID": driver_id,
        "passenger ID": passenger_id,
    }

    for label, value in identifiers.items():
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"A valid {label} is required.")

    if (
        isinstance(passenger_count, bool)
        or not isinstance(passenger_count, int)
        or passenger_count < 1
    ):
        raise ValueError("Passenger count must be at least one.")

    if (
        not isinstance(currency, str)
        or len(currency.strip()) != 3
        or not currency.strip().isalpha()
        or not currency.strip().isascii()
    ):
        raise ValueError("Currency must be a three-letter code.")

    currency = currency.strip().upper()

    if currency != "GBP":
        raise ValueError("This prototype currently supports GBP only.")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            # Read the cost from the driver's own offer instead of trusting a
            # value supplied by the browser or another caller.
            cursor.execute(
                """
                SELECT id, driver_id, estimated_total_cost, currency
                FROM ride_offers
                WHERE id = %s AND driver_id = %s
                LIMIT 1
                """,
                (ride_offer_id, driver_id),
            )

            offer = cursor.fetchone()

            if offer is None:
                raise ValueError("Ride offer not found for this driver.")

            if offer["estimated_total_cost"] is None:
                raise ValueError(
                    "This ride offer does not have an estimated total cost."
                )

            stored_cost = Decimal(str(offer["estimated_total_cost"]))
            supplied_cost = Decimal(str(estimated_total_cost))

            if supplied_cost != stored_cost:
                raise ValueError(
                    "The submitted trip cost does not match the saved ride offer."
                )

            if (offer.get("currency") or "GBP").upper() != currency:
                raise ValueError(
                    "The submitted currency does not match the saved ride offer."
                )

            cursor.execute(
                """
                SELECT id, passenger_id, passenger_count
                FROM ride_requests
                WHERE id = %s AND passenger_id = %s
                LIMIT 1
                """,
                (ride_request_id, passenger_id),
            )

            ride_request = cursor.fetchone()

            if ride_request is None:
                raise ValueError(
                    "Ride request not found for this passenger."
                )

            if int(ride_request["passenger_count"]) != passenger_count:
                raise ValueError(
                    "Passenger count does not match the saved ride request."
                )

            breakdown = calculate_ride_cost_breakdown(
                estimated_total_cost=stored_cost,
                total_passenger_count=total_passenger_count,
                request_passenger_count=passenger_count,
                service_fee_rate=service_fee_rate,
            )

            query = """
                INSERT INTO ride_payments (
                    ride_offer_id,
                    ride_request_id,
                    driver_id,
                    passenger_id,
                    passenger_count,
                    estimated_total_cost,
                    gross_passenger_share,
                    service_fee_amount,
                    driver_net_amount,
                    currency,
                    payment_status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending')
                ON DUPLICATE KEY UPDATE
                    id = LAST_INSERT_ID(id),
                    payment_status = IF(
                        estimated_total_cost <> VALUES(estimated_total_cost)
                        OR passenger_count <> VALUES(passenger_count)
                        OR gross_passenger_share <> VALUES(gross_passenger_share)
                        OR service_fee_amount <> VALUES(service_fee_amount)
                        OR driver_net_amount <> VALUES(driver_net_amount)
                        OR currency <> VALUES(currency),
                        'pending',
                        payment_status
                    ),
                    driver_id = VALUES(driver_id),
                    passenger_id = VALUES(passenger_id),
                    passenger_count = VALUES(passenger_count),
                    estimated_total_cost = VALUES(estimated_total_cost),
                    gross_passenger_share = VALUES(gross_passenger_share),
                    service_fee_amount = VALUES(service_fee_amount),
                    driver_net_amount = VALUES(driver_net_amount),
                    currency = VALUES(currency)
            """

            cursor.execute(
                query,
                (
                    ride_offer_id,
                    ride_request_id,
                    driver_id,
                    passenger_id,
                    passenger_count,
                    breakdown["estimated_total_cost"],
                    breakdown["gross_passenger_share"],
                    breakdown["service_fee_amount"],
                    breakdown["driver_net_amount"],
                    currency,
                ),
            )

            cursor.execute(
                """
                SELECT
                    id,
                    ride_offer_id,
                    ride_request_id,
                    driver_id,
                    passenger_id,
                    passenger_count,
                    estimated_total_cost,
                    gross_passenger_share,
                    service_fee_amount,
                    driver_net_amount,
                    currency,
                    payment_status,
                    created_at,
                    updated_at
                FROM ride_payments
                WHERE ride_offer_id = %s AND ride_request_id = %s
                LIMIT 1
                """,
                (ride_offer_id, ride_request_id),
            )

            payment = cursor.fetchone()

            if payment is None:
                raise RuntimeError(
                    "Unable to retrieve the saved cost-sharing record."
                )

        connection.commit()
        return payment

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def set_demo_payment_status(payment_id, passenger_id, payment_status):
    """Set a simulated payment status for the passenger who owns the row."""
    for label, value in (
        ("payment ID", payment_id),
        ("passenger ID", passenger_id),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"A valid {label} is required.")

    allowed_statuses = {"pending", "paid_demo", "failed_demo"}

    if payment_status not in allowed_statuses:
        raise ValueError("Invalid simulated payment status.")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE ride_payments
                SET payment_status = %s
                WHERE id = %s AND passenger_id = %s
                """,
                (payment_status, payment_id, passenger_id),
            )

            cursor.execute(
                """
                SELECT
                    id,
                    ride_offer_id,
                    ride_request_id,
                    driver_id,
                    passenger_id,
                    passenger_count,
                    estimated_total_cost,
                    gross_passenger_share,
                    service_fee_amount,
                    driver_net_amount,
                    currency,
                    payment_status,
                    created_at,
                    updated_at
                FROM ride_payments
                WHERE id = %s AND passenger_id = %s
                LIMIT 1
                """,
                (payment_id, passenger_id),
            )

            payment = cursor.fetchone()

            if payment is None:
                raise ValueError(
                    "Payment record not found for this passenger."
                )

        connection.commit()
        return payment

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def get_ride_payments_for_offer(ride_offer_id, driver_id):
    """Retrieve cost-sharing records for an offer owned by the driver."""
    for label, value in (
        ("ride offer ID", ride_offer_id),
        ("driver ID", driver_id),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"A valid {label} is required.")

    query = """
        SELECT
            p.id,
            p.ride_offer_id,
            p.ride_request_id,
            p.driver_id,
            p.passenger_id,
            p.passenger_count,
            p.estimated_total_cost,
            p.gross_passenger_share,
            p.service_fee_amount,
            p.driver_net_amount,
            p.currency,
            p.payment_status,
            p.created_at,
            p.updated_at,
            u.display_name AS passenger_name,
            u.email AS passenger_email
        FROM ride_payments AS p
        INNER JOIN users AS u ON u.id = p.passenger_id
        WHERE p.ride_offer_id = %s
          AND p.driver_id = %s
        ORDER BY p.id ASC
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (ride_offer_id, driver_id))
            return cursor.fetchall()

    finally:
        connection.close()


def get_user_ride_payments(passenger_id):
    """Retrieve simulated cost-sharing records belonging to a passenger."""
    if (
        isinstance(passenger_id, bool)
        or not isinstance(passenger_id, int)
        or passenger_id <= 0
    ):
        raise ValueError("A valid passenger ID is required.")

    query = """
        SELECT
            p.id,
            p.ride_offer_id,
            p.ride_request_id,
            p.driver_id,
            p.passenger_id,
            p.passenger_count,
            p.estimated_total_cost,
            p.gross_passenger_share,
            p.service_fee_amount,
            p.driver_net_amount,
            p.currency,
            p.payment_status,
            p.created_at,
            p.updated_at,
            o.origin_address,
            o.destination_address,
            o.travel_date,
            o.departure_time,
            d.display_name AS driver_name
        FROM ride_payments AS p
        INNER JOIN ride_offers AS o ON o.id = p.ride_offer_id
        INNER JOIN users AS d ON d.id = p.driver_id
        WHERE p.passenger_id = %s
        ORDER BY p.created_at DESC, p.id DESC
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (passenger_id,))
            return cursor.fetchall()

    finally:
        connection.close()

        # ==========================================================
# UNEXPECTED TRIP COST ADJUSTMENTS
# ==========================================================

ADJUSTMENT_INCIDENT_TYPES = {
    "traffic",
    "accident",
    "road_closure",
    "vehicle_issue",
    "other",
}


def calculate_ride_adjustment_breakdown(
    additional_total_cost,
    total_passenger_count,
    request_passenger_count,
    service_fee_rate=Decimal("0.05"),
):
    """
    Split an unexpected additional trip cost across the driver
    and passenger seats.

    The driver occupies one seat and each passenger occupies
    one seat.

    Passenger service fees are deducted from their contribution.
    The driver's own share is stored separately.

    Rounding remainder is assigned to the driver's share so
    the allocations reconcile exactly to the additional cost.
    """

    try:
        total_cost = Decimal(str(additional_total_cost))
        fee_rate = Decimal(str(service_fee_rate))

    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Invalid adjustment cost or service fee rate.")

    if (
        not total_cost.is_finite()
        or total_cost <= Decimal("0")
        or total_cost > Decimal("99999999.99")
    ):
        raise ValueError(
            "Additional trip cost must be greater than zero "
            "and within the supported limit."
        )

    if (
        isinstance(total_passenger_count, bool)
        or not isinstance(total_passenger_count, int)
        or total_passenger_count < 1
    ):
        raise ValueError(
            "The group must contain at least one passenger seat."
        )

    if (
        isinstance(request_passenger_count, bool)
        or not isinstance(request_passenger_count, int)
        or request_passenger_count < 1
        or request_passenger_count > total_passenger_count
    ):
        raise ValueError(
            "Invalid passenger count for this adjustment."
        )

    if (
        not fee_rate.is_finite()
        or fee_rate < Decimal("0")
        or fee_rate > Decimal("1")
    ):
        raise ValueError(
            "Service fee rate must be between 0 and 1."
        )

    total_cost = total_cost.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )

    # One driver seat plus all passenger seats.
    total_seats = total_passenger_count + 1

    # Round the per-seat allocation down to avoid distributing
    # more money than the reported additional trip cost.
    per_seat_share = (
        total_cost / Decimal(total_seats)
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_DOWN,
    )

    if per_seat_share <= Decimal("0"):
        raise ValueError(
            "The adjustment is too small to distribute "
            "across the selected seats."
        )

    passenger_share_total = (
        per_seat_share * Decimal(total_passenger_count)
    ).quantize(Decimal("0.01"))

    driver_share_amount = (
        total_cost - passenger_share_total
    ).quantize(Decimal("0.01"))

    gross_passenger_share = (
        per_seat_share * Decimal(request_passenger_count)
    ).quantize(Decimal("0.01"))

    service_fee_amount = (
        gross_passenger_share * fee_rate
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )

    driver_net_amount = (
        gross_passenger_share - service_fee_amount
    ).quantize(Decimal("0.01"))

    return {
        "additional_total_cost": total_cost,
        "per_seat_share": per_seat_share,
        "driver_share_amount": driver_share_amount,
        "passenger_share_total": passenger_share_total,
        "gross_passenger_share": gross_passenger_share,
        "service_fee_rate": fee_rate,
        "service_fee_amount": service_fee_amount,
        "driver_net_amount": driver_net_amount,
        "currency": "GBP",
    }


def _get_ride_cost_adjustment_record(cursor, adjustment_id):
    """
    Retrieve one adjustment and its passenger allocations.
    Must be called using an existing database cursor.
    """

    cursor.execute(
        """
        SELECT
            id,
            ride_offer_id,
            driver_id,
            incident_type,
            description,
            additional_total_cost,
            currency,
            total_passenger_count,
            driver_share_amount,
            passenger_share_total,
            total_service_fee_amount,
            created_at,
            updated_at
        FROM ride_cost_adjustments
        WHERE id = %s
        LIMIT 1
        """,
        (adjustment_id,),
    )

    adjustment = cursor.fetchone()

    if adjustment is None:
        return None

    cursor.execute(
        """
        SELECT
            ap.id,
            ap.adjustment_id,
            ap.ride_payment_id,
            ap.ride_request_id,
            ap.passenger_id,
            ap.passenger_count,
            ap.gross_passenger_share,
            ap.service_fee_amount,
            ap.driver_net_amount,
            ap.payment_status,
            ap.created_at,
            ap.updated_at,
            u.display_name AS passenger_name,
            r.origin_address,
            r.destination_address
        FROM ride_cost_adjustment_passengers AS ap
        INNER JOIN users AS u
            ON u.id = ap.passenger_id
        INNER JOIN ride_requests AS r
            ON r.id = ap.ride_request_id
        WHERE ap.adjustment_id = %s
        ORDER BY ap.id ASC
        """,
        (adjustment_id,),
    )

    adjustment["passengers"] = cursor.fetchall()

    return adjustment


def create_ride_cost_adjustment(
    ride_offer_id,
    driver_id,
    additional_total_cost,
    incident_type,
    description,
    selected_passengers=None,
    selected_group_passenger_count=None,
    service_fee_rate=Decimal("0.05"),
):
    """
    Create an auditable unexpected trip-cost adjustment.

    Only passengers supplied by the server-side, currently selected,
    road-verified group can receive adjustment records.

    The function independently verifies that each selected passenger
    has an existing cost-sharing payment record for this offer.

    All adjustment records are committed in one transaction.
    Original ride_payments are never modified.
    """

    # ------------------------------------------------------
    # Validate identifiers
    # ------------------------------------------------------

    for label, value in (
        ("ride offer ID", ride_offer_id),
        ("driver ID", driver_id),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value <= 0
        ):
            raise ValueError(f"A valid {label} is required.")

    # ------------------------------------------------------
    # Validate incident information
    # ------------------------------------------------------

    if (
        not isinstance(incident_type, str)
        or incident_type not in ADJUSTMENT_INCIDENT_TYPES
    ):
        raise ValueError("Invalid unexpected-trip incident type.")

    if not isinstance(description, str):
        raise ValueError("An incident explanation is required.")

    description = description.strip()

    if not description:
        raise ValueError("An incident explanation is required.")

    if len(description) > 500:
        raise ValueError(
            "The incident explanation must be 500 characters or fewer."
        )

    # ------------------------------------------------------
    # Validate additional cost and service fee
    # ------------------------------------------------------

    try:
        total_cost = Decimal(str(additional_total_cost))
        fee_rate = Decimal(str(service_fee_rate))

    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(
            "Invalid adjustment cost or service fee rate."
        )

    if (
        not total_cost.is_finite()
        or total_cost <= Decimal("0")
        or total_cost > Decimal("99999999.99")
    ):
        raise ValueError(
            "Additional trip cost must be greater than zero "
            "and within the supported limit."
        )

    if (
        not fee_rate.is_finite()
        or fee_rate < Decimal("0")
        or fee_rate > Decimal("1")
    ):
        raise ValueError(
            "Service fee rate must be between 0 and 1."
        )

    total_cost = total_cost.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )

    # ------------------------------------------------------
    # Require the current server-selected passenger group
    # ------------------------------------------------------

    if (
        not isinstance(selected_passengers, list)
        or not selected_passengers
    ):
        raise ValueError(
            "A current, road-verified passenger group is required. "
            "Refresh passenger matching and try again."
        )

    if (
        isinstance(selected_group_passenger_count, bool)
        or not isinstance(selected_group_passenger_count, int)
        or selected_group_passenger_count < 1
    ):
        raise ValueError(
            "A valid selected-group passenger count is required."
        )

    normalized_passengers = []
    seen_request_ids = set()
    passenger_seat_total = 0

    for passenger in selected_passengers:

        if not isinstance(passenger, dict):
            raise ValueError(
                "Invalid passenger information in the selected group."
            )

        request_id = passenger.get("request_id")
        passenger_id = passenger.get("passenger_id")
        passenger_count = passenger.get("passenger_count")
        road_status = passenger.get("road_route_status")

        for label, value in (
            ("request ID", request_id),
            ("passenger ID", passenger_id),
            ("passenger count", passenger_count),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value <= 0
            ):
                raise ValueError(
                    f"Invalid {label} in the selected passenger group."
                )

        if road_status != "accepted":
            raise ValueError(
                "Adjustments are only available for passengers "
                "whose road routes have been verified."
            )

        if request_id in seen_request_ids:
            raise ValueError(
                "The selected passenger group contains duplicate requests."
            )

        seen_request_ids.add(request_id)
        passenger_seat_total += passenger_count

        normalized_passengers.append({
            "request_id": request_id,
            "passenger_id": passenger_id,
            "passenger_count": passenger_count,
        })

    if passenger_seat_total != selected_group_passenger_count:
        raise ValueError(
            "The selected passenger count does not match "
            "the passenger requests."
        )

    # ------------------------------------------------------
    # Start database transaction
    # ------------------------------------------------------

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:

            # Confirm the driver's ownership of an open offer.
            cursor.execute(
                """
                SELECT
                    id,
                    driver_id,
                    available_seats,
                    currency,
                    status
                FROM ride_offers
                WHERE id = %s
                  AND driver_id = %s
                  AND status = 'open'
                LIMIT 1
                FOR UPDATE
                """,
                (ride_offer_id, driver_id),
            )

            offer = cursor.fetchone()

            if offer is None:
                raise ValueError(
                    "Ride offer not found for this driver "
                    "or is no longer open."
                )

            currency = (offer.get("currency") or "GBP").upper()

            if currency != "GBP":
                raise ValueError(
                    "Unexpected-trip adjustments currently "
                    "support GBP only."
                )

            available_seats = int(offer["available_seats"])

            if selected_group_passenger_count > available_seats:
                raise ValueError(
                    "The selected group exceeds the driver's "
                    "available seats."
                )

            # --------------------------------------------------
            # Fetch ONLY the currently selected payment records
            # --------------------------------------------------

            request_ids = [
                passenger["request_id"]
                for passenger in normalized_passengers
            ]

            placeholders = ", ".join(
                ["%s"] * len(request_ids)
            )

            query = f"""
                SELECT
                    p.id AS ride_payment_id,
                    p.ride_offer_id,
                    p.ride_request_id,
                    p.driver_id,
                    p.passenger_id,
                    p.passenger_count,
                    p.currency,

                    r.passenger_id AS request_owner_id,
                    r.passenger_count AS saved_passenger_count,
                    r.status AS request_status

                FROM ride_payments AS p

                INNER JOIN ride_requests AS r
                    ON r.id = p.ride_request_id

                WHERE p.ride_offer_id = %s
                  AND p.driver_id = %s
                  AND p.ride_request_id IN ({placeholders})

                ORDER BY p.id ASC
                FOR UPDATE
            """

            cursor.execute(
                query,
                (ride_offer_id, driver_id, *request_ids),
            )

            base_payments = cursor.fetchall()

            # Every selected request must have exactly one corresponding
            # existing cost-sharing record.
            if len(base_payments) != len(normalized_passengers):
                raise ValueError(
                    "One or more selected passengers do not have "
                    "a saved cost-sharing record. Refresh cost sharing "
                    "before reporting an adjustment."
                )

            payments_by_request = {
                int(payment["ride_request_id"]): payment
                for payment in base_payments
            }

            # --------------------------------------------------
            # Match each selected passenger to their own record
            # --------------------------------------------------

            verified_payments = []

            for selected in normalized_passengers:

                payment = payments_by_request.get(
                    selected["request_id"]
                )

                if payment is None:
                    raise ValueError(
                        "A selected passenger payment record "
                        "could not be found."
                    )

                if (
                    int(payment["passenger_id"])
                    != selected["passenger_id"]
                ):
                    raise ValueError(
                        "The selected passenger does not match "
                        "the saved payment record."
                    )

                if (
                    int(payment["request_owner_id"])
                    != selected["passenger_id"]
                ):
                    raise ValueError(
                        "The ride request does not belong "
                        "to the selected passenger."
                    )

                if (
                    int(payment["passenger_count"])
                    != selected["passenger_count"]
                    or int(payment["saved_passenger_count"])
                    != selected["passenger_count"]
                ):
                    raise ValueError(
                        "Passenger count does not match "
                        "the saved ride request."
                    )

                if payment.get("request_status") != "open":
                    raise ValueError(
                    "A selected passenger request is no longer open. "
                    "Refresh matching before reporting an adjustment."
                    )


                if (
                    (payment.get("currency") or "GBP").upper()
                    != currency
                ):
                    raise ValueError(
                        "Passenger payment currency does not match "
                        "the ride offer."
                    )

                verified_payments.append(payment)

            # --------------------------------------------------
            # Calculate every allocation before inserting rows
            # --------------------------------------------------

            allocations = []
            total_passenger_share = Decimal("0.00")
            total_service_fee = Decimal("0.00")
            driver_share_amount = None

            for payment in verified_payments:

                breakdown = calculate_ride_adjustment_breakdown(
                    additional_total_cost=total_cost,
                    total_passenger_count=selected_group_passenger_count,
                    request_passenger_count=int(
                        payment["passenger_count"]
                    ),
                    service_fee_rate=fee_rate,
                )

                if driver_share_amount is None:
                    driver_share_amount = (
                        breakdown["driver_share_amount"]
                    )

                allocations.append({
                    "ride_payment_id": payment["ride_payment_id"],
                    "ride_request_id": payment["ride_request_id"],
                    "passenger_id": payment["passenger_id"],
                    "passenger_count": payment["passenger_count"],
                    "gross_passenger_share": (
                        breakdown["gross_passenger_share"]
                    ),
                    "service_fee_amount": (
                        breakdown["service_fee_amount"]
                    ),
                    "driver_net_amount": (
                        breakdown["driver_net_amount"]
                    ),
                })

                total_passenger_share += (
                    breakdown["gross_passenger_share"]
                )

                total_service_fee += (
                    breakdown["service_fee_amount"]
                )

            # Ensure monetary totals reconcile exactly.
            total_passenger_share = total_passenger_share.quantize(
                Decimal("0.01")
            )

            total_service_fee = total_service_fee.quantize(
                Decimal("0.01")
            )

            if (
                driver_share_amount + total_passenger_share
                != total_cost
            ):
                raise RuntimeError(
                    "Adjustment allocations do not reconcile "
                    "to the additional trip cost."
                )

            # --------------------------------------------------
            # Create adjustment header
            # --------------------------------------------------

            cursor.execute(
                """
                INSERT INTO ride_cost_adjustments (
                    ride_offer_id,
                    driver_id,
                    incident_type,
                    description,
                    additional_total_cost,
                    currency,
                    total_passenger_count,
                    driver_share_amount,
                    passenger_share_total,
                    total_service_fee_amount
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
                """,
                (
                    ride_offer_id,
                    driver_id,
                    incident_type,
                    description,
                    total_cost,
                    currency,
                    selected_group_passenger_count,
                    driver_share_amount,
                    total_passenger_share,
                    total_service_fee,
                ),
            )

            adjustment_id = cursor.lastrowid

            # --------------------------------------------------
            # Create one child record per selected passenger
            # --------------------------------------------------

            for allocation in allocations:

                cursor.execute(
                    """
                    INSERT INTO ride_cost_adjustment_passengers (
                        adjustment_id,
                        ride_payment_id,
                        ride_request_id,
                        passenger_id,
                        passenger_count,
                        gross_passenger_share,
                        service_fee_amount,
                        driver_net_amount,
                        payment_status
                    )
                    VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, 'pending'
                    )
                    """,
                    (
                        adjustment_id,
                        allocation["ride_payment_id"],
                        allocation["ride_request_id"],
                        allocation["passenger_id"],
                        allocation["passenger_count"],
                        allocation["gross_passenger_share"],
                        allocation["service_fee_amount"],
                        allocation["driver_net_amount"],
                    ),
                )

            # Retrieve the completed adjustment before committing.
            result = _get_ride_cost_adjustment_record(
                cursor,
                adjustment_id,
            )

            if result is None:
                raise RuntimeError(
                    "Unable to retrieve the saved trip adjustment."
                )

        connection.commit()
        return result

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def get_ride_cost_adjustments_for_offer(
    ride_offer_id,
    driver_id,
):
    """Retrieve adjustment history for an offer owned by the driver."""

    for label, value in (
        ("ride offer ID", ride_offer_id),
        ("driver ID", driver_id),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value <= 0
        ):
            raise ValueError(f"A valid {label} is required.")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:

            cursor.execute(
                """
                SELECT id
                FROM ride_cost_adjustments
                WHERE ride_offer_id = %s
                  AND driver_id = %s
                ORDER BY created_at DESC, id DESC
                """,
                (ride_offer_id, driver_id),
            )

            adjustment_ids = cursor.fetchall()

            adjustments = []

            for record in adjustment_ids:
                adjustment = _get_ride_cost_adjustment_record(
                    cursor,
                    record["id"],
                )

                if adjustment is not None:
                    adjustments.append(adjustment)

            return adjustments

    finally:
        connection.close()


def get_user_ride_cost_adjustments(passenger_id):
    """Retrieve unexpected-trip adjustments belonging to a passenger."""

    if (
        isinstance(passenger_id, bool)
        or not isinstance(passenger_id, int)
        or passenger_id <= 0
    ):
        raise ValueError("A valid passenger ID is required.")

    query = """
        SELECT
            ap.id AS adjustment_payment_id,
            ap.adjustment_id,
            ap.ride_payment_id,
            ap.ride_request_id,
            ap.passenger_id,
            ap.passenger_count,
            ap.gross_passenger_share,
            ap.service_fee_amount,
            ap.driver_net_amount,
            ap.payment_status,
            ap.created_at AS passenger_created_at,
            ap.updated_at AS passenger_updated_at,

            a.ride_offer_id,
            a.driver_id,
            a.incident_type,
            a.description,
            a.additional_total_cost,
            a.currency,
            a.total_passenger_count,
            a.driver_share_amount,
            a.passenger_share_total,
            a.total_service_fee_amount,
            a.created_at AS adjustment_created_at,

            r.origin_address,
            r.destination_address,
            r.travel_date,
            r.departure_time,

            d.display_name AS driver_name

        FROM ride_cost_adjustment_passengers AS ap

        INNER JOIN ride_cost_adjustments AS a
            ON a.id = ap.adjustment_id

        INNER JOIN ride_requests AS r
            ON r.id = ap.ride_request_id

        INNER JOIN users AS d
            ON d.id = a.driver_id

        WHERE ap.passenger_id = %s

        ORDER BY a.created_at DESC, ap.id DESC
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (passenger_id,))
            return cursor.fetchall()

    finally:
        connection.close()


def set_demo_adjustment_payment_status(
    adjustment_payment_id,
    passenger_id,
    payment_status,
):
    """
    Update a passenger's simulated unexpected-trip adjustment status.

    A paid adjustment cannot be changed again.
    """

    for label, value in (
        ("adjustment payment ID", adjustment_payment_id),
        ("passenger ID", passenger_id),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value <= 0
        ):
            raise ValueError(f"A valid {label} is required.")

    if payment_status not in {"paid_demo", "failed_demo"}:
        raise ValueError(
            "Choose paid_demo or failed_demo."
        )

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:

            cursor.execute(
                """
                SELECT
                    id,
                    payment_status
                FROM ride_cost_adjustment_passengers
                WHERE id = %s
                  AND passenger_id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (adjustment_payment_id, passenger_id),
            )

            existing = cursor.fetchone()

            if existing is None:
                raise ValueError(
                    "Adjustment payment not found for this passenger."
                )

            if existing["payment_status"] == "paid_demo":
                raise ValueError(
                    "This adjustment has already been marked as paid."
                )

            cursor.execute(
                """
                UPDATE ride_cost_adjustment_passengers
                SET payment_status = %s
                WHERE id = %s
                  AND passenger_id = %s
                  AND payment_status <> 'paid_demo'
                """,
                (
                    payment_status,
                    adjustment_payment_id,
                    passenger_id,
                ),
            )

            # Return the complete refreshed adjustment record.
            cursor.execute(
                """
                SELECT adjustment_id
                FROM ride_cost_adjustment_passengers
                WHERE id = %s
                  AND passenger_id = %s
                """,
                (adjustment_payment_id, passenger_id),
            )

            record = cursor.fetchone()

            if record is None:
                raise ValueError(
                    "Adjustment payment could not be retrieved."
                )

            adjustment = _get_ride_cost_adjustment_record(
                cursor,
                record["adjustment_id"],
            )

            if adjustment is None:
                raise ValueError(
                    "Adjustment history could not be retrieved."
                )

            updated_payment = next(
                (
                    item
                    for item in adjustment["passengers"]
                    if item["id"] == adjustment_payment_id
                ),
                None,
            )

            if updated_payment is None:
                raise ValueError(
                    "Updated adjustment payment could not be retrieved."
                )

        connection.commit()
        return updated_payment

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def _validate_booking_id(value, label):
    """Validate a positive database ID used by booking operations."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value <= 0
    ):
        raise ValueError(f"A valid {label} is required.")


def _get_ride_booking_record(cursor, booking_id):
    """Retrieve a booking with its passenger and driver journey details."""
    cursor.execute(
        """
        SELECT
            b.id,
            b.ride_request_id,
            b.ride_offer_id,
            b.passenger_count,
            b.status,
            b.responded_at,
            b.created_at,
            b.updated_at,

            r.passenger_id,
            r.origin_address AS passenger_origin_address,
            r.destination_address AS passenger_destination_address,
            r.travel_date,
            r.departure_time,

            o.driver_id,
            o.origin_address AS driver_origin_address,
            o.destination_address AS driver_destination_address,
            o.departure_time AS driver_departure_time,
            o.available_seats,
            o.reserved_seats,
            o.estimated_total_cost,
            o.currency,

            passenger.display_name AS passenger_name,
            passenger.university AS passenger_university,
            driver.display_name AS driver_name

        FROM ride_bookings b

        JOIN ride_requests r
            ON r.id = b.ride_request_id

        JOIN ride_offers o
            ON o.id = b.ride_offer_id

        JOIN users passenger
            ON passenger.id = r.passenger_id

        JOIN users driver
            ON driver.id = o.driver_id

        WHERE b.id = %s
        LIMIT 1
        """,
        (booking_id,),
    )

    return cursor.fetchone()



def create_ride_booking(ride_request_id, ride_offer_id, passenger_id):
    """
    Create a pending booking request for an open passenger request
    and an open driver offer.

    Pending bookings do not consume seats. Seats are reserved only
    when the driver accepts the booking.

    Both passenger and driver verification are checked inside
    the database transaction.
    """
    _validate_booking_id(ride_request_id, "ride request ID")
    _validate_booking_id(ride_offer_id, "ride offer ID")
    _validate_booking_id(passenger_id, "passenger ID")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:

            # Lock the passenger request and passenger account first.
            cursor.execute(
                """
                SELECT
                    r.id,
                    r.passenger_id,
                    r.passenger_count,
                    r.travel_date,
                    r.status,
                    p.account_status AS passenger_account_status,
                    p.verification_status AS passenger_verification_status

                FROM ride_requests r

                JOIN users p
                    ON p.id = r.passenger_id

                WHERE r.id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (ride_request_id,),
            )

            ride_request = cursor.fetchone()

            if ride_request is None:
                raise ValueError("Ride request not found.")

            if ride_request["passenger_id"] != passenger_id:
                raise ValueError(
                    "You can only book using your own ride request."
                )

            if ride_request["passenger_account_status"] != "active":
                raise ValueError(
                    "Your SmartRide account is not active."
                )

            if ride_request["passenger_verification_status"] != "demo_verified":
                raise ValueError(
                    "Student verification is required before requesting a booking."
                )

            if ride_request["status"] != "open":
                raise ValueError(
                    "This ride request is not available for booking."
                )

            # Lock the driver offer and driver account next.
            cursor.execute(
                """
                SELECT
                    o.id,
                    o.driver_id,
                    o.travel_date,
                    o.available_seats,
                    o.reserved_seats,
                    o.status,

                    d.account_status AS driver_account_status,
                    d.verification_status AS driver_student_verification_status,
                    d.driver_verification_status AS driver_licence_verification_status

                FROM ride_offers o

                JOIN users d
                    ON d.id = o.driver_id

                WHERE o.id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (ride_offer_id,),
            )

            ride_offer = cursor.fetchone()

            if ride_offer is None:
                raise ValueError("Driver ride offer not found.")

            if ride_offer["driver_id"] == passenger_id:
                raise ValueError(
                    "You cannot book your own ride offer."
                )

            if ride_offer["driver_account_status"] != "active":
                raise ValueError(
                    "This driver's SmartRide account is not active."
                )

            if ride_offer["driver_student_verification_status"] != "demo_verified":
                raise ValueError(
                    "This driver has not completed student verification."
                )

            if ride_offer["driver_licence_verification_status"] != "demo_verified":
                raise ValueError(
                    "This driver has not completed driver verification."
                )

            if ride_offer["status"] != "open":
                raise ValueError(
                    "This driver ride offer is no longer open."
                )

            if ride_offer["travel_date"] != ride_request["travel_date"]:
                raise ValueError(
                    "The ride request and driver offer have different travel dates."
                )

            passenger_count = int(ride_request["passenger_count"])

            remaining_seats = (
                int(ride_offer["available_seats"])
                - int(ride_offer["reserved_seats"])
            )

            if passenger_count > remaining_seats:
                raise ValueError(
                    "There are not enough unreserved seats for this request."
                )

            # A request can have only one active booking at a time.
            cursor.execute(
                """
                SELECT id
                FROM ride_bookings
                WHERE ride_request_id = %s
                  AND status IN ('pending', 'confirmed')
                LIMIT 1
                FOR UPDATE
                """,
                (ride_request_id,),
            )

            existing_booking = cursor.fetchone()

            if existing_booking is not None:
                raise ValueError(
                    "This ride request already has an active booking."
                )

            # Create the pending booking.
            cursor.execute(
                """
                INSERT INTO ride_bookings (
                    ride_request_id,
                    ride_offer_id,
                    passenger_count,
                    status
                )
                VALUES (%s, %s, %s, 'pending')
                """,
                (
                    ride_request_id,
                    ride_offer_id,
                    passenger_count,
                ),
            )

            booking_id = cursor.lastrowid

            # Prevent another booking request for this ride request.
            cursor.execute(
                """
                UPDATE ride_requests
                SET status = 'booking_pending'
                WHERE id = %s
                  AND status = 'open'
                """,
                (ride_request_id,),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    "The ride request could not be reserved for booking."
                )

            booking = _get_ride_booking_record(
                cursor,
                booking_id,
            )

        connection.commit()
        return booking

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()



def get_driver_booking_requests(driver_id):
    """Retrieve pending booking requests for a driver's offers."""
    _validate_booking_id(driver_id, "driver ID")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    b.id,
                    b.ride_request_id,
                    b.ride_offer_id,
                    b.passenger_count,
                    b.status,
                    b.created_at,

                    r.origin_address AS passenger_origin_address,
                    r.destination_address AS passenger_destination_address,
                    r.travel_date,
                    r.departure_time,

                    o.origin_address AS driver_origin_address,
                    o.destination_address AS driver_destination_address,
                    o.available_seats,
                    o.reserved_seats,

                    passenger.display_name AS passenger_name,
                    passenger.university AS passenger_university

                FROM ride_bookings b

                JOIN ride_requests r
                    ON r.id = b.ride_request_id

                JOIN ride_offers o
                    ON o.id = b.ride_offer_id

                JOIN users passenger
                    ON passenger.id = r.passenger_id

                WHERE o.driver_id = %s
                  AND b.status = 'pending'

                ORDER BY b.created_at ASC, b.id ASC
                """,
                (driver_id,),
            )

            return cursor.fetchall()

    finally:
        connection.close()


def get_user_ride_bookings(passenger_id):
    """Retrieve a passenger's booking history."""
    _validate_booking_id(passenger_id, "passenger ID")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    b.id,
                    b.ride_request_id,
                    b.ride_offer_id,
                    b.passenger_count,
                    b.status,
                    b.responded_at,
                    b.created_at,
                    b.updated_at,

                    r.origin_address AS passenger_origin_address,
                    r.destination_address AS passenger_destination_address,
                    r.travel_date,
                    r.departure_time,

                    o.origin_address AS driver_origin_address,
                    o.destination_address AS driver_destination_address,
                    o.departure_time AS driver_departure_time,
                    o.available_seats,
                    o.reserved_seats,
                    o.estimated_total_cost,
                    o.currency,

                    driver.display_name AS driver_name

                FROM ride_bookings b

                JOIN ride_requests r
                    ON r.id = b.ride_request_id

                JOIN ride_offers o
                    ON o.id = b.ride_offer_id

                JOIN users driver
                    ON driver.id = o.driver_id

                WHERE r.passenger_id = %s

                ORDER BY b.created_at DESC, b.id DESC
                """,
                (passenger_id,),
            )

            return cursor.fetchall()

    finally:
        connection.close()



def accept_ride_booking(booking_id, driver_id):
    """
    Accept a pending booking and reserve seats transactionally.

    The ride request, ride offer and booking are locked in that order.
    Passenger and driver account verification is checked again
    before the booking can be confirmed.

    A conditional capacity update prevents overbooking.
    """
    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(driver_id, "driver ID")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:

            # Read the booking's relationship IDs.
            cursor.execute(
                """
                SELECT
                    ride_request_id,
                    ride_offer_id
                FROM ride_bookings
                WHERE id = %s
                LIMIT 1
                """,
                (booking_id,),
            )

            booking_reference = cursor.fetchone()

            if booking_reference is None:
                raise ValueError("Booking not found.")

            ride_request_id = booking_reference["ride_request_id"]
            ride_offer_id = booking_reference["ride_offer_id"]

            # Lock order: passenger request/account, driver offer/account,
            # then booking.

            # Lock the passenger request and passenger account.
            cursor.execute(
                """
                SELECT
                    r.id,
                    r.passenger_id,
                    r.passenger_count,
                    r.status,

                    p.account_status AS passenger_account_status,
                    p.verification_status AS passenger_verification_status

                FROM ride_requests r

                JOIN users p
                    ON p.id = r.passenger_id

                WHERE r.id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (ride_request_id,),
            )

            ride_request = cursor.fetchone()

            if ride_request is None:
                raise ValueError("Passenger ride request not found.")

            if ride_request["passenger_account_status"] != "active":
                raise ValueError(
                    "The passenger's SmartRide account is not active."
                )

            if ride_request["passenger_verification_status"] != "demo_verified":
                raise ValueError(
                    "The passenger's student verification is no longer valid."
                )

            # Lock the driver offer and driver account.
            cursor.execute(
                """
                SELECT
                    o.id,
                    o.driver_id,
                    o.available_seats,
                    o.reserved_seats,
                    o.status,

                    d.account_status AS driver_account_status,
                    d.verification_status AS driver_student_verification_status,
                    d.driver_verification_status AS driver_licence_verification_status

                FROM ride_offers o

                JOIN users d
                    ON d.id = o.driver_id

                WHERE o.id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (ride_offer_id,),
            )

            ride_offer = cursor.fetchone()

            if ride_offer is None:
                raise ValueError("Driver ride offer not found.")

            if ride_offer["driver_id"] != driver_id:
                raise ValueError(
                    "You are not authorised to accept this booking."
                )

            if ride_offer["driver_account_status"] != "active":
                raise ValueError(
                    "Your SmartRide account is not active."
                )

            if ride_offer["driver_student_verification_status"] != "demo_verified":
                raise ValueError(
                    "Student verification is required before accepting bookings."
                )

            if ride_offer["driver_licence_verification_status"] != "demo_verified":
                raise ValueError(
                    "Driver verification is required before accepting bookings."
                )

            # Lock the booking itself.
            cursor.execute(
                """
                SELECT
                    id,
                    ride_request_id,
                    ride_offer_id,
                    passenger_count,
                    status
                FROM ride_bookings
                WHERE id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (booking_id,),
            )

            booking = cursor.fetchone()

            if booking is None:
                raise ValueError("Booking not found.")

            if booking["status"] != "pending":
                raise ValueError(
                    "This booking is no longer awaiting a response."
                )

            if ride_request["status"] != "booking_pending":
                raise ValueError(
                    "The passenger ride request is no longer awaiting confirmation."
                )

            if ride_offer["status"] != "open":
                raise ValueError(
                    "This driver ride offer is no longer open."
                )

            passenger_count = int(booking["passenger_count"])

            if passenger_count != int(ride_request["passenger_count"]):
                raise ValueError(
                    "The booking passenger count no longer matches the ride request."
                )

            # Reserve seats only if sufficient capacity remains.
            cursor.execute(
                """
                UPDATE ride_offers
                SET reserved_seats = reserved_seats + %s
                WHERE id = %s
                  AND status = 'open'
                  AND reserved_seats + %s <= available_seats
                """,
                (
                    passenger_count,
                    ride_offer_id,
                    passenger_count,
                ),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    "There are no longer enough seats available for this booking."
                )

            # Confirm the booking.
            cursor.execute(
                """
                UPDATE ride_bookings
                SET
                    status = 'confirmed',
                    responded_at = CURRENT_TIMESTAMP
                WHERE id = %s
                  AND status = 'pending'
                """,
                (booking_id,),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    "The booking could not be confirmed."
                )

            # Update the passenger's ride request.
            cursor.execute(
                """
                UPDATE ride_requests
                SET status = 'booked'
                WHERE id = %s
                  AND status = 'booking_pending'
                """,
                (ride_request_id,),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    "The passenger ride request could not be confirmed."
                )

            updated_booking = _get_ride_booking_record(
                cursor,
                booking_id,
            )

        connection.commit()
        return updated_booking

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()



def reject_ride_booking(booking_id, driver_id):
    """Reject a pending booking and reopen the passenger's request."""
    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(driver_id, "driver ID")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:

            # Read the booking's immutable relationship IDs first.
            cursor.execute(
                """
                SELECT
                    ride_request_id,
                    ride_offer_id
                FROM ride_bookings
                WHERE id = %s
                LIMIT 1
                """,
                (booking_id,),
            )

            booking_reference = cursor.fetchone()

            if booking_reference is None:
                raise ValueError("Booking not found.")

            ride_request_id = booking_reference["ride_request_id"]
            ride_offer_id = booking_reference["ride_offer_id"]

            # Keep the same lock order as acceptance.
            cursor.execute(
                """
                SELECT id, status
                FROM ride_requests
                WHERE id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (ride_request_id,),
            )

            ride_request = cursor.fetchone()

            if ride_request is None:
                raise ValueError("Passenger ride request not found.")

            cursor.execute(
                """
                SELECT id, driver_id
                FROM ride_offers
                WHERE id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (ride_offer_id,),
            )

            ride_offer = cursor.fetchone()

            if ride_offer is None:
                raise ValueError("Driver ride offer not found.")

            cursor.execute(
                """
                SELECT id, status
                FROM ride_bookings
                WHERE id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (booking_id,),
            )

            booking = cursor.fetchone()

            if booking is None:
                raise ValueError("Booking not found.")

            if ride_offer["driver_id"] != driver_id:
                raise ValueError(
                    "You are not authorised to reject this booking."
                )

            if booking["status"] != "pending":
                raise ValueError(
                    "This booking is no longer awaiting a response."
                )

            if ride_request["status"] != "booking_pending":
                raise ValueError(
                    "The passenger ride request is no longer awaiting confirmation."
                )

            cursor.execute(
                """
                UPDATE ride_bookings
                SET
                    status = 'rejected',
                    responded_at = CURRENT_TIMESTAMP
                WHERE id = %s
                  AND status = 'pending'
                """,
                (booking_id,),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    "The booking could not be rejected."
                )

            cursor.execute(
                """
                UPDATE ride_requests
                SET status = 'open'
                WHERE id = %s
                  AND status = 'booking_pending'
                """,
                (ride_request_id,),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    "The passenger ride request could not be reopened."
                )

            updated_booking = _get_ride_booking_record(
                cursor,
                booking_id,
            )

        connection.commit()
        return updated_booking

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def get_user_ride_request_for_matching(ride_request_id, passenger_id):
    """Retrieve an open ride request owned by the signed-in passenger."""
    _validate_booking_id(ride_request_id, "ride request ID")
    _validate_booking_id(passenger_id, "passenger ID")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    passenger_id,
                    origin_address,
                    origin_latitude,
                    origin_longitude,
                    destination_address,
                    destination_latitude,
                    destination_longitude,
                    travel_date,
                    departure_time,
                    passenger_count,
                    max_detour_minutes,
                    status
                FROM ride_requests
                WHERE id = %s
                  AND passenger_id = %s
                  AND status = 'open'
                LIMIT 1
                """,
                (ride_request_id, passenger_id),
            )

            return cursor.fetchone()

    finally:
        connection.close()


def get_open_ride_offers_for_matching(travel_date, exclude_driver_id):
    """
    Retrieve open offers with remaining seats from active,
    student-verified and driver-verified users.
    """
    _validate_booking_id(exclude_driver_id, "user ID")

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    o.id,
                    o.driver_id,
                    o.origin_address,
                    o.origin_latitude,
                    o.origin_longitude,
                    o.destination_address,
                    o.destination_latitude,
                    o.destination_longitude,
                    o.travel_date,
                    o.departure_time,
                    o.available_seats,
                    o.reserved_seats,
                    (o.available_seats - o.reserved_seats)
                        AS remaining_seats,
                    o.max_detour_minutes,
                    o.estimated_total_cost,
                    o.currency,
                    o.status,

                    u.display_name AS driver_name,
                    u.university AS driver_university

                FROM ride_offers o

                JOIN users u
                    ON u.id = o.driver_id

                WHERE o.travel_date = %s
                  AND o.driver_id <> %s
                  AND o.status = 'open'
                  AND o.available_seats > o.reserved_seats
                  AND u.account_status = 'active'
                  AND u.verification_status = 'demo_verified'
                  AND u.driver_verification_status = 'demo_verified'

                ORDER BY o.departure_time ASC, o.id ASC
                """,
                (travel_date, exclude_driver_id),
            )

            return cursor.fetchall()

    finally:
        connection.close()
