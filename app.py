import os
from datetime import date, time
from decimal import Decimal, InvalidOperation

from flask import Flask, jsonify, render_template, request, url_for

from services.matching_service import (
    find_matching_results_for_offer,
    find_matching_offers_for_request,
)

from auth import (
    get_authenticated_clerk_user_id,
    get_clerk_user_profile,
)

from db import (
    create_vehicle,
    get_driver_vehicles,
    update_vehicle,
    deactivate_vehicle,
    create_ride_offer,
    create_ride_request,
    create_ride_payment,
    get_db_connection,
    get_or_create_user,
    get_user_by_clerk_id,
    get_user_ride_requests,
    get_user_ride_offers,
    get_editable_ride_request,
    update_ride_request,
    get_editable_ride_offer,
    update_ride_offer,
    get_ride_offer_for_matching,
    get_ride_payments_for_offer,
    get_user_ride_payments,
    get_driver_ride_payments,
    get_driver_ride_cost_adjustments,
    set_demo_payment_status,
    set_demo_verification_status,
    create_ride_cost_adjustment,
    get_ride_cost_adjustments_for_offer,
    get_user_ride_cost_adjustments,
    set_demo_adjustment_payment_status,
    create_ride_booking,
    get_driver_booking_requests,
    get_user_ride_bookings,
    accept_ride_booking,
    reject_ride_booking,
    cancel_ride_booking,
    cancel_ride_request,
    cancel_ride_offer,
    set_driver_availability,
    get_driver_availability,
    get_driver_confirmed_bookings,
    start_ride_booking,
    complete_ride_booking,
    save_driver_live_location,
    get_booking_live_location,
    stop_driver_live_location,
    create_ride_review,
    get_user_received_reviews,
    get_user_review_summary,
    create_safety_report,
    get_user_smartpoints,
    create_user_notification,
    get_user_notifications,
    mark_user_notification_read,
)

from services.accessibility import (
    ACCESSIBILITY_OPTIONS,
    read_form_accessibility_options,
)

from services.geocoding import (
    GeocodingConfigurationError,
    GeocodingError,
    LocationNotFoundError,
    autocomplete_locations,
    geocode_address,
    reverse_geocode_coordinates,
)


app = Flask(__name__)

from services.discover import discover_bp

app.register_blueprint(discover_bp)


# =========================================
# TEMPLATE CONFIGURATION
# =========================================

@app.context_processor
def inject_clerk_config():
    return {
        "clerk_publishable_key": os.getenv(
            "CLERK_PUBLISHABLE_KEY", ""
        ),
        "accessibility_options": ACCESSIBILITY_OPTIONS,
    }


# =========================================
# PASSENGER JOURNEY VALIDATION
# =========================================

def validate_journey(data):
    """Validate submitted passenger journey details."""

    origin = data.get("origin", "").strip()
    destination = data.get("destination", "").strip()
    travel_date = data.get("travel_date", "")
    departure_time = data.get("departure_time", "")
    max_detour = data.get("max_detour", "")
    passengers = data.get("passengers", "")
    women_only = data.get("women_only") in {"on", "1", "true", True}
    accessibility_needs, invalid_accessibility = read_form_accessibility_options(
        data, "accessibility_needs"
    )
    legacy_accessibility_required = data.get("accessibility_required") in {
        "on", "1", "true", True
    }
    accessibility_required = bool(accessibility_needs) or legacy_accessibility_required

    error = None
    selected_date = None

    if not origin or not destination:
        error = "Starting location and destination are required."

    elif len(origin) > 200 or len(destination) > 200:
        error = "Locations must be 200 characters or fewer."

    if error is None:
        try:
            selected_date = date.fromisoformat(travel_date)

        except (ValueError, TypeError):
            error = "Please provide a valid travel date."

        else:
            if selected_date < date.today():
                error = "Travel date cannot be in the past."

    if error is None:
        try:
            time.fromisoformat(departure_time)

        except (ValueError, TypeError):
            error = "Please provide a valid departure time."

    if error is None and invalid_accessibility:
        error = "Please choose valid accessibility requirements."

    if (
        error is None
        and max_detour not in {"5", "10", "15", "20", "30"}
    ):
        error = "Please select a valid maximum extra travel time."

    if (
        error is None
        and passengers not in {"1", "2", "3", "4", "5"}
    ):
        error = "Please select a valid passenger count."

    form_data = {
        "origin": origin,
        "destination": destination,
        "travel_date": travel_date,
        "departure_time": departure_time,
        "max_detour": max_detour,
        "passengers": passengers,
        "women_only": women_only,
        "accessibility_required": accessibility_required,
        "accessibility_needs": accessibility_needs,
    }

    if error:
        return None, form_data, error

    journey = {
        "origin": origin,
        "destination": destination,
        "travel_date": selected_date.strftime("%d %B %Y"),
        "travel_date_iso": selected_date.isoformat(),
        "departure_time": departure_time,
        "max_detour": int(max_detour),
        "passengers": int(passengers),
        "women_only": women_only,
        "accessibility_required": accessibility_required,
        "accessibility_needs": accessibility_needs,
    }

    return journey, form_data, None


# =========================================
# DRIVER RIDE OFFER VALIDATION
# =========================================

def validate_ride_offer(data):
    """Validate submitted driver offer details."""

    origin = data.get("origin", "").strip()
    destination = data.get("destination", "").strip()
    travel_date = data.get("travel_date", "")
    departure_time = data.get("departure_time", "")
    available_seats = data.get("available_seats", "")
    vehicle_id_raw = (data.get("vehicle_id") or "").strip()
    vehicle_id = None
    max_detour = data.get("max_detour", "")
    estimated_cost_raw = data.get("estimated_total_cost", "")
    women_only = data.get("women_only") in {"on", "1", "true", True}
    accessibility_capabilities, invalid_accessibility = read_form_accessibility_options(
        data, "accessibility_capabilities"
    )
    legacy_accessibility_supported = data.get("accessibility_supported") in {
        "on", "1", "true", True
    }
    accessibility_supported = bool(accessibility_capabilities) or legacy_accessibility_supported

    error = None
    selected_date = None
    estimated_total_cost = None

    if not origin or not destination:
        error = "Starting location and destination are required."

    elif len(origin) > 200 or len(destination) > 200:
        error = "Locations must be 200 characters or fewer."

    if error is None:
        try:
            selected_date = date.fromisoformat(travel_date)

        except (ValueError, TypeError):
            error = "Please provide a valid travel date."

        else:
            if selected_date < date.today():
                error = "Travel date cannot be in the past."

    if error is None:
        try:
            time.fromisoformat(departure_time)

        except (ValueError, TypeError):
            error = "Please provide a valid departure time."

    if error is None and vehicle_id_raw:
        try:
            vehicle_id = int(vehicle_id_raw)
            if vehicle_id <= 0:
                raise ValueError
        except (TypeError, ValueError):
            error = "Please select a valid registered vehicle."

    if error is None and invalid_accessibility:
        error = "Please choose valid accessibility capabilities."

    if (
        error is None
        and available_seats not in {"1", "2", "3", "4", "5"}
    ):
        error = "Please select a valid number of available seats."

    if (
        error is None
        and max_detour not in {"5", "10", "15", "20", "30"}
    ):
        error = "Please select a valid maximum detour time."

    # Validate the estimated total journey cost.
    if error is None:
        try:
            estimated_total_cost = Decimal(
                str(estimated_cost_raw).strip()
            )

        except (InvalidOperation, ValueError, TypeError):
            error = "Please enter a valid estimated journey cost."

        if error is None:

            if not estimated_total_cost.is_finite():
                error = "Estimated journey cost must be a valid number."

            elif estimated_total_cost <= Decimal("0"):
                error = "Estimated journey cost must be greater than zero."

            elif estimated_total_cost > Decimal("99999999.99"):
                error = "Estimated journey cost exceeds the allowed limit."

            elif estimated_total_cost.as_tuple().exponent < -2:
                error = "Please enter no more than two decimal places."

            else:
                estimated_total_cost = estimated_total_cost.quantize(
                    Decimal("0.01")
                )

    form_data = {
        "origin": origin,
        "destination": destination,
        "travel_date": travel_date,
        "departure_time": departure_time,
        "available_seats": available_seats,
        "vehicle_id": vehicle_id_raw,
        "max_detour": max_detour,
        "estimated_total_cost": estimated_cost_raw,
        "women_only": women_only,
        "accessibility_supported": accessibility_supported,
        "accessibility_capabilities": accessibility_capabilities,
    }

    if error:
        return None, form_data, error

    offer = {
        "origin": origin,
        "destination": destination,
        "travel_date": selected_date.strftime("%d %B %Y"),
        "travel_date_iso": selected_date.isoformat(),
        "departure_time": departure_time,
        "available_seats": int(available_seats),
        "vehicle_id": vehicle_id,
        "max_detour": int(max_detour),
        "estimated_total_cost": estimated_total_cost,
        "currency": "GBP",
        "women_only": women_only,
        "accessibility_supported": accessibility_supported,
        "accessibility_capabilities": accessibility_capabilities,
    }

    return offer, form_data, None


# =========================================
# AUTHENTICATED USER HELPER
# =========================================

def get_current_active_user():
    """
    Retrieve the active SmartRide user associated with
    the authenticated Clerk session.

    The user ID is obtained from the verified Clerk identity,
    never from client-submitted data.

    Returns:
        (user, error_response)
    """

    try:
        clerk_user_id = get_authenticated_clerk_user_id(request)

    except Exception:
        app.logger.exception("Clerk authentication failed")

        return None, (
            jsonify({
                "error": (
                    "Unable to verify your account. "
                    "Please sign in again."
                )
            }),
            401,
        )

    if clerk_user_id is None:
        return None, (
            jsonify({
                "error": "Please sign in to continue."
            }),
            401,
        )

    try:
        user = get_user_by_clerk_id(clerk_user_id)

        if user is None:
            return None, (
                jsonify({
                    "error": (
                        "Please complete your SmartRide profile first."
                    )
                }),
                403,
            )

        if user["account_status"] != "active":
            return None, (
                jsonify({
                    "error": (
                        "Your SmartRide account is not currently active."
                    )
                }),
                403,
            )

        return user, None

    except Exception:
        app.logger.exception(
            "Unable to retrieve authenticated user"
        )

        return None, (
            jsonify({
                "error": "Unable to retrieve your profile right now."
            }),
            500,
        )


# =========================================
# HOME
# =========================================

@app.route("/")
def home():
    return render_template(
        "home.html",
        clerk_publishable_key=os.getenv(
            "CLERK_PUBLISHABLE_KEY", ""
        ),
    )


def _date_input_value(value):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value or "")[:10]


