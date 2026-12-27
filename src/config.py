from typing import Optional

from pydantic_settings import BaseSettings

# Free OpenRouter model used as the fallback when OLLAMA/OpenRouter defaults are
# unavailable. "openrouter/free" is OpenRouter's auto-router across its free
# models, which avoids pinning to a single free model that can be rate-limited.
# Override with OPENROUTER_DEFAULT_MODEL to pin a paid model.
DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3-ultra-550b-a55b:free"


class Settings(BaseSettings):
    app_name: str = "EthioSci"
    debug: bool = False
    log_level: str = "INFO"
    secret_key: str = "change-me"

    database_url: str = "postgresql+asyncpg://ethiosci:ethiosci_pass@localhost:5432/ethiosci"
    database_sync_url: str = "postgresql://ethiosci:ethiosci_pass@localhost:5432/ethiosci"

    redis_url: str = "redis://localhost:6379/0"

    telegram_bot_token: str = ""
    telegram_webhook_url: Optional[str] = None
    telegram_webhook_secret: Optional[str] = None

    ollama_base_url: str = "http://localhost:11434"
    ollama_chat_model: str = "tinyllama"
    ollama_embed_model: str = "nomic-embed-text"
    ollama_api_key: Optional[str] = None  # Ollama Cloud (https://ollama.com)

    openrouter_api_key: Optional[str] = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_default_model: str = DEFAULT_OPENROUTER_MODEL
    openrouter_embed_model: str = "nvidia/nemotron-3-embed-1b:free"
    jina_api_key: Optional[str] = None
    jina_reranker_base_url: str = "https://api.jina.ai/v1"
    jina_reranker_model: str = "jina-reranker-v3"
    reranker_top_n: int = 30
    reranker_batch_size: int = 64
    # Legacy/default embedding dimension, used only when the index is empty or
    # the embedder has not produced a vector yet. Stored chunks record their
    # actual model and dimension, and queries are validated against those.
    embedding_dimension: int = 2048

    fallback_provider: Optional[str] = None
    fallback_api_key: Optional[str] = None
    fallback_model: Optional[str] = None

    provider_openai_compatible_url: Optional[str] = None
    provider_openai_compatible_api_key: Optional[str] = None
    provider_openai_compatible_model: Optional[str] = None
    provider_openai_compatible_name: Optional[str] = None

    vector_store_path: str = "./data/vectors_new"
    collection_name: str = "ethiosci_curriculum"
    store_backend: str = "pgvector"  # always pgvector
    # Master switch for reranking. Defaults off because the deployed image omits
    # sentence-transformers/torch (512 MB host budget); enable only when a backend
    # is available (local dependency, or JINA_API_KEY for the hosted path).
    enable_reranker: bool = False

    # File storage for workspace uploads (LocalFileStorage on disk by default).
    # "s3" uses the S3-compatible adapter (MinIO/AWS) via httpx + SigV4.
    storage_backend: str = "local"
    s3_endpoint_url: str = ""
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"

    gemini_api_key: str = ""
    groq_api_key: str = ""
    azure_speech_key: str = ""
    azure_speech_region: str = ""
    addis_api_key: str = ""
    addis_base_url: str = "https://api.addisassistant.com"
    # Canonical ADDIS_AI_* aliases (issue #102). The legacy ADDIS_* keys are
    # still honored so existing deployments/tests keep working.
    addis_ai_api_key: str = ""
    addis_ai_base_url: Optional[str] = None
    addis_ai_chat_model: str = "Addis-፩-አሌፍ"
    addis_ai_target_language: str = "am"  # "am" (Amharic) or "om" (Afaan Oromo)
    addis_ai_realtime_url: str = "wss://relay.addisassistant.com/ws"
    addis_ai_realtime_model: str = "አሌፍ-1.2-realtime-audio"
    addis_stt_language: Optional[str] = None  # None = auto-detect (am/om/en)
    addis_tts_voice_am: str = "am-hamen"
    addis_tts_voice_om: str = "om-bikila"
    addis_tts_output_format: str = "mp3_44100"  # mp3_44100 | wav_44100 | pcm_16000
    whisper_model: str = "base"

    # edge-tts voice mapping (env-tunable; see .env.example)
    edge_tts_en_voice: str = "en-US-AriaNeural"  # was en-US-JennyNeural (poor accent)
    edge_tts_am_voice: str = "am-ET-AmehaNeural"
    edge_tts_rate: str = "+0%"
    edge_tts_pitch: str = "+0Hz"
    edge_tts_volume: str = "+0%"

    dashboard_url: str = "http://localhost:3000"
    api_base_url: str = "http://localhost:8000"

    # Clerk auth — frontend API base (e.g. https://my-app.clerk.accounts.dev).
    # Used to fetch the JWKS and to verify the token issuer.
    clerk_frontend_api: str = ""

    # Role-first signup (ADR-0013): learners younger than this need a parent
    # email for consent; their account stays inactive until consent is granted.
    min_self_consent_age: int = 13
    # TTL of the signed pre-auth signup-intent cookie (role/DOB/ToS), seconds.
    signup_intent_ttl_seconds: int = 1800

    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_image_model: str = "@cf/black-forest-labs/flux-1-schnell"

    email_host: str = ""
    email_port: int = 587
    email_user: str = ""
    email_password: str = ""
    email_from: str = "noreply@ethiobio.com"
    email_use_tls: bool = True
    internal_api_key: str = ""

    # Guardrail settings
    rate_limit_enabled: bool = True
    rate_limit_user_max: int = 60
    rate_limit_user_window: int = 60
    rate_limit_ip_max: int = 120
    rate_limit_ip_window: int = 60
    rate_limit_global_max: int = 1000
    rate_limit_global_window: int = 60

    input_sanitize_enabled: bool = True
    input_max_length: int = 2000

    prompt_injection_enabled: bool = True
    prompt_injection_threshold: float = 0.7

    output_toxicity_enabled: bool = True
    output_pii_detection_enabled: bool = True
    output_topic_enforcement_enabled: bool = True

    tool_guard_enabled: bool = True

    drift_monitor_enabled: bool = True
    drift_monitor_window: int = 1000
    drift_alert_threshold: float = 0.05

    # Observability settings
    otel_service_name: str = "ethiosci"
    otel_endpoint: Optional[str] = None
    otel_traces_sampling_rate: float = 1.0
    sentry_dsn: Optional[str] = None  # Sentry free tier (https://sentry.io)

    observability_metrics_enabled: bool = True
    observability_health_enabled: bool = True
    observability_alerting_enabled: bool = True

    eval_enabled: bool = True
    eval_sampling_rate: float = 0.15
    eval_judge_model: str = "gpt-4o-mini"
    eval_drift_threshold: float = 0.10

    # LangSmith (https://smith.langchain.com) — agent tracing & evaluation
    langsmith_api_key: Optional[str] = None
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_project: str = "ethiosci"
    langsmith_tracing_enabled: bool = False
    langsmith_sampling_rate: float = 0.1
    langsmith_workspace_id: Optional[str] = None  # org-scoped API keys

    telegram_voice_max_size: int = 20_971_520  # 20 MB (Telegram voice file limit)
    # API voice endpoints have provider-specific limits (Addis STT is 10 MB)
    # and a cap on paid TTS input length consistent with Telegram MAX_TTS_LENGTH.
    voice_api_max_upload_bytes: int = 10_485_760
    voice_tts_max_chars: int = 2000
    audio_storage_path: str = "./data/audio_recordings"
    audio_retention_days: int = 90

    voice_turn_enabled: bool = False  # Feature flag: single-tap voice conversation (Phase 2)

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
        "extra": "ignore",
    }


settings = Settings()


def get_addis_api_key() -> str:
    """Resolve the Addis AI API key across legacy and canonical env names."""
    return settings.addis_ai_api_key or settings.addis_api_key or ""


def get_addis_base_url() -> str:
    """Resolve the Addis AI REST base URL."""
    return (
        settings.addis_ai_base_url or settings.addis_base_url or "https://api.addisassistant.com"
    ).rstrip("/")
