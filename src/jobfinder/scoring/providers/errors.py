from jobfinder.scoring.errors import ScorerSetupError


class ApiKeyError(ScorerSetupError):
    def __init__(self, name: str):
        super().__init__(
            f"Environment variable '{name}' is not set."
            " Export it, or change llm.client.api_key_name."
        )
