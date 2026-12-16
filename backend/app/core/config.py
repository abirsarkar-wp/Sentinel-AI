import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _users() -> dict[str, tuple[str, str]]:
    # "key:user:role,key:user:role" -> {key: (user, role)}
    raw = os.getenv(
        "SENTINEL_USERS",
        "alice-demo-key:alice:user,bob-demo-key:bob:user,rita-demo-key:rita:reviewer",
    )
    out = {}
    for item in raw.split(","):
        key, user, role = item.strip().split(":")
        out[key] = (user, role)
    return out


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./sentinel.db")
    llm_provider: str = os.getenv("LLM_PROVIDER", "fake")
    llm_model: str = os.getenv("LLM_MODEL", "")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "")
    fallback_provider: str = os.getenv("FALLBACK_PROVIDER", "")
    fallback_model: str = os.getenv("FALLBACK_MODEL", "")
    fallback_api_key: str = os.getenv("FALLBACK_API_KEY", "")
    llm_retries: int = int(os.getenv("LLM_RETRIES", "2"))  # extra tries on 429/503 before falling back
    tool_timeout_s: float = float(os.getenv("TOOL_TIMEOUT_S", "10"))
    llm_timeout_s: float = float(os.getenv("LLM_TIMEOUT_S", "90"))
    max_input_chars: int = int(os.getenv("MAX_INPUT_CHARS", "4000"))
    approval_ttl_s: int = int(os.getenv("APPROVAL_TTL_S", "900"))
    rate_limit_per_min: int = int(os.getenv("RATE_LIMIT_PER_MIN", "120"))
    max_agent_steps: int = int(os.getenv("MAX_AGENT_STEPS", "6"))
    enable_classifier: bool = os.getenv("ENABLE_CLASSIFIER", "false").lower() == "true"
    docs_dir: Path = Path(os.getenv("DOCS_DIR", str(ROOT / "data" / "docs")))
    cors_origins: list[str] = field(default_factory=lambda: os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","))
    users: dict[str, tuple[str, str]] = field(default_factory=_users)


settings = Settings()
