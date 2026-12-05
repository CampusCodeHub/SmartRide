
from db import (
    get_ride_offer_for_matching,
    get_open_ride_requests_for_matching,
    get_user_ride_request_for_matching,
    get_open_ride_offers_for_matching,
)

from services.matching import evaluate_ride_offer
from services.group_selection import select_best_passenger_group
from services.group_optimisation import GroupOptimisationError
from services.route_verification import (
    RouteVerificationError,
    verify_passenger_detour,
)
from typing import Any

from services.accessibility import (
    decode_accessibility_options,
    accessibility_requirements_supported,
)


MAX_GROUP_CANDIDATES = 10


def _preferences_are_compatible(offer, ride_request):
    """Apply self-declared group preferences and accessibility hard constraints."""
    if bool(offer.get("women_only", False)) != bool(ride_request.get("women_only", False)):
        return False

    needs = decode_accessibility_options(ride_request.get("accessibility_needs"))
    capabilities = decode_accessibility_options(
        offer.get("accessibility_capabilities")
    )
    if needs is None or capabilities is None:
        return False

    if needs:
        return accessibility_requirements_supported(needs, capabilities)

    # Legacy requests used a single yes/no accessibility flag. Keep those
    # records compatible while detailed requests use explicit capabilities.
    if ride_request.get("accessibility_required") and not offer.get("accessibility_supported"):
        return False
    return True


def _retrieve_and_screen_matches(
    offer_id,
    driver_id,
    pickup_radius_km,
    dropoff_radius_km,
    departure_window_minutes,
):
    """Retrieve the offer and screen compatible passenger requests."""

    offer = get_ride_offer_for_matching(offer_id, driver_id)

    if offer is None:
        return None, [], []

    requests = get_open_ride_requests_for_matching(
        travel_date=offer["travel_date"],
        exclude_passenger_id=driver_id,
    )
    requests = [
        item for item in requests
        if _preferences_are_compatible(offer, item)
    ]

    matches = evaluate_ride_offer(
        offer,
        requests,
        pickup_radius_km=pickup_radius_km,
        dropoff_radius_km=dropoff_radius_km,
        departure_window_minutes=departure_window_minutes,
    )
    requests_by_id = {item["id"]: item for item in requests}
    for match in matches:
        passenger = requests_by_id.get(match.get("request_id"), {})
        match["passenger_name"] = passenger.get("passenger_name", "SmartRide student")
        match["passenger_average_rating"] = passenger.get("passenger_average_rating", 0)
        match["passenger_review_count"] = passenger.get("passenger_review_count", 0)

    return offer, requests, matches


def _verify_individual_matches(offer, matches):
    """Verify each potential passenger's individual road detour."""

    for match in matches:
        try:
            verification = verify_passenger_detour(offer, match)
            match.update(verification)

            if verification["detour_within_limit"]:
                match["status"] = "road_verified_match"
            else:
                match["status"] = "rejected_detour"

        except (
            RouteVerificationError,
            KeyError,
            TypeError,
            ValueError,
        ):
            match.update({
                "road_route_verified": False,
                "road_route_status": "unavailable",
                "detour_within_limit": None,
                "requires_road_route_verification": True,
                "status": "verification_pending",
                "explanation": (
                    "The initial journey screening passed, but road "
                    "detour verification is temporarily unavailable. "
                    "Please try again."
                ),
            })

    return matches


def _prepare_group_candidates(matches, requests):
    """Convert verified matches into the group optimiser's format."""

    requests_by_id = {
        passenger["id"]: passenger
        for passenger in requests
    }

    verified_matches = [
        match
        for match in matches
        if match.get("road_route_status") == "accepted"
    ]

    # Only the strongest screening candidates are considered.
    verified_matches = verified_matches[:MAX_GROUP_CANDIDATES]

    candidates = []

    for match in verified_matches:
        original_request = requests_by_id.get(match["request_id"])

        if original_request is None:
            continue

        candidates.append({
            "id": match["request_id"],
            "passenger_id": match.get("passenger_id"),
            "passenger_count": match["passenger_count"],

            "origin_address": match.get("pickup_address"),
            "origin_latitude": match["pickup_latitude"],
            "origin_longitude": match["pickup_longitude"],

            "destination_address": match.get("dropoff_address"),
            "destination_latitude": match["dropoff_latitude"],
            "destination_longitude": match["dropoff_longitude"],

            "max_detour_minutes": original_request[
                "max_detour_minutes"
            ],
        })

    return candidates


