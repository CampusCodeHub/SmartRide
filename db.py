import json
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

from services.accessibility import (
    normalise_accessibility_options,
    decode_accessibility_options,
    accessibility_requirements_supported,
)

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


def _validate_vehicle_text(value, label, max_length, required=True):
    """Validate and normalise a short vehicle text field."""
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text.")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{label} is required.")
    if len(value) > max_length:
        raise ValueError(f"{label} must be {max_length} characters or fewer.")
    return value or None


def _validate_vehicle_id(vehicle_id):
    if (
        isinstance(vehicle_id, bool)
        or not isinstance(vehicle_id, int)
        or vehicle_id <= 0
    ):
        raise ValueError("A valid vehicle ID is required.")


def _get_active_driver_vehicle(cursor, vehicle_id, driver_id):
    """Return an active vehicle owned by this driver, or raise ValueError."""
    cursor.execute(
        """
        SELECT id, passenger_capacity
        FROM vehicles
        WHERE id = %s AND driver_id = %s AND is_active = 1
        LIMIT 1
        """,
        (vehicle_id, driver_id),
    )
    vehicle = cursor.fetchone()
    if vehicle is None:
        raise ValueError("Choose an active vehicle registered to your account.")
    return vehicle


def create_vehicle(
    driver_id,
    make,
    model,
    model_year,
    colour,
    registration_number,
    passenger_capacity,
    photo_url=None,
    body_type="other",
    luggage_capacity=None,
    fuel_type=None,
    pets_allowed=False,
    bike_rack_available=False,
    accessibility_features=None,
):
    """Register a vehicle for a SmartRide driver."""
    if isinstance(driver_id, bool) or not isinstance(driver_id, int) or driver_id <= 0:
        raise ValueError("A valid driver ID is required.")
    if isinstance(model_year, bool) or not isinstance(model_year, int) or not 1900 <= model_year <= 2100:
        raise ValueError("Enter a valid vehicle model year.")
    if isinstance(passenger_capacity, bool) or not isinstance(passenger_capacity, int) or not 1 <= passenger_capacity <= 8:
        raise ValueError("Passenger capacity must be between 1 and 8.")
    if not isinstance(pets_allowed, (bool, int)) or pets_allowed not in (False, True, 0, 1):
        raise ValueError("Pets allowed must be a boolean value.")
    if not isinstance(bike_rack_available, (bool, int)) or bike_rack_available not in (False, True, 0, 1):
        raise ValueError("Bike rack availability must be a boolean value.")

    make = _validate_vehicle_text(make, "Vehicle make", 60)
    model = _validate_vehicle_text(model, "Vehicle model", 80)
    colour = _validate_vehicle_text(colour, "Vehicle colour", 40)
    registration_number = _validate_vehicle_text(
        registration_number, "Registration number", 15
    ).upper().replace(" ", "")
    body_type = _validate_vehicle_text(body_type, "Body type", 30)
    luggage_capacity = _validate_vehicle_text(
        luggage_capacity, "Luggage capacity", 10, required=False
    )
    fuel_type = _validate_vehicle_text(fuel_type, "Fuel type", 20, required=False)
    photo_url = _validate_vehicle_text(photo_url, "Vehicle photo URL", 500, required=False)

    if accessibility_features is None:
        accessibility_features = []
    if not isinstance(accessibility_features, (list, tuple)) or any(
        not isinstance(item, str) or not item.strip() for item in accessibility_features
    ):
        raise ValueError("Accessibility features must be a list of text values.")
    accessibility_features = sorted({item.strip() for item in accessibility_features})

    query = """
        INSERT INTO vehicles (
            driver_id, make, model, model_year, colour, registration_number,
            passenger_capacity, photo_url, body_type, luggage_capacity,
            fuel_type, pets_allowed, bike_rack_available, accessibility_features,
            is_active
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
    """
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (
                driver_id, make, model, model_year, colour, registration_number,
                passenger_capacity, photo_url, body_type, luggage_capacity,
                fuel_type, int(bool(pets_allowed)), int(bool(bike_rack_available)),
                json.dumps(accessibility_features) if accessibility_features else None,
            ))
            vehicle_id = cursor.lastrowid
        connection.commit()
        return vehicle_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_driver_vehicles(driver_id, include_inactive=False):
    """List vehicles registered by a driver, newest first."""
    if isinstance(driver_id, bool) or not isinstance(driver_id, int) or driver_id <= 0:
        raise ValueError("A valid driver ID is required.")
    query = """
        SELECT id, driver_id, make, model, model_year, colour,
               registration_number, passenger_capacity, photo_url,
               body_type, luggage_capacity, fuel_type, pets_allowed,
               bike_rack_available, accessibility_features, is_active,
               created_at, updated_at
        FROM vehicles
        WHERE driver_id = %s
    """
    if not include_inactive:
        query += " AND is_active = 1"
    query += " ORDER BY created_at DESC, id DESC"
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (driver_id,))
            vehicles = cursor.fetchall()
            for vehicle in vehicles:
                features = vehicle.get("accessibility_features")
                if isinstance(features, str):
                    try:
                        features = json.loads(features)
                    except (TypeError, ValueError):
                        features = []
                vehicle["accessibility_features"] = features or []
            return vehicles
    finally:
        connection.close()


