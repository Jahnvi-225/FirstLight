"""Shared connector error types."""


class ConnectorError(Exception):
    """Base error for connector failures. Message must be safe to expose."""
