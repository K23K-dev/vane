class VaneError(Exception):
    """Base class for expected application errors."""


class SecurityNotFoundError(VaneError):
    """The requested ticker could not be found."""


class UpstreamDataError(VaneError):
    """A required upstream data source could not be read."""
