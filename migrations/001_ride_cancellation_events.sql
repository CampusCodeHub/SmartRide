CREATE TABLE `ride_cancellation_events` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    `event_type` VARCHAR(40) NOT NULL,
    `booking_id` BIGINT UNSIGNED DEFAULT NULL,
    `ride_request_id` BIGINT UNSIGNED DEFAULT NULL,
    `ride_offer_id` BIGINT UNSIGNED DEFAULT NULL,
    `actor_user_id` BIGINT UNSIGNED NOT NULL,
    `actor_role` VARCHAR(20) NOT NULL,
    `reason` VARCHAR(500) NOT NULL,
    `created_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (`id`),

    KEY `idx_cancel_booking` (`booking_id`, `created_at`),
    KEY `idx_cancel_request` (`ride_request_id`, `created_at`),
    KEY `idx_cancel_offer` (`ride_offer_id`, `created_at`),
    KEY `idx_cancel_actor` (`actor_user_id`, `created_at`),

    CONSTRAINT `fk_cancel_booking`
        FOREIGN KEY (`booking_id`) REFERENCES `ride_bookings` (`id`),

    CONSTRAINT `fk_cancel_request`
        FOREIGN KEY (`ride_request_id`) REFERENCES `ride_requests` (`id`),

        CONSTRAINT `fk_cancel_offer`
        FOREIGN KEY (`ride_offer_id`) REFERENCES `ride_offers` (`id`),

    CONSTRAINT `fk_cancel_actor`
        FOREIGN KEY (`actor_user_id`) REFERENCES `users` (`id`)
)
ENGINE=InnoDB
DEFAULT CHARSET=utf8mb4
COLLATE=utf8mb4_bin;