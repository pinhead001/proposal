import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


def _safe_int(name: str, default: int) -> int:
    raw = os.environ.get(name, str(default))
    try:
        return int(raw)
    except ValueError:
        logger.warning("Invalid %s=%r, using default %d", name, raw, default)
        return default


def _safe_float(name: str, default: float) -> float:
    raw = os.environ.get(name, str(default))
    try:
        return float(raw)
    except ValueError:
        logger.warning("Invalid %s=%r, using default %s", name, raw, default)
        return default


def _safe_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    logger.warning("Invalid %s=%r, using default %s", name, raw, default)
    return default


def _optional_str(name: str) -> str | None:
    # A blank value (as .env.example ships it) means "unset", not "the empty string".
    value = os.environ.get(name, "").strip()
    return value or None


def _choice(name: str, default: str, allowed: tuple[str, ...]) -> str:
    raw = os.environ.get(name, default).strip().lower()
    if raw in allowed:
        return raw
    logger.warning("Invalid %s=%r, using default %s", name, raw, default)
    return default


LLM_PROVIDER: str = os.environ.get("LLM_PROVIDER", "claude").strip().lower()
CORS_ORIGINS: list[str] = [
    origin.strip() for origin in os.environ.get("CORS_ORIGINS", "*").split(",") if origin.strip()
]
API_KEY: str | None = _optional_str("PROPOSAL_API_KEY")

# Claude
LLM_MODEL: str = os.environ.get("LLM_MODEL", "claude-opus-5-5").strip()
LLM_EFFORT: str = _choice("LLM_EFFORT", "medium", EFFORT_LEVELS)
# Retries a refused request on Anthropic's recommended fallback model, server-side.
LLM_REFUSAL_FALLBACK: bool = _safe_bool("LLM_REFUSAL_FALLBACK", True)

# Shared by both providers. Thinking tokens count against max_tokens on Claude, so
# keep this well above the length of the longest section you expect.
LLM_MAX_TOKENS: int = _safe_int("LLM_MAX_TOKENS", 16000)
LLM_TIMEOUT_SECONDS: float = _safe_float("LLM_TIMEOUT_SECONDS", 300.0)
LLM_MAX_RETRIES: int = _safe_int("LLM_MAX_RETRIES", 3)

# Azure OpenAI only: current Claude models reject sampling parameters.
LLM_TEMPERATURE: float = _safe_float("LLM_TEMPERATURE", 0.3)

# Spending cap for one generation or regeneration, checked before each model call; 0 disables it.
MAX_COST_PER_RUN_USD: float = _safe_float("MAX_COST_PER_RUN_USD", 5.0)

MAX_UPLOAD_SIZE_MB: int = _safe_int("MAX_UPLOAD_SIZE_MB", 10)
MAX_RFP_LENGTH: int = _safe_int("MAX_RFP_LENGTH", 100000)
# Generation and regenerate requests allowed per minute across the deployment; 0 disables the cap.
GENERATION_RATE_LIMIT_PER_MINUTE: int = _safe_int("GENERATION_RATE_LIMIT_PER_MINUTE", 10)
# Combined size of all past proposals. They are sent to the model in one prompt,
# so this has to fit in its context window (roughly 4 characters per token).
MAX_PROPOSAL_TEXT_CHARS: int = _safe_int("MAX_PROPOSAL_TEXT_CHARS", 2_000_000)

DATA_DIR: Path = Path(os.environ.get("PROPOSAL_DATA_DIR", "data"))
