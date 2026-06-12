"""Runtime configuration, loaded from environment variables / .env.

No personal data or secrets are baked in here; everything comes from the
environment. See ``.env.example`` for the full list of options.
"""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


@dataclass
class Config:
    # --- Profile selecting WHAT to track ---
    profile_path: str

    # --- LLM backend: "gemini" or "openai" (OpenAI-compatible, incl. domestic APIs) ---
    llm_backend: str

    # Gemini
    gemini_api_key: str
    gemini_model: str

    # OpenAI-compatible (DeepSeek / Qwen / GLM / Moonshot / SiliconFlow / Ollama ...)
    openai_api_key: str
    openai_base_url: str
    openai_model: str

    # --- Academic sources ---
    paper_source: str  # arxiv / semantic_scholar / openalex / crossref / dblp / multi / auto
    enable_arxiv: bool
    enable_openalex: bool
    enable_semantic_scholar: bool
    enable_crossref: bool
    enable_dblp: bool
    semantic_scholar_api_key: str
    contact_email: str  # courtesy contact used in API User-Agent / Crossref mailto

    # --- Tracker tuning ---
    max_results: int
    since_days: int
    push_score_threshold: int
    send_empty_report: bool
    analyze_all_candidates: bool
    watchlist_min_score: int
    watchlist_max_score: int
    include_watchlist_in_email: bool

    # --- Email ---
    email_backend: str  # "resend" or "smtp"
    email_language: str  # "zh", "en", or "" to follow the profile language
    resend_api_key: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    mail_from: str
    mail_to: str

    # --- Scheduling ---
    run_mode: str  # "once" or "schedule"
    schedule_time: str  # "HH:MM" daily run time
    schedule_interval_hours: int  # if > 0, run every N hours instead of daily

    db_path: str = "data/papers.db"


def get_config() -> Config:
    def must_get(name: str) -> str:
        value = os.getenv(name)
        if not value or not value.strip():
            raise RuntimeError(f"Missing required environment variable: {name}")
        return value.strip()

    contact_email = os.getenv("CONTACT_EMAIL", "").strip()

    return Config(
        profile_path=os.getenv("PROFILE", "profiles/codec.yaml").strip(),

        llm_backend=os.getenv("LLM_BACKEND", "gemini").strip().lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com/v1").strip(),
        openai_model=os.getenv("OPENAI_MODEL", "deepseek-chat").strip(),

        paper_source=os.getenv("PAPER_SOURCE", "multi").strip().lower(),
        enable_arxiv=_get_bool("ENABLE_ARXIV", False),
        enable_openalex=_get_bool("ENABLE_OPENALEX", True),
        enable_semantic_scholar=_get_bool("ENABLE_SEMANTIC_SCHOLAR", False),
        enable_crossref=_get_bool("ENABLE_CROSSREF", True),
        enable_dblp=_get_bool("ENABLE_DBLP", True),
        semantic_scholar_api_key=os.getenv("SEMANTIC_SCHOLAR_API_KEY", "").strip(),
        contact_email=contact_email,

        max_results=_get_int("MAX_RESULTS", 60),
        since_days=_get_int("SINCE_DAYS", 365),
        push_score_threshold=_get_int("PUSH_SCORE_THRESHOLD", 70),
        send_empty_report=_get_bool("SEND_EMPTY_REPORT", True),
        analyze_all_candidates=_get_bool("ANALYZE_ALL_CANDIDATES", False),
        watchlist_min_score=_get_int("WATCHLIST_MIN_SCORE", 40),
        watchlist_max_score=_get_int("WATCHLIST_MAX_SCORE", 70),
        include_watchlist_in_email=_get_bool("INCLUDE_WATCHLIST_IN_EMAIL", True),

        email_backend=os.getenv("EMAIL_BACKEND", "smtp").strip().lower(),
        email_language=os.getenv("EMAIL_LANGUAGE", "").strip().lower(),
        resend_api_key=os.getenv("RESEND_API_KEY", "").strip(),
        smtp_host=os.getenv("SMTP_HOST", "smtp.gmail.com").strip(),
        smtp_port=_get_int("SMTP_PORT", 587),
        smtp_user=os.getenv("SMTP_USER", "").strip(),
        smtp_password=os.getenv("SMTP_PASSWORD", "").replace(" ", "").strip(),
        mail_from=must_get("MAIL_FROM"),
        mail_to=must_get("MAIL_TO"),

        run_mode=os.getenv("RUN_MODE", "once").strip().lower(),
        schedule_time=os.getenv("SCHEDULE_TIME", "08:00").strip(),
        schedule_interval_hours=_get_int("SCHEDULE_INTERVAL_HOURS", 0),

        db_path=os.getenv("DB_PATH", "data/papers.db").strip(),
    )


def validate_config(config: Config) -> None:
    """Fail fast with a clear message if required keys for the chosen backends are missing."""
    if config.llm_backend == "gemini":
        if not config.gemini_api_key:
            raise RuntimeError("LLM_BACKEND=gemini requires GEMINI_API_KEY.")
    elif config.llm_backend == "openai":
        if not config.openai_api_key:
            raise RuntimeError("LLM_BACKEND=openai requires OPENAI_API_KEY.")
        if not config.openai_base_url:
            raise RuntimeError("LLM_BACKEND=openai requires OPENAI_BASE_URL.")
    else:
        raise RuntimeError(
            f"Unsupported LLM_BACKEND={config.llm_backend!r}. Use 'gemini' or 'openai'."
        )

    if config.email_backend == "resend":
        if not config.resend_api_key:
            raise RuntimeError("EMAIL_BACKEND=resend requires RESEND_API_KEY.")
    elif config.email_backend == "smtp":
        if not config.smtp_user or not config.smtp_password:
            raise RuntimeError("EMAIL_BACKEND=smtp requires SMTP_USER and SMTP_PASSWORD.")
    else:
        raise RuntimeError(
            f"Unsupported EMAIL_BACKEND={config.email_backend!r}. Use 'smtp' or 'resend'."
        )