def update_vehicle(
    vehicle_id, driver_id, make, model, model_year, colour,
    registration_number, passenger_capacity, photo_url=None,
    body_type="other", luggage_capacity=None, fuel_type=None,
    pets_allowed=False, bike_rack_available=False, accessibility_features=None,
):
    """Edit a vehicle only when it belongs to the requesting driver."""
    _validate_vehicle_id(vehicle_id)
    if isinstance(driver_id, bool) or not isinstance(driver_id, int) or driver_id <= 0:
        raise ValueError("A valid driver ID is required.")
    if isinstance(model_year, bool) or not isinstance(model_year, int) or not 1900 <= model_year <= 2100:
        raise ValueError("Enter a valid vehicle model year.")
    if isinstance(passenger_capacity, bool) or not isinstance(passenger_capacity, int) or not 1 <= passenger_capacity <= 8:
        raise ValueError("Passenger capacity must be between 1 and 8.")
    if pets_allowed not in (False, True, 0, 1) or bike_rack_available not in (False, True, 0, 1):
        raise ValueError("Vehicle feature flags must be boolean values.")
    make = _validate_vehicle_text(make, "Vehicle make", 60)
    model = _validate_vehicle_text(model, "Vehicle model", 80)
    colour = _validate_vehicle_text(colour, "Vehicle colour", 40)
    registration_number = _validate_vehicle_text(registration_number, "Registration number", 15).upper().replace(" ", "")
    body_type = _validate_vehicle_text(body_type, "Body type", 30)
    luggage_capacity = _validate_vehicle_text(luggage_capacity, "Luggage capacity", 10, required=False)
    fuel_type = _validate_vehicle_text(fuel_type, "Fuel type", 20, required=False)
    photo_url = _validate_vehicle_text(photo_url, "Vehicle photo URL", 500, required=False)
    if accessibility_features is None:
        accessibility_features = []
    if not isinstance(accessibility_features, (list, tuple)) or any(not isinstance(item, str) or not item.strip() for item in accessibility_features):
        raise ValueError("Accessibility features must be a list of text values.")
    accessibility_features = sorted({item.strip() for item in accessibility_features})

    query = """
        UPDATE vehicles
        SET make = %s, model = %s, model_year = %s, colour = %s,
            registration_number = %s, passenger_capacity = %s,
            photo_url = %s, body_type = %s, luggage_capacity = %s,
            fuel_type = %s, pets_allowed = %s, bike_rack_available = %s,
            accessibility_features = %s
        WHERE id = %s AND driver_id = %s
    """
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM ride_offers
                WHERE vehicle_id = %s
                  AND driver_id = %s
                  AND status = 'open'
                  AND available_seats > %s
                LIMIT 1
                """,
                (vehicle_id, driver_id, passenger_capacity),
            )
            if cursor.fetchone() is not None:
                raise ValueError(
                    "Passenger capacity cannot be lower than the seats advertised on an open ride offer."
                )
            cursor.execute(query, (
                make, model, model_year, colour, registration_number,
                passenger_capacity, photo_url, body_type, luggage_capacity,
                fuel_type, int(bool(pets_allowed)), int(bool(bike_rack_available)),
                json.dumps(accessibility_features) if accessibility_features else None,
                vehicle_id, driver_id,
            ))
            updated = cursor.rowcount == 1
            if not updated:
                cursor.execute("SELECT 1 FROM vehicles WHERE id = %s AND driver_id = %s LIMIT 1", (vehicle_id, driver_id))
                updated = cursor.fetchone() is not None
        if updated:
            connection.commit()
        else:
            connection.rollback()
        return updated
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def deactivate_vehicle(vehicle_id, driver_id):
    """Deactivate a driver's vehicle without deleting historical records."""
    _validate_vehicle_id(vehicle_id)
    if isinstance(driver_id, bool) or not isinstance(driver_id, int) or driver_id <= 0:
        raise ValueError("A valid driver ID is required.")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM ride_offers
                WHERE vehicle_id = %s AND driver_id = %s AND status = 'open'
                LIMIT 1
                """,
                (vehicle_id, driver_id),
            )
            if cursor.fetchone() is not None:
                raise ValueError(
                    "This vehicle is linked to an open ride offer. Cancel or complete that offer before deactivating the vehicle."
                )
            cursor.execute(
                "UPDATE vehicles SET is_active = 0 WHERE id = %s AND driver_id = %s AND is_active = 1",
                (vehicle_id, driver_id),
            )
            deactivated = cursor.rowcount == 1
        if deactivated:
            connection.commit()
        else:
            connection.rollback()
        return deactivated
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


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
    women_only=False,
    accessibility_required=False,
    accessibility_needs=None,
):
    """Save a passenger request with optional matching preferences."""
    coordinates = {
        "origin_latitude": (origin_latitude, -90, 90),
        "origin_longitude": (origin_longitude, -180, 180),
        "destination_latitude": (destination_latitude, -90, 90),
        "destination_longitude": (destination_longitude, -180, 180),
    }

    validated_coordinates = _validate_coordinates(coordinates)
    accessibility_needs = normalise_accessibility_options(accessibility_needs)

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
            women_only,
            accessibility_required,
            accessibility_needs,
            status
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'open')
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
                    int(bool(women_only)),
                    int(bool(accessibility_required or accessibility_needs)),
                    json.dumps(accessibility_needs) if accessibility_needs else None,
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
    women_only=False,
    accessibility_supported=False,
    accessibility_capabilities=None,
    vehicle_id=None,
):
    """Save a driver's ride offer with optional inclusion preferences."""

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

    if vehicle_id is not None:
        _validate_vehicle_id(vehicle_id)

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
    accessibility_capabilities = normalise_accessibility_options(
        accessibility_capabilities
    )

    query = """
        INSERT INTO ride_offers (
            driver_id,
            vehicle_id,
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
            women_only,
            accessibility_supported,
            accessibility_capabilities,
            status
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'open')
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            if vehicle_id is not None:
                vehicle = _get_active_driver_vehicle(cursor, vehicle_id, driver_id)
                if available_seats > vehicle["passenger_capacity"]:
                    raise ValueError(
                        "Available seats cannot exceed the selected vehicle's passenger capacity."
                    )

            cursor.execute(
                query,
                (
                    driver_id,
                    vehicle_id,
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
                    int(bool(women_only)),
                    int(bool(accessibility_supported or accessibility_capabilities)),
                    json.dumps(accessibility_capabilities) if accessibility_capabilities else None,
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
            vehicle_id,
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
            women_only,
            accessibility_supported,
            accessibility_capabilities,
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
            offer = cursor.fetchone()
            if offer is not None:
                offer["accessibility_capabilities"] = decode_accessibility_options(
                    offer.get("accessibility_capabilities")
                )
            return offer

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
            r.women_only,
            r.accessibility_required,
            r.accessibility_needs,
            r.status,
            COALESCE(review_summary.average_rating, 0) AS passenger_average_rating,
            COALESCE(review_summary.review_count, 0) AS passenger_review_count,
            u.display_name AS passenger_name

        FROM ride_requests r

        INNER JOIN users u
            ON u.id = r.passenger_id

        LEFT JOIN (
            SELECT reviewee_user_id, AVG(rating) AS average_rating,
                   COUNT(*) AS review_count
            FROM ride_reviews
            GROUP BY reviewee_user_id
        ) review_summary ON review_summary.reviewee_user_id = r.passenger_id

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
            requests = cursor.fetchall()
            for item in requests:
                item["accessibility_needs"] = decode_accessibility_options(
                    item.get("accessibility_needs")
                )
            return requests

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
            women_only,
            accessibility_required,
            accessibility_needs,
            status
        FROM ride_requests
        WHERE passenger_id = %s
        ORDER BY travel_date DESC, departure_time DESC, id DESC
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (passenger_id,))
            requests = cursor.fetchall()
            for item in requests:
                item["accessibility_needs"] = decode_accessibility_options(
                    item.get("accessibility_needs")
                )
            return requests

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
            o.id,
            o.vehicle_id,
            v.make AS vehicle_make,
            v.model AS vehicle_model,
            v.model_year AS vehicle_model_year,
            v.colour AS vehicle_colour,
            v.registration_number AS vehicle_registration_number,
            v.passenger_capacity AS vehicle_passenger_capacity,
            v.body_type AS vehicle_body_type,
            v.luggage_capacity AS vehicle_luggage_capacity,
            v.fuel_type AS vehicle_fuel_type,
            v.pets_allowed AS vehicle_pets_allowed,
            v.bike_rack_available AS vehicle_bike_rack_available,
            v.accessibility_features AS vehicle_accessibility_features,
            o.origin_address,
            o.destination_address,
            o.travel_date,
            o.departure_time,
            o.available_seats,
            o.max_detour_minutes,
            o.estimated_total_cost,
            o.currency,
            o.women_only,
            o.accessibility_supported,
            o.accessibility_capabilities,
            o.status
        FROM ride_offers AS o
        LEFT JOIN vehicles AS v ON v.id = o.vehicle_id
        WHERE o.driver_id = %s
        ORDER BY o.travel_date DESC, o.departure_time DESC, o.id DESC
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (driver_id,))
            offers = cursor.fetchall()
            for item in offers:
                item["accessibility_capabilities"] = decode_accessibility_options(
                    item.get("accessibility_capabilities")
                )
                vehicle_features = item.get("vehicle_accessibility_features")
                if isinstance(vehicle_features, str):
                    try:
                        vehicle_features = json.loads(vehicle_features)
                    except (TypeError, ValueError):
                        vehicle_features = []
                item["vehicle_accessibility_features"] = vehicle_features or []
            return offers

    finally:
        connection.close()


def get_editable_ride_request(request_id, passenger_id):
    """Return a passenger's open request only when it has no active or completed booking."""
    if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id <= 0:
        raise ValueError("A valid ride request ID is required.")
    if isinstance(passenger_id, bool) or not isinstance(passenger_id, int) or passenger_id <= 0:
        raise ValueError("A valid passenger ID is required.")

    query = """
        SELECT
            r.id, r.origin_address, r.origin_latitude, r.origin_longitude,
            r.destination_address, r.destination_latitude, r.destination_longitude,
            r.travel_date, r.departure_time, r.passenger_count,
            r.max_detour_minutes, r.women_only, r.accessibility_required,
            r.accessibility_needs, r.status
        FROM ride_requests AS r
        WHERE r.id = %s
          AND r.passenger_id = %s
          AND r.status = 'open'
          AND NOT EXISTS (
              SELECT 1 FROM ride_bookings AS b
              WHERE b.ride_request_id = r.id
                AND b.status IN ('pending', 'confirmed', 'in_progress', 'completed')
          )
        LIMIT 1
    """
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (request_id, passenger_id))
            record = cursor.fetchone()
            if record:
                record["accessibility_needs"] = decode_accessibility_options(
                    record.get("accessibility_needs")
                )
            return record
    finally:
        connection.close()