def _time_input_value(value):
    if hasattr(value, "strftime"):
        return value.strftime("%H:%M")
    return str(value or "")[:5]


# =========================================
# FIND A RIDE
# =========================================

@app.route("/find-ride", methods=["GET", "POST"])
def find_ride():
    """Display, create or edit passenger ride requests."""
    today = date.today().isoformat()

    def active_profile():
        try:
            clerk_user_id = get_authenticated_clerk_user_id(request)
            if clerk_user_id is None:
                if request.method == "POST":
                    return None, ("Please sign in before submitting a journey.", 401)
                return None, ("Please sign in before editing a journey.", 401)
            user = get_user_by_clerk_id(clerk_user_id)
            if user is None:
                return None, ("Please complete your SmartRide profile first.", 403)
            if user.get("account_status") != "active":
                return None, ("Your SmartRide account is not currently active.", 403)
            return user, None
        except Exception:
            app.logger.exception("Unable to authenticate passenger journey form")
            return None, ("Unable to verify your account. Please sign in again.", 401)

    if request.method == "GET":
        edit_id_raw = request.args.get("edit_id", "").strip()
        if edit_id_raw:
            try:
                edit_id = int(edit_id_raw)
                if edit_id <= 0:
                    raise ValueError
            except ValueError:
                return "Invalid ride request ID.", 400

            user, error_response = active_profile()
            if error_response:
                return error_response
            try:
                ride = get_editable_ride_request(edit_id, user["id"])
            except Exception:
                app.logger.exception("Unable to load passenger ride request for editing")
                return "Unable to load this ride request right now.", 500
            if ride is None:
                return (
                    "This ride request cannot be edited. It may no longer be open, "
                    "may belong to another account, or may already have a booking."
                ), 409

            form_data = {
                "origin": ride["origin_address"],
                "destination": ride["destination_address"],
                "travel_date": _date_input_value(ride["travel_date"]),
                "departure_time": _time_input_value(ride["departure_time"]),
                "max_detour": str(ride["max_detour_minutes"]),
                "passengers": str(ride["passenger_count"]),
                "women_only": bool(ride.get("women_only")),
                "accessibility_required": bool(ride.get("accessibility_required")),
                "accessibility_needs": ride.get("accessibility_needs") or [],
            }
            return render_template(
                "find_ride.html", today=today, form_data=form_data,
                edit_mode=True, edit_id=edit_id,
            )

        form_data = request.args
        if not request.args or not any(request.args.values()):
            return render_template("find_ride.html", today=today, edit_mode=False)

        if request.args.get("edit") == "1":
            return render_template("find_ride.html", today=today, form_data=form_data, edit_mode=False)

        journey, submitted_data, error = validate_journey(request.args)
        if error:
            return render_template(
                "find_ride.html", today=today, error=error,
                form_data=submitted_data, edit_mode=False,
            ), 400
        return render_template("ride_results.html", journey=journey, saved=False)

    edit_id_raw = request.form.get("edit_id", "").strip()
    edit_id = None
    if edit_id_raw:
        try:
            edit_id = int(edit_id_raw)
            if edit_id <= 0:
                raise ValueError
        except ValueError:
            return "Invalid ride request ID.", 400
    edit_mode = edit_id is not None

    journey, submitted_data, error = validate_journey(request.form)
    if error:
        return render_template(
            "find_ride.html", today=today, error=error,
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id,
        ), 400

    user, error_response = active_profile()
    if error_response:
        message, status = error_response
        return render_template(
            "find_ride.html", today=today, error=message,
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id,
        ), status

    try:
        origin_location = geocode_address(journey["origin"])
        destination_location = geocode_address(journey["destination"])
    except LocationNotFoundError:
        return render_template(
            "find_ride.html", today=today,
            error="We couldn't find one of those locations. Please check the addresses and try again.",
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id,
        ), 400
    except GeocodingConfigurationError:
        app.logger.exception("Passenger journey geocoding configuration error")
        return render_template(
            "find_ride.html", today=today,
            error="Location search is not configured correctly. Please try again later.",
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id,
        ), 500
    except GeocodingError:
        app.logger.exception("Passenger journey geocoding service unavailable")
        return render_template(
            "find_ride.html", today=today,
            error="Location search is temporarily unavailable. Please try again.",
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id,
        ), 503

    try:
        if edit_mode:
            updated = update_ride_request(
                request_id=edit_id, passenger_id=user["id"],
                origin=journey["origin"], destination=journey["destination"],
                origin_latitude=origin_location["latitude"],
                origin_longitude=origin_location["longitude"],
                destination_latitude=destination_location["latitude"],
                destination_longitude=destination_location["longitude"],
                travel_date=journey["travel_date_iso"],
                departure_time=journey["departure_time"],
                passenger_count=journey["passengers"],
                max_detour_minutes=journey["max_detour"],
                women_only=journey["women_only"],
                accessibility_required=journey["accessibility_required"],
                accessibility_needs=journey["accessibility_needs"],
            )
            if not updated:
                return render_template(
                    "find_ride.html", today=today,
                    error="This request can no longer be edited because it is no longer open or a booking has been created. Refresh your dashboard.",
                    form_data=submitted_data, edit_mode=True, edit_id=edit_id,
                ), 409
            request_id = edit_id
        else:
            request_id = create_ride_request(
                passenger_id=user["id"],
                origin=journey["origin"],
                destination=journey["destination"],
                origin_latitude=origin_location["latitude"],
                origin_longitude=origin_location["longitude"],
                destination_latitude=destination_location["latitude"],
                destination_longitude=destination_location["longitude"],
                travel_date=journey["travel_date_iso"],
                departure_time=journey["departure_time"],
                passenger_count=journey["passengers"],
                max_detour_minutes=journey["max_detour"],
                **({
                    "women_only": journey["women_only"],
                    "accessibility_required": journey["accessibility_required"],
                    "accessibility_needs": journey["accessibility_needs"],
                } if journey["women_only"] or journey["accessibility_required"] else {}),
            )
    except Exception:
        app.logger.exception("Unable to save or update passenger ride request")
        return render_template(
            "find_ride.html", today=today,
            error="We couldn't save your journey right now. Please try again.",
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id,
        ), 500

    journey["request_id"] = request_id
    journey["origin_display_name"] = origin_location["display_name"]
    journey["destination_display_name"] = destination_location["display_name"]
    return render_template(
        "ride_results.html", journey=journey, saved=True, updated=edit_mode,
    ), 200 if edit_mode else 201


# =========================================
# OFFER A RIDE
# =========================================

@app.route("/offer-ride", methods=["GET", "POST"])
def offer_ride():
    """Display, create or edit a driver's ride offer."""
    today = date.today().isoformat()

    def active_profile():
        try:
            clerk_user_id = get_authenticated_clerk_user_id(request)
            if clerk_user_id is None:
                return None, ("Please sign in before publishing a ride offer.", 401)
            user = get_user_by_clerk_id(clerk_user_id)
            if user is None:
                return None, ("Please complete your SmartRide profile before publishing an offer.", 403)
            if user.get("account_status") != "active":
                return None, ("Your SmartRide account is not currently active.", 403)
            return user, None
        except Exception:
            app.logger.exception("Unable to authenticate driver ride form")
            return None, ("Unable to verify your account. Please sign in again.", 401)

    if request.method == "GET":
        edit_id_raw = request.args.get("edit_id", "").strip()
        if edit_id_raw:
            try:
                edit_id = int(edit_id_raw)
                if edit_id <= 0:
                    raise ValueError
            except ValueError:
                return "Invalid ride offer ID.", 400

            user, error_response = active_profile()
            if error_response:
                return error_response
            try:
                offer_record = get_editable_ride_offer(edit_id, user["id"])
            except Exception:
                app.logger.exception("Unable to load driver ride offer for editing")
                return "Unable to load this ride offer right now.", 500
            if offer_record is None:
                return (
                    "This ride offer cannot be edited. It may no longer be open, "
                    "may belong to another account, or may already have a booking."
                ), 409

            form_data = {
                "origin": offer_record["origin_address"],
                "destination": offer_record["destination_address"],
                "travel_date": _date_input_value(offer_record["travel_date"]),
                "departure_time": _time_input_value(offer_record["departure_time"]),
                "available_seats": str(offer_record["available_seats"]),
                "vehicle_id": str(offer_record.get("vehicle_id") or ""),
                "max_detour": str(offer_record["max_detour_minutes"]),
                "estimated_total_cost": str(offer_record.get("estimated_total_cost") or ""),
                "women_only": bool(offer_record.get("women_only")),
                "accessibility_supported": bool(offer_record.get("accessibility_supported")),
                "accessibility_capabilities": offer_record.get("accessibility_capabilities") or [],
            }
            try:
                vehicles = get_driver_vehicles(user["id"])
            except Exception:
                app.logger.exception("Unable to load driver vehicles")
                vehicles = []
            return render_template(
                "offer_ride.html", today=today, form_data=form_data,
                edit_mode=True, edit_id=edit_id, vehicles=vehicles,
            )

        vehicles = []
        try:
            user, error_response = active_profile()
            if error_response is None:
                vehicles = get_driver_vehicles(user["id"])
        except Exception:
            app.logger.exception("Unable to load driver vehicles")
        return render_template("offer_ride.html", today=today, edit_mode=False, vehicles=vehicles)

    edit_id_raw = request.form.get("edit_id", "").strip()
    edit_id = None
    if edit_id_raw:
        try:
            edit_id = int(edit_id_raw)
            if edit_id <= 0:
                raise ValueError
        except ValueError:
            return "Invalid ride offer ID.", 400
    edit_mode = edit_id is not None
    vehicles = []

    # Validate fields before authentication, and invoke Clerk only once for valid submissions.
    offer, submitted_data, error = validate_ride_offer(request.form)
    if error:
        return render_template(
            "offer_ride.html", today=today, error=error,
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id, vehicles=vehicles,
        ), 400

    user, error_response = active_profile()
    if error_response:
        message, status = error_response
        return render_template(
            "offer_ride.html", today=today, error=message,
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id, vehicles=vehicles,
        ), status

    try:
        vehicles = get_driver_vehicles(user["id"])
    except Exception:
        app.logger.exception("Unable to load driver vehicles for ride form")
        vehicles = []

    try:
        origin_location = geocode_address(offer["origin"])
        destination_location = geocode_address(offer["destination"])
    except LocationNotFoundError:
        return render_template(
            "offer_ride.html", today=today,
            error="We couldn't find one of those locations. Please check the addresses and try again.",
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id, vehicles=vehicles,
        ), 400
    except GeocodingConfigurationError:
        app.logger.exception("Driver offer geocoding configuration error")
        return render_template(
            "offer_ride.html", today=today,
            error="Location search is not configured correctly. Please try again later.",
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id, vehicles=vehicles,
        ), 500
    except GeocodingError:
        app.logger.exception("Driver offer geocoding service unavailable")
        return render_template(
            "offer_ride.html", today=today,
            error="Location search is temporarily unavailable. Please try again.",
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id, vehicles=vehicles,
        ), 503

    try:
        if edit_mode:
            updated = update_ride_offer(
                offer_id=edit_id, driver_id=user["id"],
                origin=offer["origin"], destination=offer["destination"],
                origin_latitude=origin_location["latitude"],
                origin_longitude=origin_location["longitude"],
                destination_latitude=destination_location["latitude"],
                destination_longitude=destination_location["longitude"],
                travel_date=offer["travel_date_iso"],
                departure_time=offer["departure_time"],
                available_seats=offer["available_seats"],
                max_detour_minutes=offer["max_detour"],
                estimated_total_cost=offer["estimated_total_cost"],
                currency=offer["currency"], women_only=offer["women_only"],
                accessibility_supported=offer["accessibility_supported"],
                accessibility_capabilities=offer["accessibility_capabilities"],
                vehicle_id=offer["vehicle_id"],
            )
            if not updated:
                return render_template(
                    "offer_ride.html", today=today,
                    error="This offer can no longer be edited because it is no longer open or a booking has been created. Refresh your dashboard.",
                    form_data=submitted_data, edit_mode=True, edit_id=edit_id, vehicles=vehicles,
                ), 409
            offer_id = edit_id
        else:
            create_offer_kwargs = {
                "driver_id": user["id"],
                "origin": offer["origin"],
                "destination": offer["destination"],
                "origin_latitude": origin_location["latitude"],
                "origin_longitude": origin_location["longitude"],
                "destination_latitude": destination_location["latitude"],
                "destination_longitude": destination_location["longitude"],
                "travel_date": offer["travel_date_iso"],
                "departure_time": offer["departure_time"],
                "available_seats": offer["available_seats"],
                "max_detour_minutes": offer["max_detour"],
                "estimated_total_cost": offer["estimated_total_cost"],
                "currency": offer["currency"],
            }
            if offer.get("vehicle_id") is not None:
                create_offer_kwargs["vehicle_id"] = offer["vehicle_id"]
            if offer["women_only"] or offer["accessibility_supported"]:
                create_offer_kwargs.update({
                    "women_only": offer["women_only"],
                    "accessibility_supported": offer["accessibility_supported"],
                    "accessibility_capabilities": offer["accessibility_capabilities"],
                })
            offer_id = create_ride_offer(**create_offer_kwargs)
    except ValueError as exc:
        return render_template(
            "offer_ride.html", today=today,
            error=str(exc), form_data=submitted_data,
            edit_mode=edit_mode, edit_id=edit_id, vehicles=vehicles,
        ), 400
    except Exception:
        app.logger.exception("Unable to save or update driver ride offer")
        return render_template(
            "offer_ride.html", today=today,
            error="We couldn't publish your ride offer right now. Please try again.",
            form_data=submitted_data, edit_mode=edit_mode, edit_id=edit_id, vehicles=vehicles,
        ), 500

    offer["offer_id"] = offer_id
    offer["origin_display_name"] = origin_location["display_name"]
    offer["destination_display_name"] = destination_location["display_name"]
    offer["origin_latitude"] = origin_location["latitude"]
    offer["origin_longitude"] = origin_location["longitude"]
    offer["destination_latitude"] = destination_location["latitude"]
    offer["destination_longitude"] = destination_location["longitude"]

    return render_template(
        "ride_offer_results.html", offer=offer, updated=edit_mode,
    ), 200 if edit_mode else 201


