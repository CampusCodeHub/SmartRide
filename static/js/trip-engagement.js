(() => {
    "use strict";

    const api = async (path, method = "GET", body = null) => {
        if (!window.Clerk) throw new Error("Sign-in is unavailable. Refresh and sign in again.");
        await window.Clerk.load();
        if (!window.Clerk.session) throw new Error("Please sign in to continue.");

        const token = await window.Clerk.session.getToken();
        if (!token) throw new Error("Your session could not be verified.");

        const options = {
            method,
            credentials: "same-origin",
            headers: {
                Authorization: `Bearer ${token}`,
                Accept: "application/json"
            }
        };

        if (body !== null) {
            options.headers["Content-Type"] = "application/json";
            options.body = JSON.stringify(body);
        }

        const response = await fetch(path, options);
        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(data.error || "SmartRide could not complete that action.");
        }

        return data;
    };

    const node = (tag, className, text) => {
        const item = document.createElement(tag);

        if (className) item.className = className;
        if (text !== undefined && text !== null) {
            item.textContent = String(text);
        }

        return item;
    };

    const button = (label, style, onClick) => {
        const item = node("button", style, label);
        item.type = "button";
        item.addEventListener("click", onClick);
        return item;
    };

    const dateLabel = value => {
        if (!value) return "Date unavailable";

        const parsed = new Date(`${String(value).slice(0, 10)}T00:00:00`);

        return Number.isNaN(parsed.getTime())
            ? String(value)
            : new Intl.DateTimeFormat("en-GB", {
                day: "numeric",
                month: "short",
                year: "numeric"
            }).format(parsed);
    };

    const timeLabel = value => {
        if (!value) return "Time unavailable";

        const found = String(value).match(/(\d{1,2}):(\d{2})/);

        return found
            ? `${found[1].padStart(2, "0")}:${found[2]}`
            : String(value);
    };

    const formatStamp = value => {
        if (!value) return "Not available";

        const parsed = new Date(value);

        return Number.isNaN(parsed.getTime())
            ? String(value)
            : parsed.toLocaleString("en-GB");
    };

    const watches = new Map();

    const MAX_SHARE_ACCURACY_METRES = 1000;

    let liveMap = null;
    let liveMarker = null;
    let driverMap = null;
    let driverMarker = null;
    let livePoll = null;
    let trackingBooking = null;

    async function initDriverAvailability() {
        const toggle = document.getElementById("driver-availability-toggle");
        const label = document.getElementById("driver-availability-label");
        const message = document.getElementById("driver-availability-message");

        if (!toggle) return;

        let heartbeat = null;

        const startHeartbeat = () => {
            if (heartbeat) window.clearInterval(heartbeat);

            heartbeat = window.setInterval(async () => {
                if (!toggle.checked) return;

                try {
                    await api("/api/driver/availability", "POST", {
                        is_available: true
                    });
                } catch (error) {
                    message.textContent = error.message;
                }
            }, 120000);
        };

        const stopHeartbeat = () => {
            if (heartbeat) window.clearInterval(heartbeat);
            heartbeat = null;
        };

        try {
            const data = await api("/api/driver/availability");

            toggle.checked = Boolean(data.is_available);
            label.textContent = data.is_available ? "Available" : "Offline";

            if (toggle.checked) startHeartbeat();
        } catch (error) {
            message.textContent = error.message;
        }

        toggle.addEventListener("change", async () => {
            toggle.disabled = true;

            try {
                const data = await api("/api/driver/availability", "POST", {
                    is_available: toggle.checked
                });

                toggle.checked = Boolean(data.is_available);
                label.textContent = data.is_available ? "Available" : "Offline";

                message.textContent = data.is_available
                    ? "You're marked as available for new booking requests. Keep this page open to stay active."
                    : "You're offline and won't be shown as currently available.";

                if (data.is_available) {
                    startHeartbeat();
                } else {
                    stopHeartbeat();
                }
            } catch (error) {
                toggle.checked = !toggle.checked;
                message.textContent = error.message;
            } finally {
                toggle.disabled = false;
            }
        });
    }

    function updateDriverLocationMap(position, messageElement) {
        const mapElement = document.getElementById("driver-live-map");
        const status = document.getElementById("driver-live-location-status");

        if (!mapElement || !window.L) {
            if (status) {
                status.textContent = "Your location is being shared. The map is not available in this browser.";
            }
            return;
        }

        mapElement.hidden = false;

        const point = [
            position.coords.latitude,
            position.coords.longitude
        ];

        if (!driverMap) {
            driverMap = L.map(mapElement).setView(point, 15);

            L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
                maxZoom: 19,
                attribution: "© OpenStreetMap contributors"
            }).addTo(driverMap);
        }

        if (!driverMarker) {
            driverMarker = L.marker(point)
                .addTo(driverMap)
                .bindPopup("Your current location")
                .openPopup();
        } else {
            driverMarker.setLatLng(point);
        }

        driverMap.setView(point, Math.max(driverMap.getZoom(), 15));

        window.setTimeout(() => {
            if (driverMap) driverMap.invalidateSize();
        }, 100);

        const text = `Your location is updating. Accuracy: approximately ${Math.round(position.coords.accuracy)} metres.`;

        if (status) status.textContent = text;
        if (messageElement) messageElement.textContent = text;
    }

    function startLocationWatch(bookingId, messageElement) {
        if (!navigator.geolocation) {
            messageElement.textContent = "This browser does not support location sharing.";
            return;
        }

        if (watches.has(bookingId)) {
            messageElement.textContent = "Live location is already being shared from this device.";
            return;
        }

        messageElement.textContent = "Waiting for location permission and GPS...";

        const watchId = navigator.geolocation.watchPosition(
            async position => {
                const accuracy = Number(position.coords.accuracy);

                if (
                    !Number.isFinite(accuracy) ||
                    accuracy > MAX_SHARE_ACCURACY_METRES
                ) {
                    const accuracyLabel = Number.isFinite(accuracy)
                        ? `approximately ${Math.round(accuracy / 1000)} km`
                        : "unknown";

                    const warning = `Your browser reported a very approximate location (${accuracyLabel}). SmartRide has not shared it. Keep location services enabled and wait for a more accurate reading.`;

                    const pageStatus = document.getElementById(
                        "driver-live-location-status"
                    );

                    if (pageStatus) pageStatus.textContent = warning;
                    if (messageElement) messageElement.textContent = warning;

                    return;
                }

                updateDriverLocationMap(position, messageElement);

                try {
                    await api(`/api/bookings/${bookingId}/live-location`, "POST", {
                        latitude: position.coords.latitude,
                        longitude: position.coords.longitude,
                        accuracy_metres: accuracy
                    });

                    messageElement.textContent =
                        `Location shared. Accuracy: about ${Math.round(accuracy)} metres. Updated ${new Date().toLocaleTimeString("en-GB")}.`;
                } catch (error) {
                    messageElement.textContent = error.message;
                }
            },
            error => {
                const reasons = {
                    1: "Location permission was denied. Allow location access in your browser to share your position.",
                    2: "Your current location is unavailable. Move to an area with a clearer GPS signal and try again.",
                    3: "Location lookup timed out. Try sharing again."
                };

                messageElement.textContent =
                    reasons[error.code] || "Unable to read your current location.";

                if (watches.has(bookingId)) {
                    navigator.geolocation.clearWatch(watches.get(bookingId));
                    watches.delete(bookingId);
                }
            },
            {
                enableHighAccuracy: true,
                maximumAge: 5000,
                timeout: 15000
            }
        );

        watches.set(bookingId, watchId);

        messageElement.textContent =
            "Location sharing is on while this page stays open. You can stop it at any time.";
    }

    async function stopLocationWatch(bookingId, messageElement) {
        if (watches.has(bookingId) && navigator.geolocation) {
            navigator.geolocation.clearWatch(watches.get(bookingId));
            watches.delete(bookingId);
        }

        try {
            await api(`/api/bookings/${bookingId}/live-location/stop`, "POST", {});

            if (messageElement) {
                messageElement.textContent = "Live location sharing stopped.";
            }
        } catch (error) {
            if (messageElement) {
                messageElement.textContent = error.message;
            }
        }
    }

    async function sendReview(bookingId, otherParty) {
        const rawRating = window.prompt(
            `Rate your ${otherParty} from 1 to 5 stars:`
        );

        if (rawRating === null) return;

        const rating = Number(rawRating.trim());

        if (!Number.isInteger(rating) || rating < 1 || rating > 5) {
            window.alert("Please enter a whole number from 1 to 5.");
            return;
        }

        const comment = window.prompt("Add a short comment (optional):") || "";

        try {
            const result = await api(`/api/bookings/${bookingId}/reviews`, "POST", {
                rating,
                comment
            });

            window.alert(result.message || "Thanks for your feedback.");
            loadReceivedReviews();
        } catch (error) {
            window.alert(error.message);
        }
    }

    async function sendSafetyReport(bookingId) {
        const choice = window.prompt(
            "What is the concern about?\n1. Unsafe driving\n2. Harassment\n3. Route issue\n4. Conduct\n5. Other",
            "5"
        );

        if (choice === null) return;

        const categories = {
            "1": "unsafe_driving",
            "2": "harassment",
            "3": "route_issue",
            "4": "conduct",
            "5": "other"
        };

        const category = categories[choice.trim()];

        if (!category) {
            window.alert("Choose a number from 1 to 5.");
            return;
        }

        const description = window.prompt(
            "Tell us what happened. Please leave out details that are not needed for the report:"
        );

        if (description === null || !description.trim()) return;

        try {
            const data = await api(
                `/api/bookings/${bookingId}/safety-reports`,
                "POST",
                {
                    category,
                    description: description.trim()
                }
            );

            window.alert(`${data.message}\n${data.emergency_note}`);
        } catch (error) {
            window.alert(error.message);
        }
    }

    function createDriverTripCard(booking) {
        const card = node("article", "feature-trip-card");

        card.append(
            node(
                "h3",
                "",
                `Booking #${booking.id} · ${booking.status.replaceAll("_", " ")}`
            ),
            node(
                "p",
                "",
                `${booking.passenger_name || "Passenger"} · ${booking.passenger_university || "Student"}`
            ),
            node(
                "p",
                "",
                `${booking.driver_origin_address || "Start"} → ${booking.driver_destination_address || "Destination"}`
            ),
            node(
                "p",
                "feature-muted",
                `${dateLabel(booking.travel_date)} at ${timeLabel(booking.departure_time)} · ${booking.passenger_count} seat(s)`
            )
        );

        const actions = node("div", "feature-actions");
        const status = node("p", "feature-status", "");

        if (booking.status === "confirmed") {
            actions.appendChild(
                button("Start trip and share location", "primary", async () => {
                    try {
                        await api(`/api/bookings/${booking.id}/start`, "POST", {});

                        startLocationWatch(booking.id, status);
                        await loadDriverTrips();
                    } catch (error) {
                        status.textContent = error.message;
                    }
                })
            );
        } else if (booking.status === "in_progress") {
            actions.appendChild(
                button(
                    watches.has(booking.id)
                        ? "Location sharing active"
                        : "Share live location",
                    "primary",
                    () => startLocationWatch(booking.id, status)
                )
            );

            actions.appendChild(
                button("Stop sharing", "danger", () => {
                    stopLocationWatch(booking.id, status);
                })
            );

            actions.appendChild(
                button("Complete trip", "secondary", async () => {
                    if (!window.confirm(
                        "Mark this trip as completed? Both participants will receive 10 SmartPoints."
                    )) {
                        return;
                    }

                    await stopLocationWatch(booking.id, status);

                    try {
                        const result = await api(
                            `/api/bookings/${booking.id}/complete`,
                            "POST",
                            {}
                        );

                        status.textContent = result.message;

                        await loadDriverTrips();
                        loadSmartPoints();
                        loadNotifications();
                    } catch (error) {
                        status.textContent = error.message;
                    }
                })
            );
        } else if (booking.status === "completed") {
            actions.appendChild(
                button("Review passenger", "secondary", () => {
                    sendReview(booking.id, "passenger");
                })
            );
        }

        if (booking.status !== "cancelled") {
            actions.appendChild(
                button("Report a safety concern", "danger", () => {
                    sendSafetyReport(booking.id);
                })
            );
        }

        card.append(actions, status);

        return card;
    }

    async function loadDriverTrips() {
        const list = document.getElementById("driver-confirmed-trip-list");

        if (!list) return;

        try {
            const data = await api("/api/my-driver-bookings");

            list.replaceChildren();

            if (!data.bookings.length) {
                list.appendChild(
                    node(
                        "div",
                        "dashboard-empty",
                        "No confirmed trips yet. Accepted bookings will appear here."
                    )
                );
                return;
            }

            data.bookings.forEach(booking => {
                list.appendChild(createDriverTripCard(booking));
            });
        } catch (error) {
            list.replaceChildren(
                node("div", "dashboard-empty", error.message)
            );
        }
    }

    function createPassengerTripCard(booking) {
        const card = node("article", "feature-trip-card");

        card.append(
            node(
                "h3",
                "",
                `Booking #${booking.id} · ${booking.status.replaceAll("_", " ")}`
            ),
            node(
                "p",
                "",
                `Driver: ${booking.driver_name || "SmartRide driver"}`
            ),
            node(
                "p",
                "",
                `${booking.driver_origin_address || "Start"} → ${booking.driver_destination_address || "Destination"}`
            ),
            node(
                "p",
                "feature-muted",
                `${dateLabel(booking.travel_date)} at ${timeLabel(booking.departure_time)}`
            )
        );

        const actions = node("div", "feature-actions");

        if (booking.status === "in_progress") {
            actions.appendChild(
                button("Track driver", "primary", () => {
                    startPassengerTracking(booking.id);
                })
            );
        }

        if (booking.status === "completed") {
            actions.appendChild(
                button("Review driver", "secondary", () => {
                    sendReview(booking.id, "driver");
                })
            );
        }

        if (["confirmed", "in_progress", "completed"].includes(booking.status)) {
            actions.appendChild(
                button("Report a safety concern", "danger", () => {
                    sendSafetyReport(booking.id);
                })
            );
        }

        card.appendChild(actions);

        return card;
    }

    async function loadPassengerTrips() {
        const list = document.getElementById("passenger-live-trip-list");

        if (!list) return;

        try {
            const data = await api("/api/my-bookings");

            const relevant = data.bookings.filter(item =>
                ["confirmed", "in_progress", "completed"].includes(item.status)
            );

            list.replaceChildren();

            if (!relevant.length) {
                list.appendChild(
                    node(
                        "div",
                        "dashboard-empty",
                        "Your confirmed journeys will appear here."
                    )
                );
                return;
            }

            relevant.forEach(booking => {
                list.appendChild(createPassengerTripCard(booking));
            });
        } catch (error) {
            list.replaceChildren(
                node("div", "dashboard-empty", error.message)
            );
        }
    }

    async function startPassengerTracking(bookingId) {
        const mapElement = document.getElementById("smart-ride-live-map");
        const status = document.getElementById("live-location-status");

        mapElement.hidden = false;
        trackingBooking = bookingId;

        if (!window.L) {
            status.textContent =
                "The map library could not load. Refresh the page to try again.";
            return;
        }

        if (!liveMap) {
            liveMap = L.map(mapElement).setView([55.9533, -3.1883], 13);

            L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
                maxZoom: 19,
                attribution: "© OpenStreetMap contributors"
            }).addTo(liveMap);
        }

        setTimeout(() => liveMap.invalidateSize(), 100);

        if (livePoll) {
            window.clearInterval(livePoll);
        }

        const update = async () => {
            try {
                const data = await api(
                    `/api/bookings/${bookingId}/live-location`
                );

                if (!data.location) {
                    if (liveMarker && liveMap) {
                        liveMap.removeLayer(liveMarker);
                        liveMarker = null;
                    }

                    status.textContent =
                        data.message ||
                        "Waiting for the driver to share their live location.";

                    return;
                }

                const lat = Number(data.location.latitude);
                const lon = Number(data.location.longitude);

                if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
                    throw new Error("The shared location is invalid.");
                }

                const position = [lat, lon];

                if (!liveMarker) {
                    liveMarker = L.marker(position)
                        .addTo(liveMap)
                        .bindPopup("Your driver")
                        .openPopup();
                } else {
                    liveMarker.setLatLng(position);
                }

                liveMap.setView(position, Math.max(liveMap.getZoom(), 15));

                status.textContent =
                    `Driver location updated ${formatStamp(data.location.updated_at)}. The map refreshes while you keep this page open.`;
            } catch (error) {
                status.textContent = error.message;
            }
        };

        await update();

        livePoll = window.setInterval(() => {
            if (trackingBooking === bookingId) {
                update();
            }
        }, 10000);
    }

    async function loadSmartPoints() {
        const balance = document.getElementById("smartpoints-balance");
        const history = document.getElementById("smartpoints-history");

        if (!balance || !history) return;

        try {
            const data = await api("/api/my-smartpoints");

            balance.textContent = `${data.balance} points`;
            history.replaceChildren();

            (data.transactions || []).slice(0, 5).forEach(item => {
                history.appendChild(
                    node(
                        "div",
                        "feature-list-item",
                        `+${item.points} points · ${item.reason.replaceAll("_", " ")} · ${formatStamp(item.created_at)}`
                    )
                );
            });

            if (!data.transactions.length) {
                history.appendChild(
                    node(
                        "p",
                        "feature-muted",
                        "Complete a confirmed trip to earn your first points."
                    )
                );
            }
        } catch (error) {
            balance.textContent = "Unavailable";

            history.replaceChildren(
                node("p", "feature-muted", error.message)
            );
        }
    }

    async function loadNotifications() {
        const list = document.getElementById("smart-notifications-list");

        if (!list) return;

        try {
            const data = await api("/api/my-notifications");

            list.replaceChildren();

            if (!data.notifications.length) {
                list.appendChild(
                    node("div", "dashboard-empty", "You're all caught up.")
                );
                return;
            }

            data.notifications.forEach(item => {
                const card = node("div", "feature-list-item");

                card.append(
                    node("strong", "", item.title),
                    node("p", "", item.message),
                    node("small", "feature-muted", formatStamp(item.created_at))
                );

                if (!item.read_at) {
                    card.appendChild(
                        button("Mark as read", "secondary", async () => {
                            try {
                                await api(
                                    `/api/notifications/${item.id}/read`,
                                    "POST",
                                    {}
                                );

                                loadNotifications();
                            } catch (error) {
                                card.appendChild(
                                    node("small", "feature-muted", error.message)
                                );
                            }
                        })
                    );
                }

                list.appendChild(card);
            });
        } catch (error) {
            list.replaceChildren(
                node("div", "dashboard-empty", error.message)
            );
        }
    }

    async function loadReceivedReviews() {
        const summary = document.getElementById("reviews-summary");
        const list = document.getElementById("received-reviews-list");

        if (!summary || !list) return;

        try {
            const data = await api("/api/my-reviews");

            summary.textContent = data.review_count
                ? `${data.average_rating} out of 5 from ${data.review_count} review(s)`
                : "No reviews yet. Feedback becomes available after a completed trip.";

            list.replaceChildren();

            data.reviews.forEach(review => {
                const card = node("div", "feature-list-item");

                const rating = Math.max(
                    0,
                    Math.min(5, Number(review.rating) || 0)
                );

                const stars =
                    "★".repeat(rating) + "☆".repeat(5 - rating);

                card.appendChild(
                    node(
                        "strong",
                        "",
                        `${stars} ${review.rating}/5 · ${review.reviewer_name || "SmartRide student"}`
                    )
                );

                if (review.comment) {
                    card.appendChild(node("p", "", review.comment));
                }

                card.appendChild(
                    node(
                        "small",
                        "feature-muted",
                        formatStamp(review.created_at)
                    )
                );

                list.appendChild(card);
            });
        } catch (error) {
            summary.textContent = error.message;
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        initDriverAvailability();
        loadDriverTrips();
        loadPassengerTrips();
        loadSmartPoints();
        loadNotifications();
        loadReceivedReviews();
    });

    window.addEventListener("beforeunload", () => {
        watches.forEach(id => {
            if (navigator.geolocation) {
                navigator.geolocation.clearWatch(id);
            }
        });

        if (livePoll) {
            window.clearInterval(livePoll);
        }
    });
})();