def update_ride_request(
    request_id, passenger_id, origin, destination,
    origin_latitude, origin_longitude,
    destination_latitude, destination_longitude,
    travel_date, departure_time, passenger_count, max_detour_minutes,
    women_only=False, accessibility_required=False, accessibility_needs=None,
):
    """Update an open passenger request without changing a booked journey."""
    if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id <= 0:
        raise ValueError("A valid ride request ID is required.")
    if isinstance(passenger_id, bool) or not isinstance(passenger_id, int) or passenger_id <= 0:
        raise ValueError("A valid passenger ID is required.")
    if not isinstance(origin, str) or not origin.strip() or len(origin.strip()) > 255:
        raise ValueError("A valid starting location is required.")
    if not isinstance(destination, str) or not destination.strip() or len(destination.strip()) > 255:
        raise ValueError("A valid destination is required.")
    if passenger_count not in (1, 2, 3, 4, 5) or isinstance(passenger_count, bool):
        raise ValueError("Passenger count must be between 1 and 5.")
    if max_detour_minutes not in (5, 10, 15, 20, 30) or isinstance(max_detour_minutes, bool):
        raise ValueError("Invalid maximum detour time.")

    coordinates = _validate_coordinates({
        "origin_latitude": (origin_latitude, -90, 90),
        "origin_longitude": (origin_longitude, -180, 180),
        "destination_latitude": (destination_latitude, -90, 90),
        "destination_longitude": (destination_longitude, -180, 180),
    })
    accessibility_needs = normalise_accessibility_options(accessibility_needs)

    query = """
        UPDATE ride_requests
        SET origin_address = %s,
            origin_latitude = %s,
            origin_longitude = %s,
            destination_address = %s,
            destination_latitude = %s,
            destination_longitude = %s,
            travel_date = %s,
            departure_time = %s,
            passenger_count = %s,
            max_detour_minutes = %s,
            women_only = %s,
            accessibility_required = %s,
            accessibility_needs = %s
        WHERE id = %s
          AND passenger_id = %s
          AND status = 'open'
          AND NOT EXISTS (
              SELECT 1 FROM ride_bookings AS b
              WHERE b.ride_request_id = ride_requests.id
                AND b.status IN ('pending', 'confirmed', 'in_progress', 'completed')
          )
    """
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (
                origin.strip(), coordinates["origin_latitude"], coordinates["origin_longitude"],
                destination.strip(), coordinates["destination_latitude"], coordinates["destination_longitude"],
                travel_date, departure_time, passenger_count, max_detour_minutes,
                int(bool(women_only)), int(bool(accessibility_required or accessibility_needs)),
                json.dumps(accessibility_needs) if accessibility_needs else None,
                request_id, passenger_id,
            ))
            updated = cursor.rowcount == 1
            if not updated:
                # MySQL-compatible drivers report zero changed rows when a
                # user saves the form without changing any values. Confirm
                # that the listing is still editable before reporting success.
                cursor.execute(
                    """
                    SELECT 1 FROM ride_requests AS r
                    WHERE r.id = %s AND r.passenger_id = %s
                      AND r.status = 'open'
                      AND NOT EXISTS (
                          SELECT 1 FROM ride_bookings AS b
                          WHERE b.ride_request_id = r.id
                            AND b.status IN ('pending', 'confirmed', 'in_progress', 'completed')
                      )
                    LIMIT 1
                    """,
                    (request_id, passenger_id),
                )
                updated = cursor.fetchone() is not None
        if updated:
            connection.commit()
        else:
            connection.rollback()
        return updated
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_editable_ride_offer(offer_id, driver_id):
    """Return a driver's open offer only when it has no active or completed booking."""
    if isinstance(offer_id, bool) or not isinstance(offer_id, int) or offer_id <= 0:
        raise ValueError("A valid ride offer ID is required.")
    if isinstance(driver_id, bool) or not isinstance(driver_id, int) or driver_id <= 0:
        raise ValueError("A valid driver ID is required.")

    query = """
        SELECT
            o.id, o.origin_address, o.origin_latitude, o.origin_longitude,
            o.destination_address, o.destination_latitude, o.destination_longitude,
            o.travel_date, o.departure_time, o.available_seats,
            o.max_detour_minutes, o.estimated_total_cost, o.currency,
            o.women_only, o.accessibility_supported,
            o.accessibility_capabilities, o.status, o.vehicle_id,
            v.make AS vehicle_make, v.model AS vehicle_model,
            v.model_year AS vehicle_model_year, v.colour AS vehicle_colour,
            v.registration_number AS vehicle_registration_number,
            v.passenger_capacity AS vehicle_passenger_capacity
        FROM ride_offers AS o
        LEFT JOIN vehicles AS v ON v.id = o.vehicle_id
        WHERE o.id = %s
          AND o.driver_id = %s
          AND o.status = 'open'
          AND NOT EXISTS (
              SELECT 1 FROM ride_bookings AS b
              WHERE b.ride_offer_id = o.id
                AND b.status IN ('pending', 'confirmed', 'in_progress', 'completed')
          )
        LIMIT 1
    """
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (offer_id, driver_id))
            record = cursor.fetchone()
            if record:
                record["accessibility_capabilities"] = decode_accessibility_options(
                    record.get("accessibility_capabilities")
                )
            return record
    finally:
        connection.close()


def update_ride_offer(
    offer_id, driver_id, origin, destination,
    origin_latitude, origin_longitude,
    destination_latitude, destination_longitude,
    travel_date, departure_time, available_seats, max_detour_minutes,
    estimated_total_cost, currency="GBP", women_only=False,
    accessibility_supported=False, accessibility_capabilities=None,
    vehicle_id=None,
):
    """Update an open driver offer only while no booking is active or completed."""
    if isinstance(offer_id, bool) or not isinstance(offer_id, int) or offer_id <= 0:
        raise ValueError("A valid ride offer ID is required.")
    if isinstance(driver_id, bool) or not isinstance(driver_id, int) or driver_id <= 0:
        raise ValueError("A valid driver ID is required.")
    if not isinstance(origin, str) or not origin.strip() or len(origin.strip()) > 255:
        raise ValueError("A valid starting location is required.")
    if not isinstance(destination, str) or not destination.strip() or len(destination.strip()) > 255:
        raise ValueError("A valid destination is required.")
    if available_seats not in (1, 2, 3, 4, 5) or isinstance(available_seats, bool):
        raise ValueError("Available seats must be between 1 and 5.")
    if max_detour_minutes not in (5, 10, 15, 20, 30) or isinstance(max_detour_minutes, bool):
        raise ValueError("Invalid maximum detour time.")
    if vehicle_id is not None:
        _validate_vehicle_id(vehicle_id)
    try:
        estimated_total_cost = Decimal(str(estimated_total_cost)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Estimated journey cost must be a valid amount.")
    if not estimated_total_cost.is_finite() or estimated_total_cost <= 0:
        raise ValueError("Estimated journey cost must be greater than zero.")
    if not isinstance(currency, str) or len(currency.strip()) != 3 or not currency.strip().isalpha() or not currency.strip().isascii():
        raise ValueError("Currency must be a three-letter code.")

    coordinates = _validate_coordinates({
        "origin_latitude": (origin_latitude, -90, 90),
        "origin_longitude": (origin_longitude, -180, 180),
        "destination_latitude": (destination_latitude, -90, 90),
        "destination_longitude": (destination_longitude, -180, 180),
    })
    accessibility_capabilities = normalise_accessibility_options(accessibility_capabilities)

    query = """
        UPDATE ride_offers
        SET vehicle_id = %s,
            origin_address = %s,
            origin_latitude = %s,
            origin_longitude = %s,
            destination_address = %s,
            destination_latitude = %s,
            destination_longitude = %s,
            travel_date = %s,
            departure_time = %s,
            available_seats = %s,
            max_detour_minutes = %s,
            estimated_total_cost = %s,
            currency = %s,
            women_only = %s,
            accessibility_supported = %s,
            accessibility_capabilities = %s
        WHERE id = %s
          AND driver_id = %s
          AND status = 'open'
          AND NOT EXISTS (
              SELECT 1 FROM ride_bookings AS b
              WHERE b.ride_offer_id = ride_offers.id
                AND b.status IN ('pending', 'confirmed', 'in_progress', 'completed')
          )
    """
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            if vehicle_id is not None:
                vehicle = _get_active_driver_vehicle(cursor, vehicle_id, driver_id)
                if available_seats > vehicle["passenger_capacity"]:
                    raise ValueError(
                        "Available seats cannot exceed the selected vehicle's passenger capacity."
                    )
            cursor.execute(query, (
                vehicle_id,
                origin.strip(), coordinates["origin_latitude"], coordinates["origin_longitude"],
                destination.strip(), coordinates["destination_latitude"], coordinates["destination_longitude"],
                travel_date, departure_time, available_seats, max_detour_minutes,
                estimated_total_cost, currency.strip().upper(), int(bool(women_only)),
                int(bool(accessibility_supported or accessibility_capabilities)),
                json.dumps(accessibility_capabilities) if accessibility_capabilities else None,
                offer_id, driver_id,
            ))
            updated = cursor.rowcount == 1
            if not updated:
                # A valid no-op edit can report zero changed rows. Verify the
                # owner's offer remains open and has no active/completed booking.
                cursor.execute(
                    """
                    SELECT 1 FROM ride_offers AS o
                    WHERE o.id = %s AND o.driver_id = %s
                      AND o.status = 'open'
                      AND NOT EXISTS (
                          SELECT 1 FROM ride_bookings AS b
                          WHERE b.ride_offer_id = o.id
                            AND b.status IN ('pending', 'confirmed', 'in_progress', 'completed')
                      )
                    LIMIT 1
                    """,
                    (offer_id, driver_id),
                )
                updated = cursor.fetchone() is not None
        if updated:
            connection.commit()
        else:
            connection.rollback()
        return updated
    except Exception:
        connection.rollback()
        raise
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


def get_driver_ride_payments(driver_id):
    """Retrieve simulated passenger contributions for offers owned by a driver."""
    if (
        isinstance(driver_id, bool)
        or not isinstance(driver_id, int)
        or driver_id <= 0
    ):
        raise ValueError("A valid driver ID is required.")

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
            passenger.display_name AS passenger_name
        FROM ride_payments AS p
        INNER JOIN ride_offers AS o
            ON o.id = p.ride_offer_id
        INNER JOIN users AS passenger
            ON passenger.id = p.passenger_id
        WHERE p.driver_id = %s
          AND o.driver_id = %s
        ORDER BY p.created_at DESC, p.id DESC
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (driver_id, driver_id))
            return cursor.fetchall()

    finally:
        connection.close()