def find_matches_for_offer(
    offer_id,
    driver_id,
    pickup_radius_km=2.0,
    dropoff_radius_km=2.0,
    departure_window_minutes=60,
    verify_road_routes=False,
):
    """
    Retrieve, screen and optionally verify passenger matches.

    Preserves the original list-based return format.
    """

    offer, requests, matches = _retrieve_and_screen_matches(
        offer_id,
        driver_id,
        pickup_radius_km,
        dropoff_radius_km,
        departure_window_minutes,
    )

    if offer is None:
        return []

    if verify_road_routes:
        _verify_individual_matches(offer, matches)

    return matches


def find_matching_results_for_offer(
    offer_id,
    driver_id,
    pickup_radius_km=2.0,
    dropoff_radius_km=2.0,
    departure_window_minutes=60,
    verify_road_routes=True,
):
    """
    Return individual matches and the best feasible passenger group.
    """

    offer, requests, matches = _retrieve_and_screen_matches(
        offer_id,
        driver_id,
        pickup_radius_km,
        dropoff_radius_km,
        departure_window_minutes,
    )

    if offer is None:
        return {
            "matches": [],
            "selected_group": None,
            "group_optimisation_status": "offer_not_found",
            "group_optimisation_message": (
                "The ride offer could not be found."
            ),
        }

    if not verify_road_routes:
        return {
            "matches": matches,
            "selected_group": None,
            "group_optimisation_status": "not_run",
            "group_optimisation_message": (
                "Road verification is required before group optimisation."
            ),
        }

    _verify_individual_matches(offer, matches)

    candidates = _prepare_group_candidates(matches, requests)

    if not candidates:
        return {
            "matches": matches,
            "selected_group": None,
            "group_optimisation_status": "no_verified_candidates",
            "group_optimisation_message": (
                "No individually road-verified passengers are available "
                "for group optimisation."
            ),
        }

    try:
        selected_group = select_best_passenger_group(
            offer,
            candidates,
        )

        if selected_group is None:
            return {
                "matches": matches,
                "selected_group": None,
                "group_optimisation_status": "no_feasible_group",
                "group_optimisation_message": (
                    "No passenger group satisfies the available seats "
                    "and individual detour limits."
                ),
            }

        return {
            "matches": matches,
            "selected_group": selected_group,
            "group_optimisation_status": "success",
            "group_optimisation_message": (
                "The best feasible passenger group has been selected."
            ),
        }

    except (
        RouteVerificationError,
        GroupOptimisationError,
        KeyError,
        TypeError,
        ValueError,
    ):
        return {
            "matches": matches,
            "selected_group": None,
            "group_optimisation_status": "unavailable",
            "group_optimisation_message": (
                "Group optimisation is temporarily unavailable. "
                "Please try again."
            ),
        }


