_HTTP_STATUS_REGISTRY: dict[type, int] = {}


def http_status(code: int):
    """Register the HTTP status a handler should return for this exception class."""

    def decorator(exception_class):
        _HTTP_STATUS_REGISTRY[exception_class] = code
        exception_class.status_code = code
        return exception_class

    return decorator


def registered_status_code(exc: "APIError") -> int:
    """Return an instance override, otherwise the status registered on the class."""
    if "status_code" in vars(exc):
        return exc.status_code
    for cls in type(exc).__mro__:
        if cls in _HTTP_STATUS_REGISTRY:
            return _HTTP_STATUS_REGISTRY[cls]
    return exc.status_code


class APIError(Exception):
    """Application error that the API handler turns into a JSON response."""

    status_code = 500
    default_detail = "A server error occurred."
    expose_message = False

    def __init__(self, message: str | None = None, *, status_code: int | None = None):
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        super().__init__(message or self.default_detail)

    @property
    def detail(self) -> str:
        if self.expose_message and self.message:
            return self.message
        return self.default_detail
