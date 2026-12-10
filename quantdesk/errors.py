class QuantDeskError(Exception):
    """Base class for expected application errors."""


class SecurityNotFoundError(QuantDeskError):
    """The requested ticker could not be found."""


class UpstreamDataError(QuantDeskError):
    """A required upstream data source could not be read."""
