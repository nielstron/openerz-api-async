"""Exceptions raised by the OpenERZ client."""


class OpenERZError(Exception):
    """Base class for all errors raised by the OpenERZ client."""


class OpenERZConnectionError(OpenERZError):
    """The OpenERZ API could not be reached or did not answer in time."""


class OpenERZResponseError(OpenERZError):
    """The OpenERZ API returned an error status or an unexpected response."""
