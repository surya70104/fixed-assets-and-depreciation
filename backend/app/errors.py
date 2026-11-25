"""One kind of error for 'the request is understood but cannot be done', carrying the HTTP status to answer with."""


class ServiceError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def not_found(what: str, key: object) -> ServiceError:
    return ServiceError(404, f"{what} {key!r} was not found")