# =========================================
# DASHBOARD
# =========================================

@app.route("/dashboard")
def dashboard():
    """Display the signed-in student's ride activity."""

    try:
        clerk_user_id = get_authenticated_clerk_user_id(request)

    except Exception:
        app.logger.exception(
            "Dashboard authentication failed"
        )

        return (
            "Unable to verify your account. Please sign in again.",
            401,
        )

    if clerk_user_id is None:
        return "Please sign in to access your dashboard.", 401

    try:
        user = get_user_by_clerk_id(clerk_user_id)

        if user is None:
            return "Please complete your SmartRide profile first.", 403

        if user["account_status"] != "active":
            return "Your SmartRide account is not currently active.", 403

        ride_requests = get_user_ride_requests(user["id"])
        ride_offers = get_user_ride_offers(user["id"])
        driver_availability = {"is_available": 0, "updated_at": None}
        driver_confirmed_bookings = []
        if user.get("driver_verification_status") == "demo_verified":
            try:
                driver_availability = get_driver_availability(user["id"])
                driver_confirmed_bookings = get_driver_confirmed_bookings(user["id"])
            except Exception:
                app.logger.exception("Driver dashboard features are temporarily unavailable")

        return render_template(
            "dashboard.html",
            user=user,
            ride_requests=ride_requests,
            ride_offers=ride_offers,
            request_count=len(ride_requests),
            offer_count=len(ride_offers),
            driver_availability=driver_availability,
            driver_confirmed_bookings=driver_confirmed_bookings,
        )

    except Exception:
        app.logger.exception(
            "Dashboard retrieval failed"
        )

        return "Unable to load your dashboard right now.", 500




# =========================================
# DRIVER VEHICLE MANAGEMENT API
# =========================================

def _vehicle_payload_from_request():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        raise ValueError("Invalid vehicle details.")

    try:
        model_year = int(data.get("model_year"))
        passenger_capacity = int(data.get("passenger_capacity"))
    except (TypeError, ValueError):
        raise ValueError("Enter a valid model year and passenger capacity.")

    def as_flag(name):
        value = data.get(name, False)
        if isinstance(value, bool):
            return value
        if value in (0, 1, "0", "1"):
            return str(value) == "1"
        raise ValueError(f"Choose a valid value for {name.replace('_', ' ')}.")

    features = data.get("accessibility_features") or []
    if not isinstance(features, list):
        raise ValueError("Accessibility features must be a list.")

    return {
        "make": str(data.get("make") or "").strip(),
        "model": str(data.get("model") or "").strip(),
        "model_year": model_year,
        "colour": str(data.get("colour") or "").strip(),
        "registration_number": str(data.get("registration_number") or "").strip(),
        "passenger_capacity": passenger_capacity,
        "photo_url": str(data.get("photo_url") or "").strip() or None,
        "body_type": str(data.get("body_type") or "other").strip(),
        "luggage_capacity": str(data.get("luggage_capacity") or "").strip() or None,
        "fuel_type": str(data.get("fuel_type") or "").strip() or None,
        "pets_allowed": as_flag("pets_allowed"),
        "bike_rack_available": as_flag("bike_rack_available"),
        "accessibility_features": features,
    }


@app.route("/api/my-vehicles", methods=["GET", "POST"])
def my_vehicles_api():
    user, error = _json_user()
    if error is not None:
        return error

    try:
        if request.method == "GET":
            vehicles = get_driver_vehicles(user["id"], include_inactive=True)
            return jsonify({
                "success": True,
                "vehicles": [
                    {key: _serialize_matching_value(value) for key, value in vehicle.items()}
                    for vehicle in vehicles
                ],
            }), 200

        payload = _vehicle_payload_from_request()
        vehicle_id = create_vehicle(driver_id=user["id"], **payload)
        return jsonify({
            "success": True,
            "message": "Vehicle registered successfully.",
            "vehicle_id": vehicle_id,
        }), 201

    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:
        app.logger.exception("Vehicle retrieval or registration failed")
        return jsonify({"success": False, "error": "Unable to process your vehicle details right now."}), 500


@app.route("/api/vehicles/<int:vehicle_id>", methods=["PUT", "DELETE"])
def manage_vehicle_api(vehicle_id):
    user, error = _json_user()
    if error is not None:
        return error

    try:
        if request.method == "DELETE":
            deactivated = deactivate_vehicle(vehicle_id, user["id"])
            if not deactivated:
                return jsonify({"success": False, "error": "Vehicle not found or already inactive."}), 404
            return jsonify({"success": True, "message": "Vehicle deactivated."}), 200

        payload = _vehicle_payload_from_request()
        updated = update_vehicle(vehicle_id=vehicle_id, driver_id=user["id"], **payload)
        if not updated:
            return jsonify({"success": False, "error": "Vehicle not found."}), 404
        return jsonify({"success": True, "message": "Vehicle details updated."}), 200

    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:
        app.logger.exception("Vehicle update or deactivation failed")
        return jsonify({"success": False, "error": "Unable to update this vehicle right now."}), 500


# =========================================
# PASSENGER DRIVER-OFFER MATCHING PAGE
# =========================================

@app.route("/ride-requests/<int:request_id>/matches")
def ride_request_match_page(request_id):
    """Display compatible driver offers for a saved passenger request."""

    return render_template(
        "ride_request_matches.html",
        request_id=request_id,
    )


# =========================================
# RIDE MATCHING PAGE
# =========================================

@app.route("/ride-offers/<int:offer_id>/matches")
def ride_offer_match_page(offer_id):
    """Display the matching interface for a saved ride offer."""

    return render_template(
        "ride_offer_matches.html",
        offer_id=offer_id,
    )


# =========================================
# APPLICATION HEALTH
# =========================================

@app.route("/health")
def health():
    return jsonify({
        "application": "SmartRide",
        "status": "healthy",
    })


@app.route("/api/location/autocomplete", methods=["GET"])
def location_autocomplete():
    """Proxy location suggestions through the server; never expose the Geoapify key."""
    query = request.args.get("q", "").strip()

    if len(query) < 3:
        return jsonify({"features": []}), 200
    if len(query) > 150:
        return jsonify({"error": "Location search must be 150 characters or fewer."}), 400

    try:
        result = autocomplete_locations(query, country_codes="gb", limit=6)
        return jsonify(result), 200
    except GeocodingConfigurationError:
        app.logger.error("Geoapify autocomplete is not configured correctly.")
        return jsonify({
            "error": "Location search is not configured correctly. Please try again later."
        }), 503
    except GeocodingError as error:
        app.logger.warning("Geoapify autocomplete failed: %s", str(error))
        return jsonify({
            "error": "Location suggestions are temporarily unavailable. Please try again."
        }), 503
    except Exception:
        app.logger.exception("Unexpected location autocomplete failure.")
        return jsonify({
            "error": "Unable to load location suggestions right now."
        }), 500