def get_driver_ride_cost_adjustments(driver_id):
    """Retrieve passenger adjustment contributions for a driver's offers."""
    if (
        isinstance(driver_id, bool)
        or not isinstance(driver_id, int)
        or driver_id <= 0
    ):
        raise ValueError("A valid driver ID is required.")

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
            o.origin_address,
            o.destination_address,
            o.travel_date,
            o.departure_time,
            passenger.display_name AS passenger_name
        FROM ride_cost_adjustment_passengers AS ap
        INNER JOIN ride_cost_adjustments AS a
            ON a.id = ap.adjustment_id
        INNER JOIN ride_offers AS o
            ON o.id = a.ride_offer_id
        INNER JOIN users AS passenger
            ON passenger.id = ap.passenger_id
        WHERE a.driver_id = %s
          AND o.driver_id = %s
        ORDER BY a.created_at DESC, ap.id DESC
    """

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(query, (driver_id, driver_id))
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
                    r.women_only,
                    r.accessibility_required,
                    r.accessibility_needs,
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
                    o.women_only,
                    o.accessibility_supported,
                    o.accessibility_capabilities,
                    o.vehicle_id,
                    v.make AS vehicle_make,
                    v.model AS vehicle_model,
                    v.model_year AS vehicle_model_year,
                    v.colour AS vehicle_colour,
                    v.passenger_capacity AS vehicle_passenger_capacity,
                    v.body_type AS vehicle_body_type,
                    v.luggage_capacity AS vehicle_luggage_capacity,
                    v.fuel_type AS vehicle_fuel_type,
                    v.pets_allowed AS vehicle_pets_allowed,
                    v.bike_rack_available AS vehicle_bike_rack_available,
                    v.accessibility_features AS vehicle_accessibility_features,

                    d.account_status AS driver_account_status,
                    d.verification_status AS driver_student_verification_status,
                    d.driver_verification_status AS driver_licence_verification_status

                FROM ride_offers o

                JOIN users d
                    ON d.id = o.driver_id
                LEFT JOIN vehicles v
                    ON v.id = o.vehicle_id
                    AND v.driver_id = o.driver_id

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

            cursor.execute(
                """
                SELECT id
                FROM ride_bookings
                WHERE ride_offer_id = %s
                  AND status IN ('in_progress', 'completed')
                LIMIT 1
                FOR UPDATE
                """,
                (ride_offer_id,),
            )
            if cursor.fetchone() is not None:
                raise ValueError(
                    "This journey has already started or finished and is no longer accepting bookings."
                )

            if bool(ride_request.get("women_only")) != bool(ride_offer.get("women_only")):
                raise ValueError("This ride does not meet the women-only preference.")

            requested_accessibility = decode_accessibility_options(
                ride_request.get("accessibility_needs")
            )
            declared_capabilities = decode_accessibility_options(
                ride_offer.get("accessibility_capabilities")
            )
            if requested_accessibility is None or declared_capabilities is None:
                raise ValueError("Accessibility details could not be verified. Please refresh the journey and try again.")
            if requested_accessibility:
                if not accessibility_requirements_supported(
                    requested_accessibility, declared_capabilities
                ):
                    raise ValueError(
                        "This driver offer does not declare every accessibility feature you selected. Contact the driver before booking another journey."
                    )
            elif ride_request.get("accessibility_required") and not ride_offer.get("accessibility_supported"):
                raise ValueError("This driver offer does not support the requested accessibility needs.")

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

            cursor.execute(
                """
                SELECT id
                FROM ride_bookings
                WHERE ride_offer_id = %s
                  AND status IN ('in_progress', 'completed')
                LIMIT 1
                FOR UPDATE
                """,
                (ride_offer_id,),
            )
            if cursor.fetchone() is not None:
                raise ValueError(
                    "This journey has already started or finished and cannot accept more bookings."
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
                    women_only,
                    accessibility_required,
                    accessibility_needs,
                    status
                FROM ride_requests
                WHERE id = %s
                  AND passenger_id = %s
                  AND status = 'open'
                LIMIT 1
                """,
                (ride_request_id, passenger_id),
            )

            ride_request = cursor.fetchone()
            if ride_request is not None:
                ride_request["accessibility_needs"] = decode_accessibility_options(
                    ride_request.get("accessibility_needs")
                )
            return ride_request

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
                    o.women_only,
                    o.accessibility_supported,
                    o.accessibility_capabilities,
                    o.vehicle_id,
                    v.make AS vehicle_make,
                    v.model AS vehicle_model,
                    v.model_year AS vehicle_model_year,
                    v.colour AS vehicle_colour,
                    v.registration_number AS vehicle_registration_number,
                    v.passenger_capacity AS vehicle_passenger_capacity,
                    v.body_type AS vehicle_body_type,
                    v.luggage_capacity AS vehicle_luggage_capacity,
                    v.fuel_type AS vehicle_fuel_type,
                    v.pets_allowed AS vehicle_pets_allowed,
                    v.bike_rack_available AS vehicle_bike_rack_available,
                    v.accessibility_features AS vehicle_accessibility_features,
                    CASE
                        WHEN dp.updated_at >= CURRENT_TIMESTAMP - INTERVAL 10 MINUTE
                        THEN COALESCE(dp.is_available, 0)
                        ELSE 0
                    END AS driver_is_available,
                    COALESCE(review_summary.average_rating, 0) AS driver_average_rating,
                    COALESCE(review_summary.review_count, 0) AS driver_review_count,
                    o.status,

                    u.display_name AS driver_name,
                    u.university AS driver_university

                FROM ride_offers o

                LEFT JOIN vehicles v
                    ON v.id = o.vehicle_id

                JOIN users u
                    ON u.id = o.driver_id

                LEFT JOIN driver_presence dp
                    ON dp.user_id = o.driver_id

                LEFT JOIN (
                    SELECT reviewee_user_id, AVG(rating) AS average_rating,
                           COUNT(*) AS review_count
                    FROM ride_reviews
                    GROUP BY reviewee_user_id
                ) review_summary ON review_summary.reviewee_user_id = o.driver_id

                WHERE o.travel_date = %s
                  AND o.driver_id <> %s
                  AND o.status = 'open'
                  AND o.available_seats > o.reserved_seats
                  AND u.account_status = 'active'
                  AND u.verification_status = 'demo_verified'
                  AND u.driver_verification_status = 'demo_verified'

                ORDER BY CASE
                             WHEN dp.updated_at >= CURRENT_TIMESTAMP - INTERVAL 10 MINUTE
                             THEN COALESCE(dp.is_available, 0)
                             ELSE 0
                         END DESC,
                         o.departure_time ASC, o.id ASC
                """,
                (travel_date, exclude_driver_id),
            )

            offers = cursor.fetchall()
            for item in offers:
                item["accessibility_capabilities"] = decode_accessibility_options(
                    item.get("accessibility_capabilities")
                )
                vehicle_features = item.get("vehicle_accessibility_features")
                if isinstance(vehicle_features, str):
                    try:
                        vehicle_features = json.loads(vehicle_features)
                    except (TypeError, ValueError):
                        vehicle_features = []
                item["vehicle_accessibility_features"] = vehicle_features or []
            return offers

    finally:
        connection.close()


# ==========================================================
# RIDE CANCELLATION AND AUDIT HISTORY
# ==========================================================

def _validate_cancellation_reason(reason):
    """Validate and normalise a cancellation reason."""
    if not isinstance(reason, str):
        raise ValueError("A cancellation reason is required.")

    reason = reason.strip()

    if not reason:
        raise ValueError("Please provide a cancellation reason.")

    if len(reason) > 500:
        raise ValueError("Cancellation reasons must be 500 characters or fewer.")

    return reason


def _insert_ride_cancellation_event(
    cursor,
    event_type,
    actor_user_id,
    actor_role,
    reason,
    booking_id=None,
    ride_request_id=None,
    ride_offer_id=None,
):
    """Insert one immutable cancellation audit event."""
    cursor.execute(
        """
        INSERT INTO ride_cancellation_events (
            event_type,
            booking_id,
            ride_request_id,
            ride_offer_id,
            actor_user_id,
            actor_role,
            reason
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            event_type,
            booking_id,
            ride_request_id,
            ride_offer_id,
            actor_user_id,
            actor_role,
            reason,
        ),
    )