def find_matching_offers_for_request(
    ride_request_id: int,
    passenger_id: int,
    *,
    verify_road_routes: bool = True,
) -> dict[str, Any]:
    """
    Find compatible driver offers for one passenger's saved ride request.

    Reuses:
    - Existing approximate route, date, time and seat screening.
    - Existing OSRM road-detour verification.

    Returns ranked driver offers. These are recommendations only;
    no booking is created by this function.
    """
    if (
        isinstance(ride_request_id, bool)
        or not isinstance(ride_request_id, int)
        or ride_request_id <= 0
    ):
        raise ValueError("A valid ride request ID is required.")

    if (
        isinstance(passenger_id, bool)
        or not isinstance(passenger_id, int)
        or passenger_id <= 0
    ):
        raise ValueError("A valid passenger ID is required.")

    # Retrieve only this passenger's own open ride request.
    ride_request = get_user_ride_request_for_matching(
        ride_request_id=ride_request_id,
        passenger_id=passenger_id,
    )

    if ride_request is None:
        raise ValueError(
            "Open ride request not found for this passenger."
        )

    # Retrieve eligible driver offers for the same travel date.
    offers = get_open_ride_offers_for_matching(
        travel_date=ride_request["travel_date"],
        exclude_driver_id=passenger_id,
    )

    matches = []

    for offer in offers:
        if not _preferences_are_compatible(offer, ride_request):
            continue

        # Apply the existing matching algorithm to this driver offer
        # and the passenger's single saved request.
        potential_matches = evaluate_ride_offer(
            offer,
            [ride_request],
        )

        if not potential_matches:
            continue

        match = potential_matches[0]

        # Reuse the existing road-verification helper.
        passenger_detour_limit = int(
            ride_request["max_detour_minutes"]
        )

        if verify_road_routes:
            verification_matches = [match]

            verification_result = _verify_individual_matches(
                offer,
                verification_matches,
            )

            # Support either an in-place helper or one returning a list.
            if (
                isinstance(verification_result, list)
                and verification_result
            ):
                match = verification_result[0]
            else:
                match = verification_matches[0]

            match["passenger_max_detour_minutes"] = (
                passenger_detour_limit
            )

            if match.get("road_route_status") == "accepted":
                additional_time = float(
                    match.get("additional_travel_time_minutes", 0)
                )
                passenger_detour_ok = (
                    additional_time <= passenger_detour_limit
                )
                match["passenger_detour_within_limit"] = (
                    passenger_detour_ok
                )

                if not passenger_detour_ok:
                    match.update({
                        "road_route_status": "rejected",
                        "status": "rejected_passenger_detour",
                        "explanation": (
                            f"The additional journey time is "
                            f"{additional_time:.1f} minutes, exceeding "
                            f"your {passenger_detour_limit}-minute "
                            f"maximum."
                        ),
                    })
            else:
                match["passenger_detour_within_limit"] = None

        else:
            match.update({
                "road_route_verified": False,
                "road_route_status": "not_checked",
                "passenger_max_detour_minutes": (
                    passenger_detour_limit
                ),
                "passenger_detour_within_limit": None,
                "requires_road_route_verification": True,
                "explanation": (
                    "The offer passed approximate matching. "
                    "Road-route verification has not been performed."
                ),
            })

        # Attach the driver's saved offer and profile information.
        match.update({
            "offer_id": offer["id"],
            "driver_id": offer["driver_id"],
            "driver_name": offer.get("driver_name"),
            "driver_university": offer.get("driver_university"),
            "driver_is_available": bool(offer.get("driver_is_available", False)),
            "driver_average_rating": offer.get("driver_average_rating", 0),
            "driver_review_count": offer.get("driver_review_count", 0),
            "women_only": bool(offer.get("women_only", False)),
            "accessibility_supported": bool(offer.get("accessibility_supported", False)),
            "accessibility_capabilities": decode_accessibility_options(
                offer.get("accessibility_capabilities")
            ) or [],

            "offer_origin_address": offer["origin_address"],
            "offer_destination_address": offer["destination_address"],

            "offer_departure_time": offer["departure_time"],
            "offer_travel_date": offer["travel_date"],

            "available_seats": offer["available_seats"],
            "reserved_seats": offer["reserved_seats"],
            "remaining_seats": offer["remaining_seats"],

            "estimated_total_cost": offer.get("estimated_total_cost"),
            "currency": offer.get("currency") or "GBP",
        })

        matches.append(match)

    # Rank road-verified accepted offers first, followed by offers
    # awaiting verification, then rejected routes.
    route_priority = {
        "accepted": 0,
        "not_checked": 1,
        "unavailable": 2,
        "rejected": 3,
    }

    matches.sort(
        key=lambda item: (
            route_priority.get(
                item.get("road_route_status"),
                4,
            ),
            item["screening_score"],
            item["departure_difference_minutes"],
            item["offer_id"],
        )
    )

    return {
        "ride_request_id": ride_request_id,
        "match_count": len(matches),
        "matches": matches,

        "verified_match_count": sum(
            match.get("road_route_status") == "accepted"
            for match in matches
        ),

        "rejected_match_count": sum(
            match.get("road_route_status") == "rejected"
            for match in matches
        ),

        "pending_verification_count": sum(
            match.get("road_route_status") in {
                "unavailable",
                "not_checked",
            }
            for match in matches
        ),

        "message": (
            "Compatible driver offers have been screened and "
            "road-route verification has been processed."
            if matches
            else "No compatible driver offers were found."
        ),
    }
