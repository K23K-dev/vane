class QuantDeskError(Exception):
    """Base class for expected application errors."""


class SecurityNotFoundError(QuantDeskError):
    """A ticker was not present in the SEC ticker mapping."""


class UpstreamDataError(QuantDeskError):
    """A required upstream data source could not be read."""


class FilingParseError(QuantDeskError, ValueError):
    """A filing document was not valid ownership XML."""