def _release_confirmed_booking_seats(
    cursor,
    ride_offer_id,
    passenger_count,
):
    """Release seats held by one confirmed booking."""
    cursor.execute(
        """
        UPDATE ride_offers
        SET reserved_seats = reserved_seats - %s
        WHERE id = %s
          AND status = 'open'
          AND reserved_seats >= %s
        """,
        (
            passenger_count,
            ride_offer_id,
            passenger_count,
        ),
    )

    if cursor.rowcount != 1:
        raise ValueError(
            "The reserved seat count could not be safely updated. "
            "Please refresh and try again."
        )


def cancel_ride_booking(booking_id, passenger_id, reason):
    """
    Allow a passenger to cancel their own pending or confirmed booking.

    Pending bookings release no seats.
    Confirmed bookings release their reserved seats.
    The passenger's request is reopened for matching.
    """

    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(passenger_id, "passenger ID")
    reason = _validate_cancellation_reason(reason)

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:

            # Read immutable relationship IDs.
            cursor.execute(
                """
                SELECT ride_request_id, ride_offer_id
                FROM ride_bookings
                WHERE id = %s
                LIMIT 1
                """,
                (booking_id,),
            )

            reference = cursor.fetchone()

            if reference is None:
                raise ValueError("Booking not found.")

            request_id = reference["ride_request_id"]
            offer_id = reference["ride_offer_id"]

            # Lock order: request -> offer -> booking.
            cursor.execute(
                """
                SELECT id, passenger_id, status
                FROM ride_requests
                WHERE id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (request_id,),
            )

            ride_request = cursor.fetchone()

            if ride_request is None:
                raise ValueError("Ride request not found.")

            if ride_request["passenger_id"] != passenger_id:
                raise ValueError(
                    "You are not authorised to cancel this booking."
                )

            cursor.execute(
                """
                SELECT id, status, driver_id
                FROM ride_offers
                WHERE id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (offer_id,),
            )

            offer = cursor.fetchone()

            if offer is None:
                raise ValueError("Driver ride offer not found.")

            if offer["status"] != "open":
                raise ValueError(
                    "This ride offer is no longer active."
                )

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

            if booking["status"] not in ("pending", "confirmed"):
                raise ValueError(
                    "This booking can no longer be cancelled."
                )

            expected_request_status = (
                "booking_pending"
                if booking["status"] == "pending"
                else "booked"
            )

            if ride_request["status"] != expected_request_status:
                raise ValueError(
                    "The ride request and booking statuses are inconsistent."
                )

            if booking["status"] == "confirmed":
                _release_confirmed_booking_seats(
                    cursor,
                    offer_id,
                    int(booking["passenger_count"]),
                )

            cursor.execute(
                """
                UPDATE ride_bookings
                SET
                    status = 'cancelled',
                    responded_at = CURRENT_TIMESTAMP
                WHERE id = %s
                  AND status = %s
                """,
                (booking_id, booking["status"]),
            )

            if cursor.rowcount != 1:
                raise ValueError("Unable to cancel this booking.")

            cursor.execute(
                """
                UPDATE ride_requests
                SET status = 'open'
                WHERE id = %s
                  AND status = %s
                """,
                (request_id, expected_request_status),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    "Unable to reopen your ride request."
                )

            _insert_ride_cancellation_event(
                cursor=cursor,
                event_type="passenger_cancelled_booking",
                booking_id=booking_id,
                ride_request_id=request_id,
                ride_offer_id=offer_id,
                actor_user_id=passenger_id,
                actor_role="passenger",
                reason=reason,
            )
            # The offer row is already locked and includes driver_id.
            # Reuse it instead of issuing a second, redundant SELECT.
            cursor.execute(
                """INSERT INTO user_notifications
                   (user_id, booking_id, notification_type, title, message)
                   VALUES (%s, %s, 'booking_cancelled', 'Booking cancelled',
                           'A passenger cancelled their booking on your ride.')""",
                (offer["driver_id"], booking_id),
            )

        connection.commit()

        return {
            "booking_id": booking_id,
            "ride_request_id": request_id,
            "ride_offer_id": offer_id,
            "booking_status": "cancelled",
            "request_status": "open",
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def cancel_ride_request(request_id, passenger_id, reason):
    """
    Withdraw a passenger's ride request.

    Any pending or confirmed booking is cancelled first.
    Confirmed seats are released.
    Financial history is never deleted or modified.
    """

    _validate_booking_id(request_id, "ride request ID")
    _validate_booking_id(passenger_id, "passenger ID")
    reason = _validate_cancellation_reason(reason)

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:

            cursor.execute(
                """
                SELECT id, passenger_id, status
                FROM ride_requests
                WHERE id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (request_id,),
            )

            ride_request = cursor.fetchone()

            if ride_request is None:
                raise ValueError("Ride request not found.")

            if ride_request["passenger_id"] != passenger_id:
                raise ValueError(
                    "You are not authorised to cancel this ride request."
                )

            request_status = ride_request["status"]

            if request_status not in (
                "open",
                "booking_pending",
                "booked",
            ):
                raise ValueError(
                    "This ride request can no longer be cancelled."
                )

            # The request row is locked, so booking operations using
            # the normal transaction flow cannot change this request.
            cursor.execute(
                """
                SELECT
                    id,
                    ride_offer_id,
                    passenger_count,
                    status
                FROM ride_bookings
                WHERE ride_request_id = %s
                  AND status IN ('pending', 'confirmed')
                ORDER BY id ASC
                LIMIT 2
                """,
                (request_id,),
            )

            active_bookings = cursor.fetchall()

            if len(active_bookings) > 1:
                raise ValueError(
                    "Multiple active bookings were found. "
                    "Please contact SmartRide support."
                )

            booking_id = None
            offer_id = None

            if active_bookings:
                reference = active_bookings[0]

                booking_id = reference["id"]
                offer_id = reference["ride_offer_id"]

                expected_request_status = (
                    "booking_pending"
                    if reference["status"] == "pending"
                    else "booked"
                )

                if request_status != expected_request_status:
                    raise ValueError(
                        "The ride request and booking statuses are inconsistent."
                    )

                # Continue in the same lock order: request -> offer -> booking.
                cursor.execute(
                    """
                    SELECT id, status
                    FROM ride_offers
                    WHERE id = %s
                    LIMIT 1
                    FOR UPDATE
                    """,
                    (offer_id,),
                )

                offer = cursor.fetchone()

                if offer is None or offer["status"] != "open":
                    raise ValueError(
                        "The associated driver offer is no longer active."
                    )

                cursor.execute(
                    """
                    SELECT id, passenger_count, status
                    FROM ride_bookings
                    WHERE id = %s
                    LIMIT 1
                    FOR UPDATE
                    """,
                    (booking_id,),
                )

                booking = cursor.fetchone()

                if booking is None or booking["status"] not in (
                    "pending",
                    "confirmed",
                ):
                    raise ValueError(
                        "The active booking could not be retrieved."
                    )

                if booking["status"] != reference["status"]:
                    raise ValueError(
                        "The booking changed while cancellation was being processed."
                    )

                if booking["status"] == "confirmed":
                    _release_confirmed_booking_seats(
                        cursor,
                        offer_id,
                        int(booking["passenger_count"]),
                    )

                cursor.execute(
                    """
                    UPDATE ride_bookings
                    SET
                        status = 'cancelled',
                        responded_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                      AND status = %s
                    """,
                    (booking_id, booking["status"]),
                )

                if cursor.rowcount != 1:
                    raise ValueError("Unable to cancel the active booking.")

            elif request_status != "open":
                raise ValueError(
                    "The request has an inconsistent booking status."
                )

            cursor.execute(
                """
                UPDATE ride_requests
                SET status = 'cancelled'
                WHERE id = %s
                  AND status = %s
                """,
                (request_id, request_status),
            )

            if cursor.rowcount != 1:
                raise ValueError("Unable to cancel this ride request.")

            _insert_ride_cancellation_event(
                cursor=cursor,
                event_type="passenger_cancelled_request",
                booking_id=booking_id,
                ride_request_id=request_id,
                ride_offer_id=offer_id,
                actor_user_id=passenger_id,
                actor_role="passenger",
                reason=reason,
            )

        connection.commit()

        return {
            "ride_request_id": request_id,
            "ride_offer_id": offer_id,
            "booking_id": booking_id,
            "request_status": "cancelled",
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def cancel_ride_offer(offer_id, driver_id, reason):
    """
    Cancel a driver's offer and all pending or confirmed bookings.

    All affected passenger requests are reopened.
    All reservations are released.
    The offer and financial history remain in the database.
    """

    _validate_booking_id(offer_id, "ride offer ID")
    _validate_booking_id(driver_id, "driver ID")
    reason = _validate_cancellation_reason(reason)

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:

            # Preliminary lookup. The IDs are rechecked after locks
            # have been acquired to guard against concurrent bookings.
            cursor.execute(
                """
                SELECT id, ride_request_id, status
                FROM ride_bookings
                WHERE ride_offer_id = %s
                  AND status IN ('pending', 'confirmed', 'in_progress')
                ORDER BY id ASC
                """,
                (offer_id,),
            )

            initial_bookings = cursor.fetchall()

            initial_booking_ids = {
                int(item["id"]) for item in initial_bookings
            }

            request_ids = sorted({
                int(item["ride_request_id"])
                for item in initial_bookings
            })

            # Lock affected requests in a consistent order first.
            locked_requests = {}

            if request_ids:
                placeholders = ", ".join(
                    ["%s"] * len(request_ids)
                )

                cursor.execute(
                    f"""
                    SELECT id, status
                    FROM ride_requests
                    WHERE id IN ({placeholders})
                    ORDER BY id ASC
                    FOR UPDATE
                    """,
                    tuple(request_ids),
                )

                locked_requests = {
                    int(item["id"]): item
                    for item in cursor.fetchall()
                }

                if set(locked_requests) != set(request_ids):
                    raise ValueError(
                        "An affected passenger request could not be locked."
                    )

            # Lock the offer after its affected requests.
            cursor.execute(
                """
                SELECT id, driver_id, status
                FROM ride_offers
                WHERE id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (offer_id,),
            )

            offer = cursor.fetchone()

            if offer is None:
                raise ValueError("Ride offer not found.")

            if offer["driver_id"] != driver_id:
                raise ValueError(
                    "You are not authorised to cancel this ride offer."
                )

            if offer["status"] != "open":
                raise ValueError(
                    "This ride offer is no longer active."
                )

            # Lock the active bookings after the offer.
            cursor.execute(
                """
                SELECT
                    id,
                    ride_request_id,
                    passenger_count,
                    status
                FROM ride_bookings
                WHERE ride_offer_id = %s
                  AND status IN ('pending', 'confirmed', 'in_progress')
                ORDER BY id ASC
                FOR UPDATE
                """,
                (offer_id,),
            )

            active_bookings = cursor.fetchall()

            current_booking_ids = {
                int(item["id"]) for item in active_bookings
            }

            # A booking may have been created while the preliminary
            # lookup was running. Abort safely and let the user retry.
            if current_booking_ids != initial_booking_ids:
                raise ValueError(
                    "A booking changed while this offer was being cancelled. "
                    "Please refresh and try again."
                )

            # A trip that has already started cannot be cancelled by
            # withdrawing its original ride offer.
            if any(item["status"] == "in_progress" for item in active_bookings):
                raise ValueError(
                    "This offer has a trip in progress. Complete the trip before closing the offer."
                )

            # Check every linked request before changing anything.
            for booking in active_bookings:
                request_id = int(booking["ride_request_id"])
                linked_request = locked_requests.get(request_id)

                if linked_request is None:
                    raise ValueError(
                        "An affected passenger request was not locked."
                    )

                expected_status = (
                    "booking_pending"
                    if booking["status"] == "pending"
                    else "booked"
                )

                if linked_request["status"] != expected_status:
                    raise ValueError(
                        "A passenger request has an inconsistent booking status."
                    )

            # Cancel each pending or confirmed booking.
            for booking in active_bookings:
                cursor.execute(
                    """
                    UPDATE ride_bookings
                    SET
                        status = 'cancelled',
                        responded_at = CURRENT_TIMESTAMP
                    WHERE id = %s
                      AND status = %s
                    """,
                    (booking["id"], booking["status"]),
                )

                if cursor.rowcount != 1:
                    raise ValueError(
                        "Unable to cancel one of the affected bookings."
                    )

                cursor.execute(
                    """
                    UPDATE ride_requests
                    SET status = 'open'
                    WHERE id = %s
                      AND status = %s
                    """,
                    (
                        booking["ride_request_id"],
                        locked_requests[
                            int(booking["ride_request_id"])
                        ]["status"],
                    ),
                )

                if cursor.rowcount != 1:
                    raise ValueError(
                        "Unable to reopen an affected passenger request."
                    )

                _insert_ride_cancellation_event(
                    cursor=cursor,
                    event_type="driver_cancelled_booking",
                    booking_id=booking["id"],
                    ride_request_id=booking["ride_request_id"],
                    ride_offer_id=offer_id,
                    actor_user_id=driver_id,
                    actor_role="driver",
                    reason=reason,
                )

                cursor.execute(
                    """
                    INSERT INTO user_notifications
                        (user_id, booking_id, notification_type, title, message)
                    SELECT passenger_id, %s, 'booking_cancelled',
                           'Driver cancelled the ride',
                           'The driver has cancelled this ride offer. Your request is available again.'
                    FROM ride_requests
                    WHERE id = %s
                    """,
                    (booking["id"], booking["ride_request_id"]),
                )

            # Close the offer and release all its reserved seats.
            cursor.execute(
                """
                UPDATE ride_offers
                SET
                    status = 'cancelled',
                    reserved_seats = 0
                WHERE id = %s
                  AND driver_id = %s
                  AND status = 'open'
                """,
                (offer_id, driver_id),
            )

            if cursor.rowcount != 1:
                raise ValueError("Unable to cancel this ride offer.")

            _insert_ride_cancellation_event(
                cursor=cursor,
                event_type="driver_cancelled_offer",
                ride_offer_id=offer_id,
                actor_user_id=driver_id,
                actor_role="driver",
                reason=reason,
            )

        connection.commit()

        return {
            "ride_offer_id": offer_id,
            "offer_status": "cancelled",
            "cancelled_booking_count": len(active_bookings),
            "reopened_request_count": len(active_bookings),
            "reserved_seats": 0,
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


# Student trip engagement, safety and live location features

def set_driver_availability(driver_id, is_available):
    _validate_booking_id(driver_id, "driver ID")
    if not isinstance(is_available, bool):
        raise ValueError("Availability must be true or false.")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO driver_presence (user_id, is_available)
                   VALUES (%s, %s)
                   ON DUPLICATE KEY UPDATE
                       is_available = VALUES(is_available),
                       updated_at = CURRENT_TIMESTAMP""",
                (driver_id, int(is_available)),
            )
            cursor.execute(
                "SELECT is_available, updated_at FROM driver_presence WHERE user_id = %s",
                (driver_id,),
            )
            result = cursor.fetchone()
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_driver_availability(driver_id):
    """Return online status only while the driver's heartbeat is recent."""
    _validate_booking_id(driver_id, "driver ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT
                       CASE
                           WHEN is_available = 1
                            AND updated_at >= CURRENT_TIMESTAMP - INTERVAL 10 MINUTE
                           THEN 1
                           ELSE 0
                       END AS is_available,
                       updated_at
                   FROM driver_presence
                   WHERE user_id = %s""",
                (driver_id,),
            )
            result = cursor.fetchone()
        return result or {"is_available": 0, "updated_at": None}
    finally:
        connection.close()


def get_driver_confirmed_bookings(driver_id):
    _validate_booking_id(driver_id, "driver ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT b.id, b.ride_request_id, b.ride_offer_id,
                          b.passenger_count, b.status, b.started_at, b.completed_at,
                          r.passenger_id, r.origin_address AS passenger_origin_address,
                          r.destination_address AS passenger_destination_address,
                          r.travel_date, r.departure_time,
                          o.origin_address AS driver_origin_address,
                          o.destination_address AS driver_destination_address,
                          o.available_seats, o.reserved_seats,
                          p.display_name AS passenger_name,
                          p.university AS passenger_university
                   FROM ride_bookings b
                   JOIN ride_requests r ON r.id = b.ride_request_id
                   JOIN ride_offers o ON o.id = b.ride_offer_id
                   JOIN users p ON p.id = r.passenger_id
                   WHERE o.driver_id = %s
                     AND b.status IN ('confirmed', 'in_progress', 'completed')
                   ORDER BY b.created_at DESC, b.id DESC""",
                (driver_id,),
            )
            return cursor.fetchall()
    finally:
        connection.close()


def start_ride_booking(booking_id, driver_id):
    """Start one confirmed booking after all pending requests are resolved."""
    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(driver_id, "driver ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT ride_request_id, ride_offer_id FROM ride_bookings WHERE id = %s LIMIT 1",
                (booking_id,),
            )
            reference = cursor.fetchone()
            if reference is None:
                raise ValueError("Booking not found.")

            request_id = reference["ride_request_id"]
            offer_id = reference["ride_offer_id"]

            cursor.execute(
                "SELECT id, passenger_id, status FROM ride_requests WHERE id = %s LIMIT 1 FOR UPDATE",
                (request_id,),
            )
            ride_request = cursor.fetchone()
            if ride_request is None:
                raise ValueError("Passenger request not found.")

            cursor.execute(
                "SELECT id, driver_id, status FROM ride_offers WHERE id = %s LIMIT 1 FOR UPDATE",
                (offer_id,),
            )
            offer = cursor.fetchone()
            if offer is None or offer["driver_id"] != driver_id:
                raise ValueError("Booking not found for this driver.")
            if offer["status"] != "open":
                raise ValueError("This ride offer is no longer active.")

            cursor.execute(
                """SELECT id FROM ride_bookings
                   WHERE ride_offer_id = %s AND status = 'pending'
                   LIMIT 1 FOR UPDATE""",
                (offer_id,),
            )
            if cursor.fetchone() is not None:
                raise ValueError(
                    "Please accept or reject all pending requests before starting this journey."
                )

            cursor.execute(
                "SELECT id, status FROM ride_bookings WHERE id = %s LIMIT 1 FOR UPDATE",
                (booking_id,),
            )
            booking = cursor.fetchone()
            if booking is None or booking["status"] != "confirmed":
                raise ValueError("Only a confirmed booking can be started.")
            if ride_request["status"] != "booked":
                raise ValueError("The passenger request is not in a confirmed state.")

            cursor.execute(
                """UPDATE ride_bookings
                   SET status = 'in_progress', started_at = CURRENT_TIMESTAMP
                   WHERE id = %s AND status = 'confirmed'""",
                (booking_id,),
            )
            if cursor.rowcount != 1:
                raise ValueError("The trip could not be started.")

            cursor.execute(
                "UPDATE ride_requests SET status = 'in_progress' WHERE id = %s AND status = 'booked'",
                (request_id,),
            )
            if cursor.rowcount != 1:
                raise ValueError("The passenger request could not be updated.")

            cursor.execute(
                """INSERT INTO user_notifications
                   (user_id, booking_id, notification_type, title, message)
                   VALUES (%s, %s, 'trip_started', 'Your journey has started',
                           'Your driver has started the journey. Live location is available if they choose to share it.')""",
                (ride_request["passenger_id"], booking_id),
            )
            cursor.execute("SELECT * FROM ride_bookings WHERE id = %s", (booking_id,))
            result = cursor.fetchone()
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def complete_ride_booking(booking_id, driver_id, points_per_user=10):
    """Complete a live booking and award idempotent demo SmartPoints."""
    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(driver_id, "driver ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT ride_request_id, ride_offer_id FROM ride_bookings WHERE id = %s LIMIT 1",
                (booking_id,),
            )
            reference = cursor.fetchone()
            if reference is None:
                raise ValueError("Booking not found.")

            request_id = reference["ride_request_id"]
            offer_id = reference["ride_offer_id"]

            cursor.execute(
                "SELECT id, passenger_id, status FROM ride_requests WHERE id = %s LIMIT 1 FOR UPDATE",
                (request_id,),
            )
            ride_request = cursor.fetchone()
            if ride_request is None:
                raise ValueError("Passenger request not found.")

            cursor.execute(
                "SELECT id, driver_id, status FROM ride_offers WHERE id = %s LIMIT 1 FOR UPDATE",
                (offer_id,),
            )
            offer = cursor.fetchone()
            if offer is None or offer["driver_id"] != driver_id:
                raise ValueError("Booking not found for this driver.")

            cursor.execute(
                "SELECT id, status FROM ride_bookings WHERE id = %s LIMIT 1 FOR UPDATE",
                (booking_id,),
            )
            booking = cursor.fetchone()
            if booking is None or booking["status"] != "in_progress":
                raise ValueError("Only an active trip can be completed.")
            if ride_request["status"] != "in_progress":
                raise ValueError("The passenger request is not marked as in progress.")

            cursor.execute(
                """UPDATE ride_bookings SET status = 'completed', completed_at = CURRENT_TIMESTAMP
                   WHERE id = %s AND status = 'in_progress'""",
                (booking_id,),
            )
            if cursor.rowcount != 1:
                raise ValueError("The trip could not be marked complete.")

            cursor.execute(
                "UPDATE ride_requests SET status = 'completed' WHERE id = %s AND status = 'in_progress'",
                (request_id,),
            )
            if cursor.rowcount != 1:
                raise ValueError("The passenger request could not be marked complete.")

            for user_id in (ride_request["passenger_id"], driver_id):
                cursor.execute(
                    """INSERT INTO smartpoints_transactions
                       (user_id, ride_booking_id, points_change,
                        transaction_type, description)
                       VALUES (%s, %s, %s, 'trip_completed',
                               'SmartPoints awarded for completing a SmartRide trip')
                       ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id)""",
                    (user_id, booking_id, points_per_user),
                )
                cursor.execute(
                    """INSERT INTO user_notifications
                       (user_id, booking_id, notification_type, title, message)
                       VALUES (%s, %s, 'trip_completed', 'Trip completed',
                               'Your SmartRide trip is complete. 10 SmartPoints have been added.')""",
                    (user_id, booking_id),
                )

            cursor.execute("DELETE FROM driver_live_locations WHERE booking_id = %s", (booking_id,))

            cursor.execute(
                """SELECT COUNT(*) AS active_count FROM ride_bookings
                   WHERE ride_offer_id = %s
                     AND status IN ('pending', 'confirmed', 'in_progress')""",
                (offer_id,),
            )
            active = cursor.fetchone()
            if active and int(active["active_count"]) == 0:
                cursor.execute(
                    "UPDATE ride_offers SET status = 'completed' WHERE id = %s AND driver_id = %s AND status = 'open'",
                    (offer_id, driver_id),
                )

            cursor.execute("SELECT * FROM ride_bookings WHERE id = %s", (booking_id,))
            result = cursor.fetchone()
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def save_driver_live_location(booking_id, driver_id, latitude, longitude, accuracy_metres=None):
    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(driver_id, "driver ID")

    coords = _validate_coordinates({
        "latitude": (latitude, -90, 90),
        "longitude": (longitude, -180, 180),
    })

    if accuracy_metres is not None:
        try:
            accuracy_metres = float(accuracy_metres)
        except (TypeError, ValueError):
            raise ValueError("Location accuracy is invalid.")

        if not math.isfinite(accuracy_metres) or accuracy_metres < 0:
            raise ValueError("Location accuracy is invalid.")

        if accuracy_metres > 1000:
            raise ValueError(
                "Location accuracy is too low. Wait for a more accurate GPS reading."
            )

    connection = get_db_connection()

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT b.status, o.driver_id, o.id AS ride_offer_id
                   FROM ride_bookings b
                   JOIN ride_offers o ON o.id = b.ride_offer_id
                   WHERE b.id = %s AND o.driver_id = %s
                   LIMIT 1""",
                (booking_id, driver_id),
            )

            booking = cursor.fetchone()

            if booking is None or booking["status"] != "in_progress":
                raise ValueError(
                    "Live location is available only for your active trip."
                )

            cursor.execute(
                """INSERT INTO driver_live_locations
                   (
                       booking_id,
                       ride_offer_id,
                       driver_id,
                       latitude,
                       longitude,
                       accuracy_metres,
                       sharing_enabled
                   )
                   VALUES (%s, %s, %s, %s, %s, %s, 1)
                   ON DUPLICATE KEY UPDATE
                       latitude = VALUES(latitude),
                       longitude = VALUES(longitude),
                       accuracy_metres = VALUES(accuracy_metres),
                       sharing_enabled = 1,
                       updated_at = CURRENT_TIMESTAMP""",
                (
                    booking_id,
                    booking["ride_offer_id"],
                    driver_id,
                    coords["latitude"],
                    coords["longitude"],
                    accuracy_metres,
                ),
            )

        connection.commit()

        return {
            "booking_id": booking_id,
            "latitude": coords["latitude"],
            "longitude": coords["longitude"],
            "accuracy_metres": accuracy_metres,
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def get_booking_live_location(booking_id, passenger_id):
    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(passenger_id, "passenger ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT l.booking_id, l.latitude, l.longitude, l.accuracy_metres,
                          l.updated_at, l.sharing_enabled
                   FROM driver_live_locations l
                   JOIN ride_bookings b ON b.id = l.booking_id
                   JOIN ride_requests r ON r.id = b.ride_request_id
                   WHERE b.id = %s AND r.passenger_id = %s
                     AND b.status = 'in_progress' AND l.sharing_enabled = 1
                     AND l.updated_at >= CURRENT_TIMESTAMP - INTERVAL 60 SECOND
                   LIMIT 1""",
                (booking_id, passenger_id),
            )
            return cursor.fetchone()
    finally:
        connection.close()


def stop_driver_live_location(booking_id, driver_id):
    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(driver_id, "driver ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE driver_live_locations SET sharing_enabled = 0
                   WHERE booking_id = %s AND driver_id = %s""",
                (booking_id, driver_id),
            )
            changed = cursor.rowcount
        connection.commit()
        return changed
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def create_ride_review(booking_id, reviewer_id, rating, comment=""):
    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(reviewer_id, "reviewer ID")
    if isinstance(rating, bool) or not isinstance(rating, int) or rating < 1 or rating > 5:
        raise ValueError("Choose a rating from 1 to 5 stars.")
    if not isinstance(comment, str) or len(comment.strip()) > 1000:
        raise ValueError("Review comments must be 1,000 characters or fewer.")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT b.status, r.passenger_id, o.driver_id
                   FROM ride_bookings b
                   JOIN ride_requests r ON r.id = b.ride_request_id
                   JOIN ride_offers o ON o.id = b.ride_offer_id
                   WHERE b.id = %s LIMIT 1 FOR UPDATE""",
                (booking_id,),
            )
            booking = cursor.fetchone()
            if booking is None or booking["status"] != "completed":
                raise ValueError("Reviews are available after a trip is completed.")
            if reviewer_id == booking["passenger_id"]:
                reviewee_id = booking["driver_id"]
            elif reviewer_id == booking["driver_id"]:
                reviewee_id = booking["passenger_id"]
            else:
                raise ValueError("You were not part of this booking.")
            cursor.execute(
                "SELECT id FROM ride_reviews WHERE booking_id = %s AND reviewer_user_id = %s LIMIT 1",
                (booking_id, reviewer_id),
            )
            if cursor.fetchone() is not None:
                raise ValueError("You have already reviewed this trip.")
            cursor.execute(
                """INSERT INTO ride_reviews
                   (booking_id, reviewer_user_id, reviewee_user_id, rating, comment)
                   VALUES (%s, %s, %s, %s, %s)""",
                (booking_id, reviewer_id, reviewee_id, rating, comment.strip() or None),
            )
            review_id = cursor.lastrowid
        connection.commit()
        return {"id": review_id, "booking_id": booking_id, "reviewee_id": reviewee_id, "rating": rating}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_user_review_summary(user_id):
    """Return an accurate lifetime review count and average rating."""
    _validate_booking_id(user_id, "user ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT COUNT(*) AS review_count, ROUND(AVG(rating), 1) AS average_rating
                   FROM ride_reviews WHERE reviewee_user_id = %s""",
                (user_id,),
            )
            return cursor.fetchone() or {"review_count": 0, "average_rating": None}
    finally:
        connection.close()


def get_user_received_reviews(user_id):
    _validate_booking_id(user_id, "user ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT rr.id, rr.booking_id, rr.rating, rr.comment, rr.created_at,
                          u.display_name AS reviewer_name
                   FROM ride_reviews rr JOIN users u ON u.id = rr.reviewer_user_id
                   WHERE rr.reviewee_user_id = %s ORDER BY rr.created_at DESC LIMIT 20""",
                (user_id,),
            )
            return cursor.fetchall()
    finally:
        connection.close()


def create_safety_report(booking_id, reporter_id, category, description):
    _validate_booking_id(booking_id, "booking ID")
    _validate_booking_id(reporter_id, "reporter ID")
    allowed = {"unsafe_driving", "harassment", "route_issue", "conduct", "other"}
    if not isinstance(category, str) or category not in allowed:
        raise ValueError("Choose a valid safety report category.")
    if not isinstance(description, str) or not description.strip() or len(description.strip()) > 1000:
        raise ValueError("Please provide a description of up to 1,000 characters.")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT r.passenger_id, o.driver_id
                   FROM ride_bookings b JOIN ride_requests r ON r.id = b.ride_request_id
                   JOIN ride_offers o ON o.id = b.ride_offer_id WHERE b.id = %s""",
                (booking_id,),
            )
            booking = cursor.fetchone()
            if booking is None or reporter_id not in (booking["passenger_id"], booking["driver_id"]):
                raise ValueError("You can only report a trip you were part of.")
            reported_id = booking["driver_id"] if reporter_id == booking["passenger_id"] else booking["passenger_id"]
            cursor.execute(
                """INSERT INTO safety_reports
                   (booking_id, reporter_user_id, reported_user_id, category, description)
                   VALUES (%s, %s, %s, %s, %s)""",
                (booking_id, reporter_id, reported_id, category, description.strip()),
            )
            report_id = cursor.lastrowid
            cursor.execute(
                """INSERT INTO user_notifications
                   (user_id, booking_id, notification_type, title, message)
                   VALUES (%s, %s, 'safety_report', 'Safety report received',
                           'Your report has been recorded for review by the SmartRide project team.')""",
                (reporter_id, booking_id),
            )
        connection.commit()
        return {"id": report_id, "status": "received"}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_user_smartpoints(user_id):
    _validate_booking_id(user_id, "user ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT COALESCE(SUM(points_change), 0) AS balance
                   FROM smartpoints_transactions WHERE user_id = %s""",
                (user_id,),
            )
            balance = cursor.fetchone()
            cursor.execute(
                """SELECT
                       points_change AS points,
                       transaction_type AS reason,
                       description,
                       COALESCE(ride_booking_id, booking_id) AS booking_id,
                       created_at
                   FROM smartpoints_transactions
                   WHERE user_id = %s
                   ORDER BY created_at DESC LIMIT 20""",
                (user_id,),
            )
            transactions = cursor.fetchall()
        return {"balance": int(balance["balance"] or 0), "transactions": transactions}
    finally:
        connection.close()


def create_user_notification(user_id, notification_type, title, message, booking_id=None):
    _validate_booking_id(user_id, "user ID")
    if not title or len(title) > 140 or not message or len(message) > 500:
        raise ValueError("Notification text is invalid.")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO user_notifications
                   (user_id, booking_id, notification_type, title, message)
                   VALUES (%s, %s, %s, %s, %s)""",
                (user_id, booking_id, notification_type, title, message),
            )
            result = cursor.lastrowid
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_user_notifications(user_id):
    _validate_booking_id(user_id, "user ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT id, notification_type, title, message, booking_id,
                          read_at, created_at FROM user_notifications
                   WHERE user_id = %s ORDER BY created_at DESC LIMIT 30""",
                (user_id,),
            )
            return cursor.fetchall()
    finally:
        connection.close()


def mark_user_notification_read(notification_id, user_id):
    _validate_booking_id(notification_id, "notification ID")
    _validate_booking_id(user_id, "user ID")
    connection = get_db_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE user_notifications SET read_at = CURRENT_TIMESTAMP
                   WHERE id = %s AND user_id = %s AND read_at IS NULL""",
                (notification_id, user_id),
            )
            changed = cursor.rowcount
        connection.commit()
        return changed
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
