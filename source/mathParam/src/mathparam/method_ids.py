"""Normalize saved mathParam method names before validation and planning."""


def method_id(name):
    """Return the public ID without modifying user source or prior results."""
    return "mpde" if name == "adaptive_wid_domain_4m" else name
