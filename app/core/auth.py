import secrets

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from app.core.config import API_KEY

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def is_auth_required() -> bool:
    return API_KEY is not None


async def verify_api_key(api_key: str | None = Security(_api_key_header)) -> None:
    if API_KEY is None:
        return
    # Constant-time comparison, so response timing does not reveal how much of a guess matched.
    if api_key is None or not secrets.compare_digest(api_key.encode(), API_KEY.encode()):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