@app.route("/api/location/reverse", methods=["GET"])
def location_reverse():
    """Reverse-geocode device coordinates through the server-side Geoapify key."""
    latitude = request.args.get("lat")
    longitude = request.args.get("lon")

    try:
        result = reverse_geocode_coordinates(
            latitude,
            longitude,
            country_codes="gb",
        )
        return jsonify(result), 200
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except GeocodingConfigurationError:
        app.logger.error("Geoapify reverse geocoding is not configured correctly.")
        return jsonify({
            "error": "Location lookup is not configured correctly. Please try again later."
        }), 503
    except GeocodingError as error:
        app.logger.warning("Geoapify reverse geocoding failed: %s", str(error))
        return jsonify({
            "error": "Unable to convert your device location into an address right now."
        }), 503
    except Exception:
        app.logger.exception("Unexpected reverse geocoding failure.")
        return jsonify({
            "error": "Unable to look up your device location right now."
        }), 500


# =========================================
# CURRENT USER API
# =========================================

@app.route("/api/me", methods=["GET"])
def current_user():
    """Return the verified Clerk identity for the current session."""

    try:
        clerk_user_id = get_authenticated_clerk_user_id(request)

    except Exception:
        app.logger.exception(
            "Clerk authentication failed"
        )

        return jsonify({
            "authenticated": False,
            "error": "Authentication could not be verified.",
        }), 401

    if clerk_user_id is None:
        return jsonify({
            "authenticated": False,
            "error": "Sign-in required.",
        }), 401

    return jsonify({
        "authenticated": True,
        "clerk_user_id": clerk_user_id,
    })


# =========================================
# PROFILE API
# =========================================

@app.route("/api/profile", methods=["GET"])
def get_profile():
    """Retrieve the saved SmartRide profile for the signed-in user."""

    try:
        clerk_user_id = get_authenticated_clerk_user_id(request)

    except Exception:
        app.logger.exception(
            "Profile authentication failed"
        )

        return jsonify({
            "error": "Unable to verify your account.",
        }), 401

    if clerk_user_id is None:
        return jsonify({
            "error": "Sign-in required.",
        }), 401

    try:
        user = get_user_by_clerk_id(clerk_user_id)

        if user is None:
            return jsonify({
                "error": "Student profile not found.",
            }), 404

        profile = {
            "id": user["id"],
            "clerk_user_id": user["clerk_user_id"],
            "display_name": user["display_name"],
            "email": user["email"],
            "university": user["university"],
            "verification_status": user["verification_status"],
            **(
                {"driver_verification_status": user["driver_verification_status"]}
                if "driver_verification_status" in user
                else {}
            ),
            "account_status": user["account_status"],
        }

        return jsonify({
            "profile": profile,
        }), 200

    except Exception:
        app.logger.exception(
            "SmartRide profile retrieval failed"
        )

        return jsonify({
            "error": "Unable to retrieve your profile right now.",
        }), 500


@app.route("/api/profile", methods=["POST"])
def create_profile():
    """Create or retrieve a SmartRide profile for the signed-in user."""

    try:
        clerk_user_id = get_authenticated_clerk_user_id(request)

        if clerk_user_id is None:
            return jsonify({
                "error": "Sign-in required.",
            }), 401

        profile = get_clerk_user_profile(clerk_user_id)

    except Exception:
        app.logger.exception(
            "Profile authentication failed"
        )

        return jsonify({
            "error": "Unable to verify your account.",
        }), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "error": "A JSON request body is required.",
        }), 400

    university = data.get("university")

    if not isinstance(university, str) or not university.strip():
        return jsonify({
            "error": "Please provide your university.",
        }), 400

    university = university.strip()

    if len(university) > 150:
        return jsonify({
            "error": "University must be 150 characters or fewer.",
        }), 400

    try:
        user = get_or_create_user(
            clerk_user_id=profile["clerk_user_id"],
            email=profile["email"],
            display_name=profile["display_name"],
            university=university,
        )

        return jsonify({
            "profile": {
                "id": user["id"],
                "clerk_user_id": user["clerk_user_id"],
                "display_name": user["display_name"],
                "email": user["email"],
                "university": user["university"],
                "verification_status": user["verification_status"],
                **(
                    {"driver_verification_status": user["driver_verification_status"]}
                    if "driver_verification_status" in user
                    else {}
                ),
                "account_status": user["account_status"],
            },
        }), 200

    except ValueError as error:
        return jsonify({
            "error": str(error),
        }), 400

    except Exception:
        app.logger.exception(
            "SmartRide profile creation failed"
        )

        return jsonify({
            "error": "Unable to save your profile right now.",
        }), 500


# =========================================
# DEMO VERIFICATION API
# =========================================

@app.route(
    "/api/demo-verification/<verification_type>",
    methods=["POST"],
)
def demo_verification(verification_type):
    """
    Run a simulated student or driver verification workflow.

    This endpoint is for the academic demonstration only.
    It does not contact a university, access licence databases,
    or verify uploaded identity documents.
    """

    if verification_type not in {"student", "driver"}:
        return jsonify({
            "error": "Invalid verification type.",
        }), 400

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "error": "A JSON request body is required.",
        }), 400

    action = data.get("action")

    if action not in {"submit", "approve", "reject"}:
        return jsonify({
            "error": "Choose a valid demo verification action.",
        }), 400

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    status_field = (
        "verification_status"
        if verification_type == "student"
        else "driver_verification_status"
    )

    current_status = user.get(status_field) or (
        "pending"
        if verification_type == "student"
        else "not_submitted"
    )

    if action == "submit":

        if current_status not in {
            "not_submitted",
            "pending",
            "demo_rejected",
        }:
            return jsonify({
                "error": "This verification has already been completed.",
                "status": current_status,
                "demo_only": True,
            }), 409

        new_status = "pending"

        message = (
            "Your demo verification has been submitted "
            "and is awaiting simulated review."
        )

    elif action == "approve":

        if current_status != "pending":
            return jsonify({
                "error": "Only pending demo verifications can be approved.",
                "status": current_status,
                "demo_only": True,
            }), 409

        new_status = "demo_verified"

        message = (
            "Demo approval completed. This is a simulated result, "
            "not a real identity or licence verification."
        )

    else:

        if current_status != "pending":
            return jsonify({
                "error": "Only pending demo verifications can be rejected.",
                "status": current_status,
                "demo_only": True,
            }), 409

        new_status = "demo_rejected"

        message = (
            "Demo rejection completed. This is a simulated result."
        )

    try:
        updated_user = set_demo_verification_status(
            user_id=user["id"],
            verification_type=verification_type,
            status=new_status,
        )

        return jsonify({
            "success": True,
            "demo_only": True,
            "verification_type": verification_type,
            "status": updated_user[status_field],
            "message": message,
        }), 200

    except ValueError as error:
        return jsonify({
            "error": str(error),
        }), 400

    except Exception:
        app.logger.exception(
            "Demo verification update failed"
        )

        return jsonify({
            "error": "Unable to update demo verification right now.",
        }), 500


# =========================================
# DATABASE HEALTH
# =========================================

@app.route("/db-health")
def db_health():
    connection = None

    try:
        connection = get_db_connection()

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT DATABASE() AS database_name"
            )
            result = cursor.fetchone()

        return jsonify({
            "application": "SmartRide",
            "database_status": "connected",
            "database": result["database_name"],
        })

    except Exception:
        app.logger.exception(
            "Database health check failed"
        )

        return jsonify({
            "application": "SmartRide",
            "database_status": "unavailable",
        }), 503

    finally:
        if connection is not None:
            connection.close()


# =========================================
# RIDE MATCHING API
# =========================================


@app.route(
    "/api/ride-offers/<int:offer_id>/matches",
    methods=["GET"],
)
def get_ride_offer_matches(offer_id):
    """Return ranked potential passenger matches for a verified driver."""

    try:
        clerk_user_id = get_authenticated_clerk_user_id(request)

    except Exception:
        app.logger.exception(
            "Matching endpoint authentication failed"
        )

        return jsonify({
            "error": "Unable to verify your account.",
        }), 401

    if clerk_user_id is None:
        return jsonify({
            "error": "Sign-in required.",
        }), 401

    try:
        user = get_user_by_clerk_id(clerk_user_id)

        if user is None:
            return jsonify({
                "error": "SmartRide profile not found.",
            }), 403

        if user["account_status"] != "active":
            return jsonify({
                "error": "Your SmartRide account is not currently active.",
            }), 403

        if user["verification_status"] != "demo_verified":
            return jsonify({
                "error": (
                    "Student verification is required before "
                    "you can find passenger matches."
                ),
            }), 403

        if user["driver_verification_status"] != "demo_verified":
            return jsonify({
                "error": (
                    "Driver verification is required before "
                    "you can find passenger matches."
                ),
            }), 403

        # Confirm that this open offer belongs to the signed-in driver.
        offer = get_ride_offer_for_matching(
            offer_id=offer_id,
            driver_id=user["id"],
        )

        if offer is None:
            return jsonify({
                "error": (
                    "Ride offer not found or is no longer available."
                ),
            }), 404

        # Find compatible passenger requests and optimise the group.
        matching_results = find_matching_results_for_offer(
            offer_id=offer_id,
            driver_id=user["id"],
            verify_road_routes=True,
        )

        matches = matching_results["matches"]
        selected_group = matching_results["selected_group"]

        return jsonify({
            "offer_id": offer_id,

            # Saved driver's journey coordinates and cost.
            "offer": {
                "origin": offer["origin_address"],
                "destination": offer["destination_address"],

                "origin_latitude": float(
                    offer["origin_latitude"]
                ),
                "origin_longitude": float(
                    offer["origin_longitude"]
                ),

                "destination_latitude": float(
                    offer["destination_latitude"]
                ),
                "destination_longitude": float(
                    offer["destination_longitude"]
                ),

                "estimated_total_cost": (
                    float(offer["estimated_total_cost"])
                    if offer["estimated_total_cost"] is not None
                    else None
                ),

                "currency": offer["currency"] or "GBP",
            },

            # Individual passenger matches.
            "match_count": len(matches),
            "matches": matches,

            # Road-route verification summary.
            "matching_status": "road_route_verification",

            "verified_match_count": sum(
                match.get("road_route_status") == "accepted"
                for match in matches
            ),

            "rejected_match_count": sum(
                match.get("road_route_status") == "rejected"
                for match in matches
            ),

            "pending_verification_count": sum(
                match.get("road_route_status") == "unavailable"
                for match in matches
            ),

            # Optimised passenger group.
            "selected_group": selected_group,

            "group_size": (
                selected_group["group_size"]
                if selected_group else 0
            ),

            "group_passenger_count": (
                selected_group["passenger_count"]
                if selected_group else 0
            ),

            "group_optimisation_status": (
                matching_results["group_optimisation_status"]
            ),

            "group_optimisation_message": (
                matching_results["group_optimisation_message"]
            ),

            "message": (
                "Potential passenger matches have been screened, "
                "road-route verification has been attempted, "
                "and passenger-group optimisation has been processed."
            ),
        }), 200

    except Exception:
        app.logger.exception(
            "Ride offer matching failed"
        )

        return jsonify({
            "error": "Unable to retrieve potential matches right now.",
        }), 500



