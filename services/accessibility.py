"""Shared accessibility preference parsing and compatibility helpers."""

import json

ACCESSIBILITY_OPTIONS = {
    "foldable_wheelchair_storage": "Space for a folded wheelchair",
    "wheelchair_accessible_vehicle": "A purpose-adapted wheelchair-accessible vehicle",
    "mobility_aid_storage": "Space for a walking frame or other mobility aid",
    "assistance_animal": "Ability to accommodate an assistance animal",
    "extra_boarding_time": "Extra time for boarding and exiting",
    "step_free_pickup": "A step-free pickup and drop-off point",
}


def normalise_accessibility_options(values):
    """Return sorted, unique known option keys or raise ValueError."""
    if values is None:
        return []
    if isinstance(values, str) or not isinstance(values, (list, tuple, set)):
        raise ValueError("Accessibility options must be supplied as a list.")

    cleaned = set()
    for value in values:
        if not isinstance(value, str):
            raise ValueError("An accessibility option is invalid.")
        option = value.strip()
        if option not in ACCESSIBILITY_OPTIONS:
            raise ValueError("Choose a valid accessibility option.")
        cleaned.add(option)

    return sorted(cleaned)


def read_form_accessibility_options(form_data, field_name):
    """Read checkbox values from Flask MultiDicts or ordinary mappings."""
    if hasattr(form_data, "getlist"):
        values = form_data.getlist(field_name)
    else:
        values = form_data.get(field_name, [])
        if isinstance(values, str):
            values = [values]
        elif values is None:
            values = []

    selected = sorted({value.strip() for value in values if isinstance(value, str) and value.strip()})
    invalid = [value for value in selected if value not in ACCESSIBILITY_OPTIONS]
    return [value for value in selected if value in ACCESSIBILITY_OPTIONS], invalid


def decode_accessibility_options(value):
    """Decode a database JSON value. Return None for corrupt/unknown data."""
    if value is None or value == "":
        return []
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return None
    try:
        return normalise_accessibility_options(value)
    except ValueError:
        return None


def accessibility_requirements_supported(needs, capabilities):
    """All requested requirements must be explicitly declared by the driver."""
    decoded_needs = decode_accessibility_options(needs)
    decoded_capabilities = decode_accessibility_options(capabilities)
    if decoded_needs is None or decoded_capabilities is None:
        return False
    return set(decoded_needs).issubset(decoded_capabilities)
