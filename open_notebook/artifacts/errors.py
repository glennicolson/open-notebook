from typing import List

from open_notebook.exceptions import ExternalServiceError


class ArtifactValidationError(ExternalServiceError):
    """The model's output did not match the artifact type's format, even after
    one repair attempt. Carries the validation problems for the user."""

    def __init__(self, type_title: str, problems: List[str]):
        self.problems = problems
        shown = "; ".join(problems[:3])
        super().__init__(
            f'The model\'s output for "{type_title}" did not match the expected format '
            f"after one repair attempt: {shown}. Try again, or pick a different model."
        )