# =========================================
# PASSENGER DRIVER-OFFER MATCHING API
# =========================================

def _serialize_matching_value(value):
    """Convert matching results into JSON-safe values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    if isinstance(value, Decimal):
        return str(value)

    if hasattr(value, "isoformat"):
        return value.isoformat()

    return str(value)


@app.route(
    "/api/ride-requests/<int:request_id>/matches",
    methods=["GET"],
)
def get_ride_request_matches(request_id):
    """
    Find compatible, road-verified driver offers
    for the signed-in passenger's saved ride request.
    """

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    # Only verified students can search for driver offers.
    if user.get("verification_status") != "demo_verified":
        return jsonify({
            "success": False,
            "error": (
                "Complete student demo verification before "
                "searching for driver offers."
            ),
        }), 403

    try:
        matching_results = find_matching_offers_for_request(
            ride_request_id=request_id,
            passenger_id=user["id"],
            verify_road_routes=True,
        )

        matches = matching_results.get("matches", [])

        serialised_matches = [
            {
                key: _serialize_matching_value(value)
                for key, value in match.items()
            }
            for match in matches
        ]

        return jsonify({
            "success": True,
            "ride_request_id": request_id,

            "match_count": len(serialised_matches),
            "matches": serialised_matches,

            "matching_status": "road_route_verification",

            "verified_match_count": matching_results[
                "verified_match_count"
            ],

            "rejected_match_count": matching_results[
                "rejected_match_count"
            ],

            "pending_verification_count": matching_results[
                "pending_verification_count"
            ],

            "message": matching_results["message"],

            "booking_confirmed": False,
        }), 200

    except ValueError as error:
        return jsonify({
            "success": False,
            "error": str(error),
        }), 404

    except Exception:
        app.logger.exception(
            "Passenger driver-offer matching failed"
        )

        return jsonify({
            "success": False,
            "error": (
                "Unable to retrieve compatible driver offers right now."
            ),
        }), 500


# =========================================
# RIDE BOOKING API
# =========================================

@app.route(
    "/api/ride-requests/<int:request_id>/bookings",
    methods=["POST"],
)
def request_ride_booking(request_id):
    """Allow a verified passenger to request seats on a driver offer."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    if user.get("verification_status") != "demo_verified":
        return jsonify({
            "success": False,
            "error": "Complete student verification before requesting a booking.",
        }), 403

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "error": "A JSON request body is required.",
        }), 400

    offer_id = _positive_integer(data.get("offer_id"))

    if offer_id is None:
        return jsonify({
            "success": False,
            "error": "A valid driver offer ID is required.",
        }), 400

    try:
        # Never trust a browser-submitted offer ID on its own.
        # Re-run the matching and road-detour checks server-side so
        # passengers cannot request a booking for an incompatible offer.
        matching_results = find_matching_offers_for_request(
            ride_request_id=request_id,
            passenger_id=user["id"],
            verify_road_routes=True,
        )

        verified_offer = next(
            (
                match
                for match in matching_results.get("matches", [])
                if (
                    match.get("offer_id") == offer_id
                    and match.get("road_route_status") == "accepted"
                    and match.get("road_route_verified") is True
                    and match.get("detour_within_limit") is True
                    and match.get("passenger_detour_within_limit") is True
                )
            ),
            None,
        )

        if verified_offer is None:
            return jsonify({
                "success": False,
                "error": (
                    "This offer is not currently a verified match for "
                    "your journey. Refresh your driver offers and choose "
                    "a route that satisfies both detour limits."
                ),
            }), 409

        booking = create_ride_booking(
            ride_request_id=request_id,
            ride_offer_id=offer_id,
            passenger_id=user["id"],
        )
        try:
            create_user_notification(
                booking["driver_id"], "booking_request", "New booking request",
                f"{user.get('display_name', 'A student')} requested {booking['passenger_count']} seat(s) on your ride.",
                booking["id"],
            )
        except Exception:
            app.logger.exception("Could not create booking notification")

        return jsonify({
            "success": True,
            "message": "Your booking request has been sent to the driver.",
            "booking": {
                key: _serialize_matching_value(value)
                for key, value in booking.items()
            },
            "booking_confirmed": False,
        }), 201

    except ValueError as error:
        return jsonify({
            "success": False,
            "error": str(error),
        }), 409

    except Exception:
        app.logger.exception("Ride booking request failed")

        return jsonify({
            "success": False,
            "error": "Unable to submit your booking request right now.",
        }), 500


@app.route(
    "/api/my-booking-requests",
    methods=["GET"],
)
def my_driver_booking_requests():
    """Retrieve pending booking requests for the signed-in driver."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    if user.get("driver_verification_status") != "demo_verified":
        return jsonify({
            "success": False,
            "error": "Complete driver verification to access booking requests.",
        }), 403

    try:
        bookings = get_driver_booking_requests(user["id"])

        return jsonify({
            "success": True,
            "booking_count": len(bookings),
            "bookings": [
                {
                    key: _serialize_matching_value(value)
                    for key, value in booking.items()
                }
                for booking in bookings
            ],
        }), 200

    except Exception:
        app.logger.exception("Driver booking requests retrieval failed")

        return jsonify({
            "success": False,
            "error": "Unable to retrieve booking requests right now.",
        }), 500


@app.route(
    "/api/my-bookings",
    methods=["GET"],
)
def my_passenger_bookings():
    """Retrieve booking history for the signed-in passenger."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    try:
        bookings = get_user_ride_bookings(user["id"])

        return jsonify({
            "success": True,
            "booking_count": len(bookings),
            "bookings": [
                {
                    key: _serialize_matching_value(value)
                    for key, value in booking.items()
                }
                for booking in bookings
            ],
        }), 200

    except Exception:
        app.logger.exception("Passenger booking history retrieval failed")

        return jsonify({
            "success": False,
            "error": "Unable to retrieve your bookings right now.",
        }), 500


@app.route(
    "/api/bookings/<int:booking_id>/accept",
    methods=["POST"],
)
def accept_booking(booking_id):
    """Allow the verified driver who owns an offer to accept a booking."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    if user.get("driver_verification_status") != "demo_verified":
        return jsonify({
            "success": False,
            "error": "Complete driver verification before accepting bookings.",
        }), 403

    try:
        booking = accept_ride_booking(
            booking_id=booking_id,
            driver_id=user["id"],
        )
        try:
            create_user_notification(
                booking["passenger_id"], "booking_confirmed", "Ride confirmed",
                "The driver accepted your booking. Your seats are reserved.", booking_id,
            )
        except Exception:
            app.logger.exception("Could not create booking confirmation notification")

        return jsonify({
            "success": True,
            "message": "Booking confirmed and seats reserved successfully.",
            "booking": {
                key: _serialize_matching_value(value)
                for key, value in booking.items()
            },
            "booking_confirmed": True,
        }), 200

    except ValueError as error:
        return jsonify({
            "success": False,
            "error": str(error),
        }), 409

    except Exception:
        app.logger.exception("Booking acceptance failed")

        return jsonify({
            "success": False,
            "error": "Unable to accept this booking right now.",
        }), 500


@app.route(
    "/api/bookings/<int:booking_id>/reject",
    methods=["POST"],
)
def reject_booking(booking_id):
    """Allow the verified driver who owns an offer to reject a booking."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    if user.get("driver_verification_status") != "demo_verified":
        return jsonify({
            "success": False,
            "error": "Complete driver verification before managing bookings.",
        }), 403

    try:
        booking = reject_ride_booking(
            booking_id=booking_id,
            driver_id=user["id"],
        )
        try:
            create_user_notification(
                booking["passenger_id"], "booking_rejected", "Booking not accepted",
                "The driver could not accept this request. You can search for another ride.", booking_id,
            )
        except Exception:
            app.logger.exception("Could not create booking rejection notification")

        return jsonify({
            "success": True,
            "message": "Booking request rejected. The passenger can search again.",
            "booking": {
                key: _serialize_matching_value(value)
                for key, value in booking.items()
            },
        }), 200

    except ValueError as error:
        return jsonify({
            "success": False,
            "error": str(error),
        }), 409

    except Exception:
        app.logger.exception("Booking rejection failed")

        return jsonify({
            "success": False,
            "error": "Unable to reject this booking right now.",
        }), 500

# =========================================
# RIDE CANCELLATION API
# =========================================

def get_cancellation_reason():
    """Validate the JSON cancellation reason."""
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return None, (
            jsonify({
                "success": False,
                "error": "A JSON request body is required.",
            }),
            400,
        )

    reason = data.get("reason")

    if not isinstance(reason, str) or not reason.strip():
        return None, (
            jsonify({
                "success": False,
                "error": "Please provide a cancellation reason.",
            }),
            400,
        )

    reason = reason.strip()

    if len(reason) > 500:
        return None, (
            jsonify({
                "success": False,
                "error": "Cancellation reasons must be 500 characters or fewer.",
            }),
            400,
        )

    return reason, None


@app.route(
    "/api/bookings/<int:booking_id>/cancel",
    methods=["POST"],
)
def cancel_booking(booking_id):
    """Allow a passenger to cancel their own booking."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    reason, error_response = get_cancellation_reason()

    if error_response is not None:
        return error_response

    try:
        result = cancel_ride_booking(
            booking_id=booking_id,
            passenger_id=user["id"],
            reason=reason,
        )

        return jsonify({
            "success": True,
            "message": (
                "Booking cancelled successfully. "
                "Your ride request is available for matching again."
            ),
            "cancellation": result,
        }), 200

    except ValueError as error:
        return jsonify({
            "success": False,
            "error": str(error),
        }), 409

    except Exception:
        app.logger.exception("Passenger booking cancellation failed")

        return jsonify({
            "success": False,
            "error": "Unable to cancel this booking right now.",
        }), 500


@app.route(
    "/api/ride-requests/<int:request_id>/cancel",
    methods=["POST"],
)
def cancel_passenger_request(request_id):
    """Allow a passenger to withdraw their own ride request."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    reason, error_response = get_cancellation_reason()

    if error_response is not None:
        return error_response

    try:
        result = cancel_ride_request(
            request_id=request_id,
            passenger_id=user["id"],
            reason=reason,
        )

        return jsonify({
            "success": True,
            "message": "Your ride request has been cancelled.",
            "cancellation": result,
        }), 200

    except ValueError as error:
        return jsonify({
            "success": False,
            "error": str(error),
        }), 409

    except Exception:
        app.logger.exception("Passenger ride request cancellation failed")

        return jsonify({
            "success": False,
            "error": "Unable to cancel your ride request right now.",
        }), 500


