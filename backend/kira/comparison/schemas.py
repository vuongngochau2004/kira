"""Shared comparison types and public input errors."""

from typing import Literal

Side = Literal["A", "B"]


class ComparisonInputError(ValueError):
    """A tool argument or budget error safe to return to the model."""
