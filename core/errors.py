"""One kind of error for everything that a person can understand and repair."""


class Problem(Exception):
    """The text is shown on the page. The status is the number of the web reply."""

    def __init__(self, text: str, status: int = 400):
        super().__init__(text)
        self.status = status