@app.route(
    "/api/ride-offers/<int:offer_id>/cancel",
    methods=["POST"],
)
def cancel_driver_offer(offer_id):
    """Allow a driver to cancel their own ride offer."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    reason, error_response = get_cancellation_reason()

    if error_response is not None:
        return error_response

    try:
        result = cancel_ride_offer(
            offer_id=offer_id,
            driver_id=user["id"],
            reason=reason,
        )

        return jsonify({
            "success": True,
            "message": (
                "Your ride offer has been cancelled. "
                "Affected passenger requests have been reopened."
            ),
            "cancellation": result,
        }), 200

    except ValueError as error:
        return jsonify({
            "success": False,
            "error": str(error),
        }), 409

    except Exception:
        app.logger.exception("Driver ride offer cancellation failed")

        return jsonify({
            "success": False,
            "error": "Unable to cancel this ride offer right now.",
        }), 500




    # =========================================
# COST-SHARING AND SIMULATED PAYMENT API
# =========================================

def _positive_integer(value):
    """Convert a valid positive integer or numeric string to int."""
    if isinstance(value, bool):
        return None

    if isinstance(value, int) and value > 0:
        return value

    if isinstance(value, str) and value.isdecimal():
        parsed = int(value)
        return parsed if parsed > 0 else None

    return None


def _serialize_payment_record(payment):
    """Convert a database payment record into JSON-safe values."""

    def serialise_value(value):
        if value is None or isinstance(value, (str, int, float, bool)):
            return value

        if hasattr(value, "isoformat"):
            return value.isoformat()

        # PyMySQL may return a MySQL TIME field as timedelta.
        return str(value)

    return {
        "id": payment["id"],
        "ride_offer_id": payment["ride_offer_id"],
        "ride_request_id": payment["ride_request_id"],
        "passenger_count": payment["passenger_count"],
        "estimated_total_cost": str(payment["estimated_total_cost"]),
        "gross_passenger_share": str(payment["gross_passenger_share"]),
        "service_fee_amount": str(payment["service_fee_amount"]),
        "driver_net_amount": str(payment["driver_net_amount"]),
        "currency": payment.get("currency") or "GBP",
        "payment_status": payment.get("payment_status"),
        "passenger_name": payment.get("passenger_name"),
        "driver_name": payment.get("driver_name"),
        "origin_address": payment.get("origin_address"),
        "destination_address": payment.get("destination_address"),
        "travel_date": serialise_value(payment.get("travel_date")),
        "departure_time": serialise_value(payment.get("departure_time")),
        "created_at": serialise_value(payment.get("created_at")),
        "updated_at": serialise_value(payment.get("updated_at")),
    }


@app.route(
    "/api/ride-offers/<int:offer_id>/cost-sharing",
    methods=["GET", "POST"],
)
def ride_offer_cost_sharing(offer_id):
    """
    Retrieve or prepare cost-sharing records for a driver's selected group.

    GET is read-only.
    POST recalculates the verified group and prepares simulated records.
    """

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    try:
        # Confirm that the offer belongs to this driver and is still open.
        offer = get_ride_offer_for_matching(
            offer_id=offer_id,
            driver_id=user["id"],
        )

        if offer is None:
            return jsonify({
                "error": "Ride offer not found or is no longer available.",
            }), 404

        # GET only retrieves records. It never creates payment records.
        if request.method == "GET":
            payments = get_ride_payments_for_offer(
                ride_offer_id=offer_id,
                driver_id=user["id"],
            )

            return jsonify({
                "success": True,
                "demo_only": True,
                "offer_id": offer_id,
                "payment_count": len(payments),
                "payments": [
                    _serialize_payment_record(payment)
                    for payment in payments
                ],
            }), 200

        if offer.get("estimated_total_cost") is None:
            return jsonify({
                "error": "This ride offer has no saved estimated journey cost.",
            }), 409

        # Re-run matching on the server. Never trust passenger IDs or
        # selected request IDs submitted by the browser.
        matching_results = find_matching_results_for_offer(
            offer_id=offer_id,
            driver_id=user["id"],
            verify_road_routes=True,
        )

        selected_group = matching_results.get("selected_group")
        matches = matching_results.get("matches") or []

        if (
            not isinstance(selected_group, dict)
            or selected_group.get("status") != "selected_group"
        ):
            return jsonify({
                "error": (
                    matching_results.get("group_optimisation_message")
                    or "No road-verified passenger group is available."
                ),
                "group_optimisation_status": matching_results.get(
                    "group_optimisation_status"
                ),
                "demo_only": True,
            }), 409

        raw_request_ids = selected_group.get("request_ids")

        if not isinstance(raw_request_ids, list) or not raw_request_ids:
            return jsonify({
                "error": "The selected group contains no valid passenger requests.",
            }), 409

        request_ids = [
            _positive_integer(request_id)
            for request_id in raw_request_ids
        ]

        if any(request_id is None for request_id in request_ids):
            return jsonify({
                "error": "The selected group contains an invalid request ID.",
            }), 409

        if len(set(request_ids)) != len(request_ids):
            return jsonify({
                "error": "The selected group contains duplicate requests.",
            }), 409

        total_passenger_count = _positive_integer(
            selected_group.get("passenger_count")
        )
        available_seats = _positive_integer(
            offer.get("available_seats")
        )

        if total_passenger_count is None or available_seats is None:
            return jsonify({
                "error": "The selected passenger group or available seat count is invalid.",
            }), 409

        if total_passenger_count > available_seats:
            return jsonify({
                "error": "The selected group exceeds the driver's available seats.",
            }), 409

        matches_by_request = {
            str(match.get("request_id")): match
            for match in matches
            if isinstance(match, dict)
            and match.get("request_id") is not None
        }

        selected_matches = []
        passenger_seat_total = 0

        for request_id in request_ids:
            match = matches_by_request.get(str(request_id))

            if match is None:
                return jsonify({
                    "error": (
                        "A selected passenger request is missing from the "
                        "matching results. Refresh and try again."
                    ),
                }), 409

            if match.get("road_route_status") != "accepted":
                return jsonify({
                    "error": (
                        "Cost sharing is only available for passengers "
                        "whose road routes have been verified."
                    ),
                }), 409

            passenger_id = _positive_integer(
                match.get("passenger_id")
            )
            passenger_count = _positive_integer(
                match.get("passenger_count")
            )

            if passenger_id is None or passenger_count is None:
                return jsonify({
                    "error": (
                        "A selected passenger is missing valid account "
                        "or passenger-count information."
                    ),
                }), 409

            passenger_seat_total += passenger_count

            selected_matches.append({
                "request_id": request_id,
                "passenger_id": passenger_id,
                "passenger_count": passenger_count,
            })

        if passenger_seat_total != total_passenger_count:
            return jsonify({
                "error": (
                    "The selected group's passenger count does not match "
                    "its ride requests. Refresh and try again."
                ),
            }), 409

        # Create one idempotent payment record per selected ride request.
        # The database function independently checks the saved offer cost.
        for selected in selected_matches:
            create_ride_payment(
                ride_offer_id=offer_id,
                ride_request_id=selected["request_id"],
                driver_id=user["id"],
                passenger_id=selected["passenger_id"],
                passenger_count=selected["passenger_count"],
                estimated_total_cost=offer["estimated_total_cost"],
                total_passenger_count=total_passenger_count,
                currency=offer.get("currency") or "GBP",
            )

        saved_payments = get_ride_payments_for_offer(
            ride_offer_id=offer_id,
            driver_id=user["id"],
        )

        selected_request_ids = set(request_ids)

        current_group_payments = [
            payment
            for payment in saved_payments
            if payment.get("ride_request_id") in selected_request_ids
        ]

        return jsonify({
            "success": True,
            "demo_only": True,
            "offer_id": offer_id,
            "estimated_total_cost": str(offer["estimated_total_cost"]),
            "currency": offer.get("currency") or "GBP",
            "service_fee_rate": "0.05",
            "group_size": len(request_ids),
            "group_passenger_count": total_passenger_count,
            "payment_count": len(current_group_payments),
            "payments": [
                _serialize_payment_record(payment)
                for payment in current_group_payments
            ],
            "message": (
                "Cost-sharing records have been prepared for the selected, "
                "road-verified passenger group. No real payment has been taken."
            ),
        }), 200

    except ValueError as error:
        return jsonify({
            "error": str(error),
            "demo_only": True,
        }), 409

    except Exception:
        app.logger.exception(
            "Ride offer cost-sharing preparation failed"
        )

        return jsonify({
            "error": "Unable to prepare cost-sharing records right now.",
            "demo_only": True,
        }), 500


@app.route("/api/my-ride-payments", methods=["GET"])
def my_ride_payments():
    """Return simulated payment records belonging to the signed-in user."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    try:
        payments = get_user_ride_payments(user["id"])

        return jsonify({
            "success": True,
            "demo_only": True,
            "payment_count": len(payments),
            "payments": [
                _serialize_payment_record(payment)
                for payment in payments
            ],
        }), 200

    except Exception:
        app.logger.exception(
            "Passenger ride-payment retrieval failed"
        )

        return jsonify({
            "error": "Unable to retrieve your cost-sharing records right now.",
            "demo_only": True,
        }), 500


