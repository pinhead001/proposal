class LLMError(RuntimeError):
    """An LLM call produced no usable output. The message is safe to show to users."""


class LLMRefusalError(LLMError):
    """The model declined the request."""


class LLMTruncatedError(LLMError):
    """The model hit its output-token limit before finishing."""


class LLMEmptyResponseError(LLMError):
    """The model returned no text."""


class LLMBudgetError(LLMError):
    """The run reached its spending cap."""
