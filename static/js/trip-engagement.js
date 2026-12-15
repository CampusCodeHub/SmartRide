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
        const action = document.getElementById("driver-availability-action");

        if (!toggle) return;

        const renderAvailability = isAvailable => {
            if (label) label.textContent = isAvailable ? "You're available" : "You're offline";
            if (action) {
                action.textContent = isAvailable ? "Pause availability" : "Go Available";
                action.setAttribute("aria-pressed", String(isAvailable));
            }
        };

        if (action) {
            action.addEventListener("click", () => {
                if (!toggle.disabled) {
                    toggle.checked = !toggle.checked;
                    toggle.dispatchEvent(new Event("change", { bubbles: true }));
                }
            });
        }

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
            renderAvailability(toggle.checked);

            if (toggle.checked) startHeartbeat();
        } catch (error) {
            message.textContent = error.message;
        }

        toggle.addEventListener("change", async () => {
            toggle.disabled = true;
            if (action) action.disabled = true;

            try {
                const data = await api("/api/driver/availability", "POST", {
                    is_available: toggle.checked
                });

                toggle.checked = Boolean(data.is_available);
                renderAvailability(toggle.checked);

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
                renderAvailability(toggle.checked);
                message.textContent = error.message;
            } finally {
                toggle.disabled = false;
                if (action) action.disabled = false;
            }
        });
    }

    function updateDriverLocationMap(location, messageElement) {
        const mapElement = document.getElementById("driver-live-map");
        const status = document.getElementById("driver-live-location-status");

        if (!mapElement || !window.L) {
            if (status) {
                status.textContent = "Your location is being shared. The map is not available in this browser.";
            }
            return;
        }

        const latitude = Number(location?.latitude);
        const longitude = Number(location?.longitude);
        const accuracy = Number(location?.accuracy_metres);

        if (
            !Number.isFinite(latitude) || latitude < -90 || latitude > 90 ||
            !Number.isFinite(longitude) || longitude < -180 || longitude > 180
        ) {
            const warning = "SmartRide saved an invalid location reading. The map was not updated.";
            if (status) status.textContent = warning;
            if (messageElement) messageElement.textContent = warning;
            return;
        }

        mapElement.hidden = false;
        const point = [latitude, longitude]; // Leaflet order: [latitude, longitude]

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
                .bindPopup("Your shared current location")
                .openPopup();
        } else {
            driverMarker.setLatLng(point);
        }

        driverMap.setView(point, Math.max(driverMap.getZoom(), 15), {
            animate: false
        });

        // The Trips tab and Driver mode can reveal this map after its parent
        // was hidden. Recalculate Leaflet's dimensions after the layout update.
        window.requestAnimationFrame(() => {
            window.requestAnimationFrame(() => {
                if (driverMap) {
                    driverMap.invalidateSize({ pan: false });
                    driverMap.setView(point, Math.max(driverMap.getZoom(), 15), {
                        animate: false
                    });
                }
            });
        });

        const accuracyText = Number.isFinite(accuracy)
            ? ` Accuracy reported by your browser: about ${Math.round(accuracy)} metres.`
            : "";
        const text = `Your saved and shared location is shown on this map.${accuracyText}`;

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

                try {
                    const result = await api(`/api/bookings/${bookingId}/live-location`, "POST", {
                        latitude: position.coords.latitude,
                        longitude: position.coords.longitude,
                        accuracy_metres: accuracy
                    });

                    // Draw the exact location SmartRide stored and returned,
                    // so the driver's and passenger's maps use one source.
                    updateDriverLocationMap(result.location, messageElement);
                    messageElement.textContent =
                        `Location shared and displayed. Accuracy: about ${Math.round(accuracy)} metres. Updated ${new Date().toLocaleTimeString("en-GB")}.`;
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

        // Keep the comment step explicit. Cancelling it must cancel the
        // whole review, rather than silently saving a rating with no comment.
        const rawComment = window.prompt(
            "Add a short comment (optional). Press OK to submit, or Cancel to cancel the review:",
            ""
        );

        if (rawComment === null) {
            window.alert("Review cancelled. Nothing was submitted.");
            return;
        }

        const comment = rawComment.trim();

        if (comment.length > 1000) {
            window.alert("Your comment must be 1,000 characters or fewer.");
            return;
        }

        try {
            const result = await api(`/api/bookings/${bookingId}/reviews`, "POST", {
                rating,
                comment
            });

            window.alert(result.message || "Thanks for your feedback.");
            await loadReceivedReviews();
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

    async function shareJourneyDetails(booking) {
        const message = [
            `SmartRide journey #${booking.id}`,
            `Route: ${booking.driver_origin_address || "Start"} to ${booking.driver_destination_address || "Destination"}`,
            `Scheduled: ${dateLabel(booking.travel_date)} at ${timeLabel(booking.departure_time)}`,
            `Booking status: ${String(booking.status || "unknown").replaceAll("_", " ")}`,
            "I am sharing my planned journey details with you. This message does not provide live location tracking."
        ].join("\n");

        try {
            if (navigator.share) {
                await navigator.share({
                    title: "My SmartRide journey",
                    text: message
                });
                return;
            }

            if (navigator.clipboard && navigator.clipboard.writeText) {
                await navigator.clipboard.writeText(message);
                window.alert("Journey details copied. You can paste them into a message to your trusted contact.");
                return;
            }

            window.prompt("Copy these journey details and send them to your trusted contact:", message);
        } catch (error) {
            if (error && error.name === "AbortError") return;
            window.alert("Your device could not open the share menu. Please try copying the journey details manually.");
        }
    }
        const CAMPUS_QUIZ_BANK = [
        {
            question: "What does CPU stand for?",
            options: ["Central Processing Unit", "Computer Power Utility", "Core Program Upload", "Central Performance User"],
            answer: 0,
            fact: "A CPU executes instructions and coordinates many of a computer's operations."
        },
        {
            question: "What is the national animal of Scotland?",
            options: ["Golden eagle", "Unicorn", "Red deer", "Highland cow"],
            answer: 1,
            fact: "The unicorn has been a Scottish heraldic symbol for centuries."
        },
        {
            question: "How many bits are in one byte?",
            options: ["4", "6", "8", "16"],
            answer: 2,
            fact: "A byte is conventionally made up of eight bits."
        },
        {
            question: "Which planet is known as the Red Planet?",
            options: ["Venus", "Jupiter", "Mars", "Mercury"],
            answer: 2,
            fact: "Iron minerals in Martian dust give the planet its reddish appearance."
        },
        {
            question: "What does HTML stand for?",
            options: ["HyperText Markup Language", "High Transfer Machine Link", "Home Tool Markup Logic", "Hyperlink Text Management Layer"],
            answer: 0,
            fact: "HTML provides the structure and meaning of content on the web."
        },
        {
            question: "Which city is the capital of Scotland?",
            options: ["Glasgow", "Aberdeen", "Dundee", "Edinburgh"],
            answer: 3,
            fact: "Edinburgh is Scotland's capital and home to several universities."
        },
        {
            question: "Which JavaScript keyword declares a block-scoped variable that cannot be reassigned?",
            options: ["var", "const", "static", "fixed"],
            answer: 1,
            fact: "A const binding cannot be reassigned, although objects stored in it may still be mutable."
        },
        {
            question: "What gas do plants absorb during photosynthesis?",
            options: ["Oxygen", "Nitrogen", "Carbon dioxide", "Hydrogen"],
            answer: 2,
            fact: "Plants use carbon dioxide, water and light to make sugars during photosynthesis."
        },
        {
            question: "Which data structure follows first-in, first-out order?",
            options: ["Stack", "Queue", "Tree", "Graph"],
            answer: 1,
            fact: "A queue processes items in the order they arrive."
        },
        {
            question: "How many sides does a hexagon have?",
            options: ["5", "6", "7", "8"],
            answer: 1,
            fact: "The prefix hexa- means six."
        },
        {
            question: "Which Edinburgh landmark is famous for its castle on a volcanic rock?",
            options: ["Edinburgh Castle", "Forth Bridge", "Scott Monument", "Arthur's Seat"],
            answer: 0,
            fact: "Edinburgh Castle sits on Castle Rock, an extinct volcanic plug."
        },
        {
            question: "What is the result of 9 × 7?",
            options: ["56", "63", "72", "79"],
            answer: 1,
            fact: "A quick multiplication fact for the journey: nine times seven is sixty-three."
        }
    ];

    function getDailyCampusQuiz() {
        const now = new Date();
        const dayNumber = Math.floor(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / 86400000);
        const start = dayNumber % CAMPUS_QUIZ_BANK.length;
        return [0, 1, 2].map(offset =>
            CAMPUS_QUIZ_BANK[(start + offset) % CAMPUS_QUIZ_BANK.length]
        );
    }

    function createCampusLounge(bookingId) {
        const panel = node("section", "campus-lounge");
        panel.setAttribute("aria-label", `Campus Lounge while waiting for booking ${bookingId}`);

        const heading = node("div", "campus-lounge-heading");
        heading.append(
            node("span", "campus-lounge-icon", "🎓"),
            node("div", "", "")
        );
        heading.lastElementChild.append(
            node("h4", "", "Campus Lounge"),
            node("p", "campus-lounge-intro", "Your driver has accepted. Fancy a three-question brain break while you wait?")
        );

        const content = node("div", "campus-lounge-content");
        const startButton = button("Start today's quick quiz", "campus-lounge-start", startQuiz);
        panel.append(heading, content, startButton,
            node("small", "", "Just for fun. Quiz scores do not change your SmartPoints balance."));

        function startQuiz() {
            const questions = getDailyCampusQuiz();
            let questionIndex = 0;
            let score = 0;
            startButton.hidden = true;
            renderQuestion();

            function renderQuestion() {
                content.replaceChildren();
                const question = questions[questionIndex];
                const progress = node("p", "campus-quiz-progress", `QUESTION ${questionIndex + 1} OF ${questions.length}`);
                const prompt = node("p", "campus-quiz-question", question.question);
                const options = node("div", "campus-quiz-options");
                const feedback = node("p", "campus-quiz-feedback", "Choose an answer to continue.");
                feedback.setAttribute("role", "status");
                feedback.setAttribute("aria-live", "polite");
                const next = button(
                    questionIndex === questions.length - 1 ? "See my score" : "Next question",
                    "campus-lounge-next",
                    () => {
                        questionIndex += 1;
                        if (questionIndex >= questions.length) {
                            renderResult();
                        } else {
                            renderQuestion();
                        }
                    }
                );
                next.hidden = true;

                question.options.forEach((option, index) => {
                    const choice = button(option, "campus-quiz-option", () => {
                        const isCorrect = index === question.answer;
                        if (isCorrect) score += 1;
                        Array.from(options.querySelectorAll("button")).forEach((item, itemIndex) => {
                            item.disabled = true;
                            if (itemIndex === question.answer) item.classList.add("correct");
                            else if (itemIndex === index) item.classList.add("incorrect");
                        });
                        feedback.textContent = `${isCorrect ? "Correct!" : "Not quite."} ${question.fact}`;
                        next.hidden = false;
                        next.focus();
                    });
                    choice.setAttribute("aria-label", `Answer ${index + 1}: ${option}`);
                    options.appendChild(choice);
                });

                content.append(progress, prompt, options, feedback, next);
            }

            function renderResult() {
                content.replaceChildren(
                    node("p", "campus-quiz-progress", "CHALLENGE COMPLETE"),
                    node("h4", "", `You scored ${score} out of ${questions.length}!`),
                    node("p", "campus-lounge-intro", score === 3
                        ? "Perfect score. The campus quiz champion has arrived."
                        : score === 2
                            ? "Nice work. Your brain is officially warmed up."
                            : "Good attempt. You picked up a few new facts along the way."),
                    node("p", "campus-quiz-fact", "A new set of questions rotates in each day. Safe travels!")
                );
                const replay = button("Play the same challenge again", "campus-lounge-replay", startQuiz);
                content.appendChild(replay);
            }
        }

        return panel;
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

        if (["confirmed", "in_progress"].includes(booking.status)) {
            actions.appendChild(
                button("Share trip details", "secondary", () => shareJourneyDetails(booking))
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

        if (booking.status === "confirmed") {
            card.appendChild(createCampusLounge(booking.id));
        }

        if (["confirmed", "in_progress"].includes(booking.status)) {
            actions.appendChild(
                button("Share trip details", "secondary", () => shareJourneyDetails(booking))
            );
        }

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