-- Detailed, capability-based accessibility matching.
-- Apply this migration once before deploying code that writes these columns.
-- Existing yes/no accessibility flags remain for legacy requests and offers.

    ALTER TABLE ride_requests
        ADD COLUMN accessibility_needs JSON NULL AFTER accessibility_required;

ALTER TABLE ride_offers
    ADD COLUMN accessibility_capabilities JSON NULL AFTER accessibility_supported;
