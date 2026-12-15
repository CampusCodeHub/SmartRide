(() => {
    "use strict";
    const currentPath = window.location.pathname.replace(/\/+$/, "") || "/";
    document.querySelectorAll(".nav-links a[href]").forEach(link => {
        try {
            const target = new URL(link.href, window.location.origin);
            if (!target.hash && target.pathname.replace(/\/+$/, "") === currentPath) {
                link.setAttribute("aria-current", "page");
            }
        } catch (_) {
            // Navigation highlighting is decorative; ignore malformed external links.
        }
    });

    const motionPreference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (motionPreference?.matches || !("IntersectionObserver" in window)) return;

    const targets = document.querySelectorAll(
        ".modern-feature-card, .sr-student-value-card, .sr-cost-example, " +
        ".discover-panel, .discover-knowledge-card, .discover-fact-card, " +
        ".dashboard-card, .dashboard-main .dashboard-stat"
    );
    if (!targets.length) return;

    try {
        const observer = new IntersectionObserver(entries => {
            entries.forEach(entry => {
                if (!entry.isIntersecting) return;
                entry.target.classList.remove("sr-reveal-pending");
                entry.target.classList.add("sr-reveal-visible");
                observer.unobserve(entry.target);
            });
        }, { threshold: 0.08, rootMargin: "0px 0px -24px 0px" });

        targets.forEach(target => {
            target.classList.add("sr-reveal-pending");
            observer.observe(target);
        });
    } catch (error) {
        // Animation is optional: if observation fails, leave all content visible.
        targets.forEach(target => target.classList.remove("sr-reveal-pending"));
    }
})();
