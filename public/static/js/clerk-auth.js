
(() => {
    "use strict";

    // =========================================
    // EXISTING CLERK AND PROFILE ELEMENTS
    // =========================================

    const statusElement = document.getElementById("auth-status");
    const signInButton = document.getElementById("sign-in-button");
    const signUpButton = document.getElementById("sign-up-button");
    const userButtonContainer = document.getElementById("user-button");

    const profileSection = document.getElementById("profile-setup");
    const profileFormContainer = document.getElementById(
        "profile-form-container"
    );
    const savedProfileContainer = document.getElementById(
        "saved-profile-container"
    );

    const profileForm = document.getElementById("profile-form");
    const universitySelect = document.getElementById("university");
    const otherUniversityContainer = document.getElementById(
        "other-university-container"
    );
    const otherUniversityInput = document.getElementById("other-university");
    const saveProfileButton = document.getElementById("save-profile-button");
    const profileMessage = document.getElementById("profile-message");

    // =========================================
    // VERIFICATION STATE
    // =========================================

    const verificationStatuses = {
        student: "pending",
        driver: "not_submitted",
    };

    const verificationBusy = new Set();

    // =========================================
    // AUTHENTICATION INTERFACE
    // =========================================

    function showSignedOut() {
        statusElement.textContent = "Not signed in";

        signInButton.hidden = false;
        signUpButton.hidden = false;
        userButtonContainer.hidden = true;

        if (profileSection) {
            profileSection.hidden = true;
        }
    }

    function showSignedIn(user) {
        const firstName = user?.firstName?.trim();
        const email = user?.primaryEmailAddress?.emailAddress;
        const label = firstName || email || "Signed in";

        statusElement.textContent = `Welcome, ${label}`;

        signInButton.hidden = true;
        signUpButton.hidden = true;
        userButtonContainer.hidden = false;
    }

    // =========================================
    // CLERK SESSION TOKEN
    // =========================================

    async function getSessionToken() {
        if (!window.Clerk) {
            throw new Error(
                "Clerk authentication is unavailable. Please refresh."
            );
        }

        if (!window.Clerk.session) {
            throw new Error(
                "Please sign in before continuing."
            );
        }

        const token = await window.Clerk.session.getToken();

        if (!token) {
            throw new Error(
                "Unable to obtain your sign-in session."
            );
        }

        return token;
    }

    // =========================================
    // API REQUEST HELPER
    // =========================================

    async function sendApiRequest(url, options = {}) {
        const token = await getSessionToken();

        const response = await fetch(url, {
            ...options,

            headers: {
                ...(options.headers || {}),
                Authorization: `Bearer ${token}`,
            },

            credentials: "same-origin",
        });

        const result = await response.json().catch(() => ({}));

        if (!response.ok) {
            const error = new Error(
                result.error || `Request failed (${response.status}).`
            );

            error.status = response.status;
            throw error;
        }

        return result;
    }

    // =========================================
    // PROFILE MESSAGES
    // =========================================

    function setProfileMessage(message, type = "") {
        if (!profileMessage) {
            return;
        }

        profileMessage.textContent = message;
        profileMessage.className = "profile-message";

        if (type) {
            profileMessage.classList.add(
                `profile-message-${type}`
            );
        }
    }

    function showProfileSetup() {
        profileSection.hidden = false;
        profileFormContainer.hidden = false;
        savedProfileContainer.hidden = true;

        setProfileMessage(
            "Choose your university to complete your profile."
        );
    }

    // =========================================
    // STATUS FORMATTING
    // =========================================

    function formatStatus(value) {
        if (!value) {
            return "Unknown";
        }

        return String(value)
            .replaceAll("_", " ")
            .replace(/\b\w/g, character => character.toUpperCase());
    }

    function getVerificationBadgeClass(status) {
        const classes = {
            pending: "verification-pending",
            not_submitted: "verification-not_submitted",
            demo_verified: "verification-demo_verified",
            demo_rejected: "verification-demo_rejected",

            // Support older profile records.
            verified: "verification-demo_verified",
        };

        return classes[status] || "";
    }

    // =========================================
    // VERIFICATION DISPLAY
    // =========================================

    function setVerificationMessage(type, message, resultType = "") {
        const messageElement = document.getElementById(
            `${type}-verification-message`
        );

        if (!messageElement) {
            return;
        }

        messageElement.textContent = message;

        messageElement.className = "verification-demo-message";

        if (resultType) {
            messageElement.classList.add(resultType);
        }
    }

    function updateVerificationButtons(type) {
        const status = verificationStatuses[type];

        const buttons = document.querySelectorAll(
            `[data-demo-verification="${type}"]`
        );

        buttons.forEach(button => {
            const action = button.dataset.demoAction;

            if (verificationBusy.has(type)) {
                button.disabled = true;
                return;
            }

            if (action === "submit") {
                button.disabled = ![
                    "not_submitted",
                    "pending",
                    "demo_rejected",
                ].includes(status);
            } else if (
                action === "approve" ||
                action === "reject"
            ) {
                button.disabled = status !== "pending";
            } else {
                button.disabled = true;
            }
        });
    }

    function updateVerificationDisplay(
        type,
        status,
        message = "",
        messageType = ""
    ) {
        const safeStatus = status || (
            type === "student" ? "pending" : "not_submitted"
        );

        verificationStatuses[type] = safeStatus;

        const isStudent = type === "student";

        const statusTextElement = document.getElementById(
            isStudent
                ? "saved-profile-verification"
                : "saved-profile-driver-verification"
        );

        const badgeElement = document.getElementById(
            isStudent
                ? "verification-status-badge"
                : "driver-verification-status-badge"
        );

        if (statusTextElement) {
            statusTextElement.textContent = formatStatus(safeStatus);
        }

        if (badgeElement) {
            badgeElement.textContent = formatStatus(safeStatus);

            badgeElement.className =
                "verification-demo-badge " +
                getVerificationBadgeClass(safeStatus);
        }

        if (message) {
            setVerificationMessage(type, message, messageType);
        } else {
            const defaultMessages = {
                student: {
                    pending:
                        "Your demo student verification is awaiting simulated review.",

                    demo_verified:
                        "Demo approval recorded. This is not official university verification.",

                    demo_rejected:
                        "The demo review was marked as rejected. You can submit again.",

                    verified:
                        "This profile has an existing verified status.",

                    default:
                        "You have not submitted a demo student verification yet.",
                },

                driver: {
                    not_submitted:
                        "You have not submitted a demo driver verification yet.",

                    pending:
                        "Your demo driver verification is awaiting simulated review.",

                    demo_verified:
                        "Demo approval recorded. This is not an official driving licence check.",

                    demo_rejected:
                        "The demo review was marked as rejected. You can submit again.",

                    default:
                        "Your current driver verification status is shown above.",
                },
            };

            const messages = defaultMessages[type];

            const defaultMessage =
                messages[safeStatus] || messages.default;

            setVerificationMessage(type, defaultMessage);
        }

        updateVerificationButtons(type);
    }

    // =========================================
    // DISPLAY SAVED PROFILE
    // =========================================

    function showSavedProfile(profile) {
        profileSection.hidden = false;
        profileFormContainer.hidden = true;
        savedProfileContainer.hidden = false;

        document.getElementById("saved-profile-name").textContent =
            profile.display_name || "Student";

        document.getElementById("saved-profile-university").textContent =
            profile.university || "Not provided";

        document.getElementById("saved-profile-email").textContent =
            profile.email || "Not provided";

        document.getElementById("saved-profile-account-status").textContent =
            formatStatus(profile.account_status);

        // Student verification.
        updateVerificationDisplay(
            "student",
            profile.verification_status || "pending"
        );

        // Driver verification.
        updateVerificationDisplay(
            "driver",
            profile.driver_verification_status || "not_submitted"
        );

        const message = document.getElementById(
            "saved-profile-message"
        );

        if (message) {
            message.textContent =
                "Verification controls below are simulated for the academic prototype only.";
        }
    }

    // =========================================
    // LOAD EXISTING PROFILE
    // =========================================

    async function checkExistingProfile() {
        profileSection.hidden = false;

        try {
            const result = await sendApiRequest("/api/profile");

            if (!result.profile) {
                throw new Error(
                    "The server returned an invalid profile."
                );
            }

            showSavedProfile(result.profile);

        } catch (error) {
            if (error.status === 404) {
                showProfileSetup();
                return;
            }

            throw error;
        }
    }

    // =========================================
    // CREATE STUDENT PROFILE
    // =========================================

    async function handleProfileSubmit(event) {
        event.preventDefault();

        const selectedUniversity = universitySelect.value;

        const university = selectedUniversity === "Other"
            ? otherUniversityInput.value.trim()
            : selectedUniversity;

        if (!university) {
            setProfileMessage(
                "Please select or enter your university.",
                "error"
            );
            return;
        }

        if (university.length > 150) {
            setProfileMessage(
                "University names must be 150 characters or fewer.",
                "error"
            );
            return;
        }

        saveProfileButton.disabled = true;
        saveProfileButton.textContent = "Saving...";

        setProfileMessage("Saving your profile...");

        try {
            const result = await sendApiRequest("/api/profile", {
                method: "POST",

                headers: {
                    "Content-Type": "application/json",
                },

                body: JSON.stringify({
                    university,
                }),
            });

            if (!result.profile) {
                throw new Error(
                    "The server did not return your saved profile."
                );
            }

            showSavedProfile(result.profile);

        } catch (error) {
            console.error("Profile save failed:", error);

            setProfileMessage(
                error.message || "Unable to save your profile.",
                "error"
            );

        } finally {
            saveProfileButton.disabled = false;

            saveProfileButton.innerHTML =
                'Save my profile <span aria-hidden="true">↗</span>';
        }
    }

    // =========================================
    // DEMO VERIFICATION ACTIONS
    // =========================================

    async function handleDemoVerification(event) {
        const button = event.currentTarget;

        const verificationType = button.dataset.demoVerification;
        const action = button.dataset.demoAction;

        if (
            !["student", "driver"].includes(verificationType) ||
            !["submit", "approve", "reject"].includes(action)
        ) {
            return;
        }

        if (verificationBusy.has(verificationType)) {
            return;
        }

        verificationBusy.add(verificationType);

        updateVerificationButtons(verificationType);

        setVerificationMessage(
            verificationType,
            "Processing demo verification...",
        );

        try {
            const result = await sendApiRequest(
                `/api/demo-verification/${verificationType}`,
                {
                    method: "POST",

                    headers: {
                        "Content-Type": "application/json",
                    },

                    body: JSON.stringify({
                        action,
                    }),
                }
            );

            if (result.demo_only !== true) {
                throw new Error(
                    "The server did not confirm this as a demo-only result."
                );
            }

            updateVerificationDisplay(
                verificationType,
                result.status,
                result.message,
                "success"
            );

            console.log(
                `SmartRide ${verificationType} demo verification updated:`,
                result.status
            );

        } catch (error) {
            console.error(
                `${verificationType} demo verification failed:`,
                error
            );

            setVerificationMessage(
                verificationType,
                error.message || "Unable to update demo verification.",
                "error"
            );

        } finally {
            verificationBusy.delete(verificationType);

            updateVerificationButtons(verificationType);
        }
    }

    function initialiseDemoVerification() {
        const buttons = document.querySelectorAll(
            "[data-demo-verification]"
        );

        buttons.forEach(button => {
            button.addEventListener(
                "click",
                handleDemoVerification
            );
        });
    }

    // =========================================
    // INITIALISE CLERK
    // =========================================

    async function initialiseClerk() {
        try {
            if (!window.Clerk) {
                throw new Error(
                    "Clerk did not load. Check the browser console and network connection."
                );
            }

            await window.Clerk.load({
                ui: {
                    ClerkUI: window.__internal_ClerkUICtor,
                },
            });

            signInButton.addEventListener("click", () => {
                window.Clerk.openSignIn();
            });

            signUpButton.addEventListener("click", () => {
                window.Clerk.openSignUp();
            });

            universitySelect?.addEventListener("change", () => {
                const isOther = universitySelect.value === "Other";

                otherUniversityContainer.hidden = !isOther;
                otherUniversityInput.required = isOther;

                if (!isOther) {
                    otherUniversityInput.value = "";
                }
            });

            profileForm?.addEventListener(
                "submit",
                handleProfileSubmit
            );

            initialiseDemoVerification();

            if (window.Clerk.isSignedIn && window.Clerk.user) {
                showSignedIn(window.Clerk.user);

                window.Clerk.mountUserButton(
                    userButtonContainer
                );

                try {
                    await checkExistingProfile();

                } catch (error) {
                    statusElement.textContent =
                        "Signed in; profile needs attention";

                    console.error(
                        "Profile initialisation failed:",
                        error
                    );

                    profileSection.hidden = false;
                    profileFormContainer.hidden = true;
                    savedProfileContainer.hidden = true;

                    setProfileMessage(
                        "We couldn't retrieve your profile. Please refresh and try again.",
                        "error"
                    );
                }

                return;
            }

            showSignedOut();

        } catch (error) {
            statusElement.textContent =
                "Account service unavailable";

            console.error(
                "Clerk initialisation failed:",
                error
            );
        }
    }

    // =========================================
    // START APPLICATION
    // =========================================

    window.addEventListener("load", initialiseClerk);

})();
