
(() => {
    "use strict";

    const form = document.querySelector(".journey-form-card");

    if (!form) {
        return;
    }

    const submitButton = form.querySelector(
        'button[type="submit"]'
    );

    let submitting = false;
    let clerkReady = false;

    // Keep the passenger-seat selector consistent with the selected vehicle.
    function initialiseVehicleSeatLimit() {
        const vehicleSelect = form.querySelector("#vehicle_id");
        const seatSelect = form.querySelector("#available_seats");
        const limitMessage = form.querySelector("#vehicle-seat-limit");

        if (!vehicleSelect || !seatSelect) return;

        function updateSeatOptions() {
            const selectedVehicle = vehicleSelect.selectedOptions[0];
            const hasVehicle = Boolean(selectedVehicle && selectedVehicle.value);
            const rawCapacity = hasVehicle ? Number(selectedVehicle.dataset.capacity) : NaN;
            const capacity = Number.isFinite(rawCapacity) && rawCapacity > 0
                ? Math.floor(rawCapacity)
                : null;

            Array.from(seatSelect.options).forEach(option => {
                const seatCount = Number(option.value);
                if (!option.value || !Number.isFinite(seatCount)) return;
                option.disabled = Boolean(capacity && seatCount > capacity);
            });

            if (capacity && Number(seatSelect.value) > capacity) {
                const allowedValue = Array.from(seatSelect.options)
                    .filter(option => option.value && !option.disabled)
                    .map(option => Number(option.value))
                    .filter(value => Number.isFinite(value) && value <= capacity)
                    .sort((a, b) => b - a)[0];

                if (allowedValue) seatSelect.value = String(allowedValue);
            }

            if (limitMessage) {
                if (capacity) {
                    limitMessage.textContent = `This vehicle supports up to ${capacity} passenger seat${capacity === 1 ? "" : "s"}. The selector has been limited accordingly.`;
                    limitMessage.hidden = false;
                } else {
                    limitMessage.textContent = "";
                    limitMessage.hidden = true;
                }
            }
        }

        vehicleSelect.addEventListener("change", updateSeatOptions);
        updateSeatOptions();
    }

    initialiseVehicleSeatLimit();

    function showError(message) {
        let errorElement = form.querySelector(
            ".journey-client-error"
        );

        if (!errorElement) {
            errorElement = document.createElement("div");
            errorElement.className =
                "journey-error journey-client-error";
            errorElement.setAttribute("role", "alert");

            const heading = form.querySelector(
                ".journey-form-heading"
            );

            heading.insertAdjacentElement(
                "afterend",
                errorElement
            );
        }

        errorElement.textContent = message;
        errorElement.scrollIntoView({
            behavior: "smooth",
            block: "center",
        });
    }

    async function initialiseClerk() {
        if (!window.Clerk) {
            throw new Error("Clerk authentication did not load.");
        }

        await window.Clerk.load({
            ui: {
                ClerkUI: window.__internal_ClerkUICtor,
            },
        });

        clerkReady = true;
    }

    async function getSessionToken() {
        if (!clerkReady) {
            await initialiseClerk();
        }

        if (!window.Clerk.isSignedIn || !window.Clerk.session) {
            throw new Error(
                "Your SmartRide session is not active. Please sign in again."
            );
        }

        const token = await window.Clerk.session.getToken();

        if (!token) {
            throw new Error(
                "Unable to obtain your Clerk session token."
            );
        }

        return token;
    }

    async function submitRideOffer(event) {
        event.preventDefault();

        if (submitting) {
            return;
        }

        submitting = true;

        const originalButtonContent = submitButton.innerHTML;

        submitButton.disabled = true;
        submitButton.textContent = "Publishing your ride...";

        try {
            const token = await getSessionToken();

            const response = await fetch(form.action, {
                method: "POST",

                headers: {
                    Authorization: `Bearer ${token}`,
                    Accept: "text/html",
                },

                body: new FormData(form),

                credentials: "same-origin",
                redirect: "follow",
            });

            const html = await response.text();

            if (!html) {
                throw new Error(
                    "The server returned an empty response."
                );
            }

            // The Flask route returns either the published
            // ride results page or the form with an error.
            // Replace the current document with that response.
            document.open();
            document.write(html);
            document.close();

        } catch (error) {
            console.error(
                "SmartRide ride offer submission failed:",
                error
            );

            showError(
                error.message ||
                "Unable to publish your ride. Please try again."
            );

            submitting = false;
            submitButton.disabled = false;
            submitButton.innerHTML = originalButtonContent;
        }
    }

    form.addEventListener("submit", submitRideOffer);

    window.addEventListener("load", async () => {
        try {
            await initialiseClerk();
            console.info("SmartRide offer form: Clerk ready.");
        } catch (error) {
            console.error(
                "SmartRide Clerk initialisation failed:",
                error
            );
        }
    });

})();
