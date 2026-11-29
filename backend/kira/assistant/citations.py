"""The ``[n]`` citation marker grammar shared by every answer part."""

import re

MARKER = re.compile(r"(\s*)\[(\d+(?:\s*,\s*\d+)*)\]")


def strip_markers(text: str) -> str:
    """Remove every citation marker (used for conversation history sent back to the LLM)."""
    return MARKER.sub("", text).strip()
