"""Formats shared by review imports and HTML export."""

import re
from urllib.parse import urlsplit

HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")


def http_url(value: object) -> str | None:
    """Return an absolute HTTP(S) URL, if present."""
    if not isinstance(value, str) or any(ord(char) < 32 or ord(char) == 127 for char in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ("http", "https") and parsed.hostname:
            return value.strip()
    except ValueError:
        pass
    return None
