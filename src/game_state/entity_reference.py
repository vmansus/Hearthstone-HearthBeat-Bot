"""Resolve protocol entity references without depending on log formatting."""
import re

_IDENTITY = re.compile(r'(?:^|\s)id=(\d+)(?=\s|\])')


def entity_identity(reference):
    if not isinstance(reference, str):
        return None
    reference = reference.strip()
    if not reference:
        return None
    if not reference.startswith('['):
        return reference
    match = _IDENTITY.search(reference)
    return match[1] if match else None
