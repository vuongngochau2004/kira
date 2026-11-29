"""Errors a capability raises to turn a tool call into a clarification for the owner."""


class ContextUnavailableError(ValueError):
    """A safe message for the owner about why the requested context cannot be used."""
