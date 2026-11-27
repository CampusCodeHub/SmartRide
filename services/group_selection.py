
from itertools import combinations
from typing import Any, Callable

from services.group_optimisation import MAX_GROUP_REQUESTS
from services.group_route_optimiser import optimise_group_route
from services.route_verification import get_driving_duration_matrix


MAX_CANDIDATES = 10


def _get_remaining_seat_capacity(offer: dict[str, Any]) -> int:
    """
    Determine the actual number of seats available for new passengers.

    Prefer remaining_seats when supplied by the database.
    Otherwise calculate it from available_seats and reserved_seats.
    Older callers without reservation information remain supported.
    """

    if not isinstance(offer, dict):
        raise ValueError("Invalid driver ride offer.")

    try:
        original_seats = int(offer["available_seats"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("Invalid driver seat capacity.") from None

    if isinstance(offer.get("available_seats"), bool):
        raise ValueError("Invalid driver seat capacity.")

    if original_seats < 1:
        raise ValueError("Invalid driver seat capacity.")

    supplied_remaining = offer.get("remaining_seats")

    if supplied_remaining is not None:

        if isinstance(supplied_remaining, bool):
            raise ValueError("Invalid remaining seat capacity.")

        try:
            remaining_seats = int(supplied_remaining)
        except (TypeError, ValueError):
            raise ValueError("Invalid remaining seat capacity.") from None

        if not 0 <= remaining_seats <= original_seats:
            raise ValueError("Invalid remaining seat capacity.")

        return remaining_seats

    reserved_seats = offer.get("reserved_seats")

    if reserved_seats is None:
        return original_seats

    if isinstance(reserved_seats, bool):
        raise ValueError("Invalid reserved seat count.")

    try:
        reserved_seats = int(reserved_seats)
    except (TypeError, ValueError):
        raise ValueError("Invalid reserved seat count.") from None

    if not 0 <= reserved_seats <= original_seats:
        raise ValueError("Invalid reserved seat count.")

    return original_seats - reserved_seats


def select_best_passenger_group(
    offer: dict[str, Any],
    requests: list[dict[str, Any]],
    *,
    route_duration_fn: Callable | None = None,
    duration_matrix_fn: Callable | None = None,
) -> dict[str, Any] | None:
    """
    Find the best feasible passenger group for a driver.

    Priorities:
    1. Maximise the number of passengers transported.
    2. Minimise additional driving time.
    3. Minimise total shared journey duration.

    A single driving duration matrix is reused across all candidate
    combinations to avoid repeated OSRM Table API requests.

    Remaining vehicle capacity is used throughout optimisation.

    Returns the best group and its route, or None if no feasible
    combination exists.
    """

    if not isinstance(requests, list):
        raise ValueError("Passenger requests must be supplied as a list.")

    if not requests:
        return None

    if len(requests) > MAX_CANDIDATES:
        raise ValueError(
            f"Group selection supports up to {MAX_CANDIDATES} candidates."
        )

    # Determine the actual available capacity, accounting for
    # seats already reserved by confirmed bookings.
    available_seats = _get_remaining_seat_capacity(offer)

    # No seats remain, so there cannot be a feasible passenger group.
    if available_seats < 1:
        return None

    # Pass a copy of the offer to the route optimiser.
    # Its existing available_seats field must represent the
    # remaining capacity, not the original vehicle capacity.
    optimisation_offer = dict(offer)

    optimisation_offer["available_seats"] = available_seats
    optimisation_offer["remaining_seats"] = available_seats

    # Validate each candidate before generating combinations.
    candidate_ids = set()

    for passenger in requests:

        if not isinstance(passenger, dict):
            raise ValueError(
                "A passenger candidate contains invalid data."
            )

        try:
            request_id = passenger["id"]
            passenger_count_value = passenger["passenger_count"]

            if (
                request_id is None
                or isinstance(request_id, bool)
                or isinstance(passenger_count_value, bool)
            ):
                raise ValueError

            passenger_count = int(passenger_count_value)

            if passenger_count < 1:
                raise ValueError

            # Reject fractional floating-point passenger counts.
            if (
                isinstance(passenger_count_value, float)
                and not passenger_count_value.is_integer()
            ):
                raise ValueError

            if request_id in candidate_ids:
                raise ValueError

            candidate_ids.add(request_id)

        except (KeyError, TypeError, ValueError):
            raise ValueError(
                "A passenger candidate contains invalid data."
            ) from None

    # ---------------------------------------------------------
    # Shared duration matrix
    # ---------------------------------------------------------

    shared_matrix_provider = None

    if route_duration_fn is None:

        matrix_source = (
            duration_matrix_fn or get_driving_duration_matrix
        )

        cached_matrix = None
        coordinate_indexes = None

        def shared_matrix_provider(coordinates):
            """
            Retrieve the complete duration matrix once.

            Later calls receive only the relevant submatrix for
            their passenger combination.
            """

            nonlocal cached_matrix, coordinate_indexes

            if cached_matrix is None:

                origin = (
                    float(optimisation_offer["origin_latitude"]),
                    float(optimisation_offer["origin_longitude"]),
                )

                destination = (
                    float(optimisation_offer["destination_latitude"]),
                    float(optimisation_offer["destination_longitude"]),
                )

                all_coordinates = [origin, destination]

                for passenger in requests:

                    all_coordinates.extend([
                        (
                            float(passenger["origin_latitude"]),
                            float(passenger["origin_longitude"]),
                        ),
                        (
                            float(passenger["destination_latitude"]),
                            float(passenger["destination_longitude"]),
                        ),
                    ])

                # Remove duplicate coordinates while preserving order.
                unique_coordinates = list(
                    dict.fromkeys(all_coordinates)
                )

                coordinate_indexes = {
                    coordinate: index
                    for index, coordinate in enumerate(unique_coordinates)
                }

                # The only external matrix request for this selection.
                cached_matrix = matrix_source(unique_coordinates)

                expected_size = len(unique_coordinates)

                if (
                    not isinstance(cached_matrix, (list, tuple))
                    or len(cached_matrix) != expected_size
                    or any(
                        not isinstance(row, (list, tuple))
                        or len(row) != expected_size
                        for row in cached_matrix
                    )
                ):
                    raise ValueError(
                        "Invalid driving duration matrix."
                    )

            # Extract only the coordinates needed by this combination.
            try:
                indexes = [
                    coordinate_indexes[
                        (float(latitude), float(longitude))
                    ]
                    for latitude, longitude in coordinates
                ]

            except (KeyError, TypeError, ValueError):
                raise ValueError(
                    "Invalid coordinates in candidate group."
                ) from None

            return [
                [
                    cached_matrix[row][column]
                    for column in indexes
                ]
                for row in indexes
            ]

    # ---------------------------------------------------------
    # Evaluate candidate groups
    # ---------------------------------------------------------

    feasible_groups = []

    # Never evaluate groups larger than the optimiser supports.
    maximum_group_size = min(
        len(requests),
        MAX_GROUP_REQUESTS,
    )

    # Larger groups are considered first.
    for group_size in range(maximum_group_size, 0, -1):

        for group in combinations(requests, group_size):

            total_passengers = sum(
                int(passenger["passenger_count"])
                for passenger in group
            )

            # Never exceed the remaining vehicle capacity.
            if total_passengers > available_seats:
                continue

            # The optimiser receives the corrected offer capacity.
            routes = optimise_group_route(
                optimisation_offer,
                list(group),
                route_duration_fn=route_duration_fn,
                duration_matrix_fn=shared_matrix_provider,
            )

            if not routes:
                continue

            best_route = routes[0]

            feasible_groups.append({
                "request_ids": best_route["request_ids"],
                "passenger_count": total_passengers,
                "group_size": group_size,

                "original_duration_minutes": (
                    best_route["original_duration_minutes"]
                ),

                "shared_duration_minutes": (
                    best_route["shared_duration_minutes"]
                ),

                "additional_travel_time_minutes": (
                    best_route["additional_travel_time_minutes"]
                ),

                "maximum_detour_minutes": (
                    best_route["maximum_detour_minutes"]
                ),

                # This now represents seats remaining when
                # the group was optimised.
                "available_seats": available_seats,

                "passenger_detours": best_route.get(
                    "passenger_detours", []
                ),

                "passenger_detours_within_limits": best_route.get(
                    "passenger_detours_within_limits", False
                ),

                "route_stops": best_route["route_stops"],
                "stop_sequence": best_route["stop_sequence"],
                "status": "selected_group",
            })

    if not feasible_groups:
        return None

    # Prefer more actual passengers, then less additional travel time.
    feasible_groups.sort(
        key=lambda group: (
            -group["passenger_count"],
            group["additional_travel_time_minutes"],
            group["shared_duration_minutes"],
            tuple(group["request_ids"]),
        )
    )

    return feasible_groups[0]
