class ApiError(Exception):
    """Raised anywhere; main.py turns it into {"error": code} with the status."""

    def __init__(self, err: tuple[int, str]):
        self.status, self.code = err
        super().__init__(self.code)