@app.route("/api/my-driver-ride-payments", methods=["GET"])
def my_driver_ride_payments():
    """Return cost-sharing contributions linked to the signed-in driver's offers."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    try:
        payments = get_driver_ride_payments(driver_id=user["id"])
        adjustments = get_driver_ride_cost_adjustments(driver_id=user["id"])

        return jsonify({
            "success": True,
            "demo_only": True,
            "payment_count": len(payments),
            "payments": [
                _serialize_payment_record(payment)
                for payment in payments
            ],
            "adjustment_count": len(adjustments),
            "adjustments": [
                _serialize_adjustment_record(adjustment)
                for adjustment in adjustments
            ],
        }), 200

    except Exception:
        app.logger.exception("Driver cost-sharing retrieval failed")

        return jsonify({
            "success": False,
            "error": "Unable to retrieve your driver cost-sharing records right now.",
            "demo_only": True,
        }), 500


@app.route(
    "/api/ride-payments/<int:payment_id>/demo-status",
    methods=["POST"],
)
def update_demo_ride_payment_status(payment_id):
    """Update a passenger-owned simulated payment status."""

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "error": "A JSON request body is required.",
        }), 400

    new_status = data.get("payment_status")

    if (
    not isinstance(new_status, str)
    or new_status not in {"paid_demo", "failed_demo"}
    ):
        return jsonify({
            "error": "Choose paid_demo or failed_demo.",
            "demo_only": True,
        }), 400

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    try:
        # Only allow the passenger who owns the record to update it.
        owned_payments = get_user_ride_payments(user["id"])

        existing = next(
            (
                payment
                for payment in owned_payments
                if payment.get("id") == payment_id
            ),
            None,
        )

        if existing is None:
            return jsonify({
                "error": "Payment record not found for this passenger.",
                "demo_only": True,
            }), 404

        if existing.get("payment_status") == "paid_demo":
            return jsonify({
                "error": "This simulated payment has already been marked as paid.",
                "payment_status": "paid_demo",
                "demo_only": True,
            }), 409

        payment = set_demo_payment_status(
            payment_id=payment_id,
            passenger_id=user["id"],
            payment_status=new_status,
        )

        return jsonify({
            "success": True,
            "demo_only": True,
            "payment": _serialize_payment_record(payment),
            "message": (
                "Simulated payment status updated. "
                "No real money was transferred."
            ),
        }), 200

    except ValueError as error:
        return jsonify({
            "error": str(error),
            "demo_only": True,
        }), 404

    except Exception:
        app.logger.exception(
            "Simulated ride-payment status update failed"
        )

        return jsonify({
            "error": "Unable to update the simulated payment status right now.",
            "demo_only": True,
        }), 500



# ==========================================================
# UNEXPECTED TRIP COST ADJUSTMENT API
# ==========================================================

ADJUSTMENT_INCIDENT_TYPES = {
    "traffic",
    "accident",
    "road_closure",
    "vehicle_issue",
    "other",
}


def _serialize_adjustment_record(record):
    """Convert adjustment records and nested passengers to JSON."""

    def serialize(value):
        if isinstance(value, dict):
            return {
                key: serialize(item)
                for key, item in value.items()
            }

        if isinstance(value, (list, tuple)):
            return [
                serialize(item)
                for item in value
            ]

        if value is None or isinstance(
            value,
            (str, int, float, bool),
        ):
            return value

        if isinstance(value, Decimal):
            return str(value)

        if hasattr(value, "isoformat"):
            return value.isoformat()

        # Supports MySQL TIME values returned as timedelta.
        return str(value)

    return serialize(record)


def validate_adjustment_payload(data):
    """Validate a driver-submitted unexpected-cost adjustment."""

    if not isinstance(data, dict):
        return None, "A JSON request body is required."

    incident_type = data.get("incident_type")
    description = data.get("description")
    raw_cost = data.get("additional_total_cost")

    if (
        not isinstance(incident_type, str)
        or incident_type not in ADJUSTMENT_INCIDENT_TYPES
    ):
        return None, "Choose a valid incident type."

    if not isinstance(description, str):
        return None, "An incident explanation is required."

    description = description.strip()

    if not description:
        return None, "An incident explanation is required."

    if len(description) > 500:
        return None, "The explanation must be 500 characters or fewer."

    if (
        isinstance(raw_cost, bool)
        or not isinstance(raw_cost, (str, int, float, Decimal))
    ):
        return None, "Enter a valid additional trip cost."

    try:
        additional_cost = Decimal(str(raw_cost))

    except (InvalidOperation, TypeError, ValueError):
        return None, "Enter a valid additional trip cost."

    if (
        not additional_cost.is_finite()
        or additional_cost <= Decimal("0")
        or additional_cost > Decimal("99999999.99")
    ):
        return None, (
            "Additional trip cost must be greater than zero "
            "and within the supported limit."
        )

    return {
        "incident_type": incident_type,
        "description": description,
        "additional_total_cost": additional_cost,
    }, None


@app.route(
    "/api/ride-offers/<int:offer_id>/cost-adjustments",
    methods=["GET", "POST"],
)
def ride_offer_cost_adjustments(offer_id):
    """
    Retrieve or create unexpected-trip adjustments.

    Only the authenticated driver who owns the offer can
    retrieve or create its adjustment history.
    """

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    try:
        # GET only retrieves existing adjustment history.
        if request.method == "GET":

            adjustments = get_ride_cost_adjustments_for_offer(
                ride_offer_id=offer_id,
                driver_id=user["id"],
            )

            return jsonify({
                "success": True,
                "demo_only": True,
                "offer_id": offer_id,
                "adjustment_count": len(adjustments),
                "adjustments": [
                    _serialize_adjustment_record(adjustment)
                    for adjustment in adjustments
                ],
            }), 200

        # Confirm that this open offer belongs to the signed-in driver.
        offer = get_ride_offer_for_matching(
            offer_id=offer_id,
            driver_id=user["id"],
        )

        if offer is None:
            return jsonify({
                "success": False,
                "error": (
                    "Ride offer not found or is no longer available."
                ),
                "demo_only": True,
            }), 404

        # Validate the submitted incident and additional cost.
        data = request.get_json(silent=True)

        payload, validation_error = validate_adjustment_payload(data)

        if validation_error:
            return jsonify({
                "success": False,
                "error": validation_error,
                "demo_only": True,
            }), 400

        # Re-run matching on the server.
        # Never trust passenger IDs or request IDs from the browser.
        matching_results = find_matching_results_for_offer(
            offer_id=offer_id,
            driver_id=user["id"],
            verify_road_routes=True,
        )

        selected_group = matching_results.get("selected_group")
        matches = matching_results.get("matches") or []

        if (
            not isinstance(selected_group, dict)
            or selected_group.get("status") != "selected_group"
        ):
            return jsonify({
                "success": False,
                "error": (
                    matching_results.get("group_optimisation_message")
                    or "No road-verified passenger group is available."
                ),
                "group_optimisation_status": matching_results.get(
                    "group_optimisation_status"
                ),
                "demo_only": True,
            }), 409

        # Extract and validate the selected group's request IDs.
        raw_request_ids = selected_group.get("request_ids")

        if not isinstance(raw_request_ids, list) or not raw_request_ids:
            return jsonify({
                "success": False,
                "error": (
                    "The selected group contains no valid passenger requests."
                ),
                "demo_only": True,
            }), 409

        request_ids = [
            _positive_integer(request_id)
            for request_id in raw_request_ids
        ]

        if any(request_id is None for request_id in request_ids):
            return jsonify({
                "success": False,
                "error": (
                    "The selected group contains an invalid request ID."
                ),
                "demo_only": True,
            }), 409

        if len(set(request_ids)) != len(request_ids):
            return jsonify({
                "success": False,
                "error": (
                    "The selected group contains duplicate requests."
                ),
                "demo_only": True,
            }), 409

        # Validate the selected passenger count and available seats.
        selected_group_passenger_count = _positive_integer(
            selected_group.get("passenger_count")
        )

        available_seats = _positive_integer(
            offer.get("available_seats")
        )

        if (
            selected_group_passenger_count is None
            or available_seats is None
        ):
            return jsonify({
                "success": False,
                "error": (
                    "The selected passenger group or available seat count "
                    "is invalid."
                ),
                "demo_only": True,
            }), 409

        if selected_group_passenger_count > available_seats:
            return jsonify({
                "success": False,
                "error": (
                    "The selected group exceeds the driver's available seats."
                ),
                "demo_only": True,
            }), 409

        # Index the freshly verified matches by ride request ID.
        matches_by_request = {
            str(match.get("request_id")): match
            for match in matches
            if isinstance(match, dict)
            and match.get("request_id") is not None
        }

        selected_passengers = []
        passenger_seat_total = 0

        # Build the passenger list exclusively from server-side matches.
        for request_id in request_ids:

            match = matches_by_request.get(str(request_id))

            if match is None:
                return jsonify({
                    "success": False,
                    "error": (
                        "A selected passenger request is missing from the "
                        "matching results. Refresh and try again."
                    ),
                    "demo_only": True,
                }), 409

            if match.get("road_route_status") != "accepted":
                return jsonify({
                    "success": False,
                    "error": (
                        "Adjustments are only available for passengers "
                        "whose road routes have been verified."
                    ),
                    "demo_only": True,
                }), 409

            passenger_id = _positive_integer(
                match.get("passenger_id")
            )

            passenger_count = _positive_integer(
                match.get("passenger_count")
            )

            if passenger_id is None or passenger_count is None:
                return jsonify({
                    "success": False,
                    "error": (
                        "A selected passenger is missing valid account "
                        "or passenger-count information."
                    ),
                    "demo_only": True,
                }), 409

            passenger_seat_total += passenger_count

            selected_passengers.append({
                "request_id": request_id,
                "passenger_id": passenger_id,
                "passenger_count": passenger_count,
                "road_route_status": "accepted",
            })

        # Confirm the group seat count matches the individual requests.
        if passenger_seat_total != selected_group_passenger_count:
            return jsonify({
                "success": False,
                "error": (
                    "The selected group's passenger count does not match "
                    "its ride requests. Refresh and try again."
                ),
                "demo_only": True,
            }), 409

        # Create the adjustment using the server-verified passenger group.
        adjustment = create_ride_cost_adjustment(
            ride_offer_id=offer_id,
            driver_id=user["id"],
            additional_total_cost=payload["additional_total_cost"],
            incident_type=payload["incident_type"],
            description=payload["description"],
            selected_passengers=selected_passengers,
            selected_group_passenger_count=(
                selected_group_passenger_count
            ),
        )

        return jsonify({
            "success": True,
            "demo_only": True,
            "adjustment": _serialize_adjustment_record(adjustment),
            "message": (
                "Unexpected-trip cost adjustment recorded successfully. "
                "Passenger contributions have been calculated. "
                "No real payment has been taken."
            ),
        }), 201

    except ValueError as error:
        return jsonify({
            "success": False,
            "error": str(error),
            "demo_only": True,
        }), 409

    except Exception:
        app.logger.exception(
            "Unexpected-trip cost adjustment operation failed"
        )

        return jsonify({
            "success": False,
            "error": (
                "Unable to process the trip cost adjustment right now."
            ),
            "demo_only": True,
        }), 500


@app.route(
    "/api/my-ride-cost-adjustments",
    methods=["GET"],
)
def my_ride_cost_adjustments():
    """Retrieve unexpected-trip adjustments belonging to the passenger."""

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    try:
        adjustments = get_user_ride_cost_adjustments(
            passenger_id=user["id"],
        )

        return jsonify({
            "success": True,
            "demo_only": True,
            "adjustment_count": len(adjustments),
            "adjustments": [
                _serialize_adjustment_record(adjustment)
                for adjustment in adjustments
            ],
        }), 200

    except Exception:
        app.logger.exception(
            "Passenger cost-adjustment retrieval failed"
        )

        return jsonify({
            "success": False,
            "error": (
                "Unable to retrieve your trip cost adjustments."
            ),
            "demo_only": True,
        }), 500


@app.route(
    "/api/ride-cost-adjustments/<int:adjustment_payment_id>/demo-status",
    methods=["POST"],
)
def update_demo_adjustment_payment_status(adjustment_payment_id):
    """
    Update a passenger-owned simulated adjustment payment status.

    Only the passenger who owns the adjustment can update it.
    A paid adjustment cannot be changed again.
    """

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "error": "A JSON request body is required.",
            "demo_only": True,
        }), 400

    new_status = data.get("payment_status")

    if (
        not isinstance(new_status, str)
        or new_status not in {"paid_demo", "failed_demo"}
    ):
        return jsonify({
            "success": False,
            "error": "Choose paid_demo or failed_demo.",
            "demo_only": True,
        }), 400

    user, error_response = get_current_active_user()

    if error_response is not None:
        return error_response

    try:
        # Confirm that this adjustment belongs to the signed-in passenger.
        owned_adjustments = get_user_ride_cost_adjustments(
            passenger_id=user["id"],
        )

        existing = next(
            (
                adjustment
                for adjustment in owned_adjustments
                if adjustment.get("adjustment_payment_id")
                == adjustment_payment_id
            ),
            None,
        )

        if existing is None:
            return jsonify({
                "success": False,
                "error": (
                    "Adjustment payment not found for this passenger."
                ),
                "demo_only": True,
            }), 404

        if existing.get("payment_status") == "paid_demo":
            return jsonify({
                "success": False,
                "error": (
                    "This adjustment has already been marked as paid."
                ),
                "payment_status": "paid_demo",
                "demo_only": True,
            }), 409

        payment = set_demo_adjustment_payment_status(
            adjustment_payment_id=adjustment_payment_id,
            passenger_id=user["id"],
            payment_status=new_status,
        )

        return jsonify({
            "success": True,
            "demo_only": True,
            "payment": _serialize_adjustment_record(payment),
            "message": (
                "Simulated adjustment payment status updated. "
                "No real money was transferred."
            ),
        }), 200

    except ValueError as error:
        return jsonify({
            "success": False,
            "error": str(error),
            "demo_only": True,
        }), 409

    except Exception:
        app.logger.exception(
            "Unexpected-trip simulated payment update failed"
        )

        return jsonify({
            "success": False,
            "error": (
                "Unable to update the simulated adjustment payment."
            ),
            "demo_only": True,
        }), 500

    # =========================================
# APPLICATION ENTRY POINT
# =========================================



# Driver availability, live trips, reviews, safety and rewards

def _json_user():
    user, error = get_current_active_user()
    return user, error


@app.route("/api/driver/availability", methods=["GET", "POST"])
def driver_availability_api():
    user, error = _json_user()
    if error is not None:
        return error
    if user.get("driver_verification_status") != "demo_verified":
        return jsonify({"success": False, "error": "Complete driver verification first."}), 403
    try:
        if request.method == "GET":
            state = get_driver_availability(user["id"])
        else:
            data = request.get_json(silent=True) or {}
            value = data.get("is_available")
            if not isinstance(value, bool):
                return jsonify({"success": False, "error": "Choose online or offline."}), 400
            state = set_driver_availability(user["id"], value)
        return jsonify({"success": True, "is_available": bool(state["is_available"]),
                        "updated_at": _serialize_matching_value(state.get("updated_at"))}), 200
    except Exception:
        app.logger.exception("Driver availability update failed")
        return jsonify({"success": False, "error": "Unable to update availability."}), 500


@app.route("/api/my-driver-bookings", methods=["GET"])
def my_driver_active_bookings():
    user, error = _json_user()
    if error is not None:
        return error
    if user.get("driver_verification_status") != "demo_verified":
        return jsonify({"success": False, "error": "Driver verification is required."}), 403
    try:
        bookings = get_driver_confirmed_bookings(user["id"])
        return jsonify({"success": True, "bookings": [
            {key: _serialize_matching_value(value) for key, value in item.items()}
            for item in bookings
        ]}), 200
    except Exception:
        app.logger.exception("Driver active trips retrieval failed")
        return jsonify({"success": False, "error": "Unable to retrieve your active trips."}), 500


@app.route("/api/bookings/<int:booking_id>/start", methods=["POST"])
def start_booking_trip(booking_id):
    user, error = _json_user()
    if error is not None:
        return error
    if user.get("driver_verification_status") != "demo_verified":
        return jsonify({"success": False, "error": "Driver verification is required."}), 403
    try:
        booking = start_ride_booking(booking_id, user["id"])
        return jsonify({"success": True, "message": "Trip started. You can now share your live location.",
                        "booking": {key: _serialize_matching_value(value) for key, value in booking.items()}}), 200
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    except Exception:
        app.logger.exception("Trip start failed")
        return jsonify({"success": False, "error": "Unable to start this trip."}), 500


@app.route("/api/bookings/<int:booking_id>/complete", methods=["POST"])
def complete_booking_trip(booking_id):
    user, error = _json_user()
    if error is not None:
        return error
    if user.get("driver_verification_status") != "demo_verified":
        return jsonify({"success": False, "error": "Driver verification is required."}), 403
    try:
        booking = complete_ride_booking(booking_id, user["id"])
        return jsonify({"success": True, "message": "Trip completed. SmartPoints have been awarded to both participants.",
                        "booking": {key: _serialize_matching_value(value) for key, value in booking.items()}}), 200
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    except Exception:
        app.logger.exception("Trip completion failed")
        return jsonify({"success": False, "error": "Unable to complete this trip."}), 500


@app.route("/api/bookings/<int:booking_id>/live-location", methods=["GET", "POST"])
def booking_live_location(booking_id):
    user, error = _json_user()
    if error is not None:
        return error

    try:
        if request.method == "POST":
            if user.get("driver_verification_status") != "demo_verified":
                return jsonify({
                    "success": False,
                    "error": "Only the verified driver can share trip location."
                }), 403

            data = request.get_json(silent=True) or {}

            location = save_driver_live_location(
                booking_id,
                user["id"],
                data.get("latitude"),
                data.get("longitude"),
                data.get("accuracy_metres"),
            )

            return jsonify({
                "success": True,
                "location": location
            }), 200

        location = get_booking_live_location(booking_id, user["id"])

        if location is None:
            return jsonify({
                "success": True,
                "location": None,
                "message": "Waiting for the driver to share their live location."
            }), 200

        return jsonify({
            "success": True,
            "location": {
                key: _serialize_matching_value(value)
                for key, value in location.items()
            }
        }), 200

    except ValueError as exc:
        return jsonify({
            "success": False,
            "error": str(exc)
        }), 409

    except Exception:
        app.logger.exception("Live location operation failed")

        return jsonify({
            "success": False,
            "error": "Unable to retrieve or update live location."
        }), 500


@app.route("/api/bookings/<int:booking_id>/live-location/stop", methods=["POST"])
def stop_booking_location(booking_id):
    user, error = _json_user()
    if error is not None:
        return error
    try:
        stop_driver_live_location(booking_id, user["id"])
        return jsonify({"success": True, "message": "Live location sharing stopped."}), 200
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    except Exception:
        app.logger.exception("Stopping live location failed")
        return jsonify({"success": False, "error": "Unable to stop location sharing."}), 500


@app.route("/api/bookings/<int:booking_id>/reviews", methods=["POST"])
def submit_booking_review(booking_id):
    user, error = _json_user()
    if error is not None:
        return error
    data = request.get_json(silent=True) or {}
    rating = data.get("rating")
    comment = data.get("comment", "")
    try:
        review = create_ride_review(booking_id, user["id"], rating, comment)
        return jsonify({"success": True, "message": "Thanks for reviewing your journey.", "review": review}), 201
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    except Exception:
        app.logger.exception("Review submission failed")
        return jsonify({"success": False, "error": "Unable to submit your review."}), 500


@app.route("/api/my-reviews", methods=["GET"])
def my_received_reviews():
    user, error = _json_user()
    if error is not None:
        return error
    try:
        reviews = get_user_received_reviews(user["id"])
        summary = get_user_review_summary(user["id"])
        return jsonify({"success": True,
                        "review_count": int(summary.get("review_count") or 0),
                        "average_rating": (float(summary["average_rating"]) if summary.get("average_rating") is not None else None),
                        "reviews": [{key: _serialize_matching_value(value) for key, value in item.items()} for item in reviews]}), 200
    except Exception:
        app.logger.exception("Review retrieval failed")
        return jsonify({"success": False, "error": "Unable to retrieve reviews."}), 500


@app.route("/api/bookings/<int:booking_id>/safety-reports", methods=["POST"])
def submit_safety_report(booking_id):
    user, error = _json_user()
    if error is not None:
        return error
    data = request.get_json(silent=True) or {}
    try:
        report = create_safety_report(booking_id, user["id"], data.get("category"), data.get("description", ""))
        return jsonify({"success": True, "message": "Your report has been recorded for review.", "report": report,
                        "emergency_note": "For immediate danger in the UK, call 999 or 112."}), 201
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 409
    except Exception:
        app.logger.exception("Safety report submission failed")
        return jsonify({"success": False, "error": "Unable to submit your safety report."}), 500


@app.route("/api/my-smartpoints", methods=["GET"])
def my_smartpoints():
    user, error = _json_user()
    if error is not None:
        return error
    try:
        data = get_user_smartpoints(user["id"])
        return jsonify({"success": True, "balance": data["balance"],
                        "transactions": [{key: _serialize_matching_value(value) for key, value in item.items()} for item in data["transactions"]]}), 200
    except Exception:
        app.logger.exception("SmartPoints retrieval failed")
        return jsonify({"success": False, "error": "Unable to retrieve SmartPoints."}), 500


@app.route("/api/my-notifications", methods=["GET"])
def my_notifications():
    user, error = _json_user()
    if error is not None:
        return error
    try:
        items = get_user_notifications(user["id"])
        return jsonify({"success": True, "notifications": [
            {key: _serialize_matching_value(value) for key, value in item.items()} for item in items
        ]}), 200
    except Exception:
        app.logger.exception("Notification retrieval failed")
        return jsonify({"success": False, "error": "Unable to retrieve notifications."}), 500


@app.route("/api/notifications/<int:notification_id>/read", methods=["POST"])
def mark_notification_read(notification_id):
    user, error = _json_user()
    if error is not None:
        return error
    try:
        changed = mark_user_notification_read(notification_id, user["id"])
        return jsonify({"success": True, "updated": bool(changed)}), 200
    except Exception:
        app.logger.exception("Notification update failed")
        return jsonify({"success": False, "error": "Unable to update notification."}), 500


if __name__ == "__main__":
    app.run(debug=True)