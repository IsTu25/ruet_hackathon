"""Frozen contract: exceptions that cross module boundaries."""


class ApiError(Exception):
    """An event that cannot be accepted: answered as HTTP `status` with {"error": code}."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code

    def body(self) -> dict:
        return {"error": self.code}


class CompilationFailed(Exception):
    """The English of a ruleset could not be turned into rules (Rule Language §1.8)."""
