-- SmartRide engagement, preferences, trip sharing and safety features.
-- Apply this migration once after checking the preflight query in the project README.
-- Existing smartpoints_transactions is preserved and extended; it is NOT recreated.

ALTER TABLE ride_requests
    ADD COLUMN women_only TINYINT(1) NOT NULL DEFAULT 0,
    ADD COLUMN accessibility_required TINYINT(1) NOT NULL DEFAULT 0;

ALTER TABLE ride_offers
    ADD COLUMN women_only TINYINT(1) NOT NULL DEFAULT 0,
    ADD COLUMN accessibility_supported TINYINT(1) NOT NULL DEFAULT 0;

ALTER TABLE ride_bookings
    ADD COLUMN started_at TIMESTAMP NULL DEFAULT NULL,
    ADD COLUMN completed_at TIMESTAMP NULL DEFAULT NULL;

CREATE TABLE driver_presence (
    user_id BIGINT UNSIGNED NOT NULL,
    is_available TINYINT(1) NOT NULL DEFAULT 0,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id),
    CONSTRAINT fk_driver_presence_user
        FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE driver_live_locations (
    booking_id BIGINT UNSIGNED NOT NULL,
    ride_offer_id BIGINT UNSIGNED NOT NULL,
    driver_id BIGINT UNSIGNED NOT NULL,
    latitude DECIMAL(10,7) NOT NULL,
    longitude DECIMAL(10,7) NOT NULL,
    accuracy_metres DECIMAL(8,2) DEFAULT NULL,
    sharing_enabled TINYINT(1) NOT NULL DEFAULT 1,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (booking_id),
    KEY idx_live_driver (driver_id, updated_at),
    CONSTRAINT fk_live_booking FOREIGN KEY (booking_id) REFERENCES ride_bookings(id),
    CONSTRAINT fk_live_offer FOREIGN KEY (ride_offer_id) REFERENCES ride_offers(id),
    CONSTRAINT fk_live_driver FOREIGN KEY (driver_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

-- The existing table uses points_change, transaction_type, description and a
-- legacy booking_id FK to the older bookings table. Keep those columns/data.
-- Add a separate reference to the current ride_bookings table for new awards.
ALTER TABLE smartpoints_transactions
    ADD COLUMN ride_booking_id BIGINT UNSIGNED DEFAULT NULL AFTER booking_id,
    ADD UNIQUE KEY uq_smartpoints_user_ride_type
        (user_id, ride_booking_id, transaction_type),
    ADD KEY idx_smartpoints_ride_booking (ride_booking_id),
    ADD CONSTRAINT fk_smartpoints_ride_booking
        FOREIGN KEY (ride_booking_id) REFERENCES ride_bookings(id);

CREATE TABLE ride_reviews (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    booking_id BIGINT UNSIGNED NOT NULL,
    reviewer_user_id BIGINT UNSIGNED NOT NULL,
    reviewee_user_id BIGINT UNSIGNED NOT NULL,
    rating TINYINT UNSIGNED NOT NULL,
    comment VARCHAR(1000) DEFAULT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_review_per_booking_user (booking_id, reviewer_user_id),
    KEY idx_reviewee_created (reviewee_user_id, created_at),
    CONSTRAINT fk_review_booking FOREIGN KEY (booking_id) REFERENCES ride_bookings(id),
    CONSTRAINT fk_review_reviewer FOREIGN KEY (reviewer_user_id) REFERENCES users(id),
    CONSTRAINT fk_review_reviewee FOREIGN KEY (reviewee_user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE safety_reports (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    booking_id BIGINT UNSIGNED NOT NULL,
    reporter_user_id BIGINT UNSIGNED NOT NULL,
    reported_user_id BIGINT UNSIGNED DEFAULT NULL,
    category VARCHAR(40) NOT NULL,
    description VARCHAR(1000) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'received',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_safety_reporter (reporter_user_id, created_at),
    KEY idx_safety_booking (booking_id, created_at),
    CONSTRAINT fk_safety_booking FOREIGN KEY (booking_id) REFERENCES ride_bookings(id),
    CONSTRAINT fk_safety_reporter FOREIGN KEY (reporter_user_id) REFERENCES users(id),
    CONSTRAINT fk_safety_reported FOREIGN KEY (reported_user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE user_notifications (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id BIGINT UNSIGNED NOT NULL,
    booking_id BIGINT UNSIGNED DEFAULT NULL,
    notification_type VARCHAR(40) NOT NULL,
    title VARCHAR(140) NOT NULL,
    message VARCHAR(500) NOT NULL,
    read_at TIMESTAMP NULL DEFAULT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_notifications_user (user_id, read_at, created_at),
    CONSTRAINT fk_notification_user FOREIGN KEY (user_id) REFERENCES users(id),
    CONSTRAINT fk_notification_booking FOREIGN KEY (booking_id) REFERENCES ride_bookings(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
