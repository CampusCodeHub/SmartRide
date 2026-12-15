import pytest

from services.accessibility import (
    ACCESSIBILITY_OPTIONS,
    accessibility_requirements_supported,
    decode_accessibility_options,
    normalise_accessibility_options,
    read_form_accessibility_options,
)


def test_normalise_accessibility_options_deduplicates_and_sorts():
    assert normalise_accessibility_options([
        "extra_boarding_time", "foldable_wheelchair_storage", "extra_boarding_time"
    ]) == ["extra_boarding_time", "foldable_wheelchair_storage"]


def test_normalise_accessibility_options_rejects_unknown_value():
    with pytest.raises(ValueError, match="valid accessibility option"):
        normalise_accessibility_options(["wheelchair_everywhere"])


def test_read_form_accessibility_options_reports_invalid_values():
    data = {"accessibility_needs": ["mobility_aid_storage", "unknown_option"]}
    selected, invalid = read_form_accessibility_options(data, "accessibility_needs")
    assert selected == ["mobility_aid_storage"]
    assert invalid == ["unknown_option"]


def test_decode_accessibility_options_accepts_database_json():
    assert decode_accessibility_options('["assistance_animal"]') == ["assistance_animal"]


def test_decode_accessibility_options_fails_closed_on_corrupt_data():
    assert decode_accessibility_options("not-json") is None


def test_all_requested_accessibility_features_must_be_declared():
    needs = ["foldable_wheelchair_storage", "extra_boarding_time"]
    assert accessibility_requirements_supported(
        needs, ["foldable_wheelchair_storage", "extra_boarding_time"]
    )
    assert not accessibility_requirements_supported(
        needs, ["foldable_wheelchair_storage"]
    )


def test_empty_accessibility_requirements_match_any_declared_capability():
    assert accessibility_requirements_supported([], ["assistance_animal"])


def test_accessibility_options_have_explanatory_labels():
    assert "wheelchair_accessible_vehicle" in ACCESSIBILITY_OPTIONS
