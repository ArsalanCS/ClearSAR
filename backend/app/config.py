from functools import lru_cache
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Inference backend: "mock" | "local"
    inference_mode: str = "mock"

    # SAR -> optical model (model/pipeline.py). The folder's bridge_config.json decides the
    # method: deterministic regressor (one UNet pass) or I2SB bridge (T-step sampling).
    hf_model_repo: str = "AliMusaRizvi/sar-to-optical-diffusion"
    # holds unet.safetensors + bridge_config.json (+ base_vae_tuned.pth for regressor_v3).
    # BRIDGE_DIR is accepted for older .env files.
    model_dir: str = Field("regressor_v3_final", validation_alias=AliasChoices("MODEL_DIR", "BRIDGE_DIR", "model_dir"))
    vae_tag: str = "adapted16_final"      # holds detail_encoder.pth (+ base_vae.pth fallback)
    base_sd_model: str = "stable-diffusion-v1-5/stable-diffusion-v1-5"
    img_size: int = 256
    # Default scene conditioning prompt (model was trained on season+terrain text).
    cond_season: str = "summer"
    cond_terrain: str = "temperate"

    # Optional HF token — only for higher download rate limits / private repos.
    hf_token: str = ""

    # Scene description after translation (model/sar_describe.py):
    #   auto  - "vlm" when inference_mode=local, else "facts"
    #   vlm   - vision-language model on SAR + translated optical (falls back to facts on error)
    #   facts - text from measured SAR statistics only (no GPU / model download)
    #   off   - no description
    describe_mode: str = "auto"
    vlm_model_id: str = "Qwen/Qwen2.5-VL-3B-Instruct"
    describe_max_new_tokens: int = 256   # Summary + Reliability is ~100 tokens

    @property
    def resolved_describe_mode(self) -> str:
        m = self.describe_mode.lower()
        if m == "auto":
            return "vlm" if self.inference_mode.lower() == "local" else "facts"
        return m

    # Server
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    storage_dir: str = "./storage"

    # Database (app/db.py). Postgres in production, SQLite file for local development.
    database_url: str = "sqlite:///./storage/clearsar.db"
    # Seeded once on startup if set (Auth module admin account).
    admin_email: str = ""
    admin_password: str = ""

    # Auth tokens (HMAC-signed). Empty = random key persisted in STORAGE_DIR/.secret_key.
    secret_key: str = ""
    token_ttl_hours: int = 12

    # UC-03: retry translation on failure / timeout
    translate_timeout_s: int = 300
    translate_max_attempts: int = 3

    # UC-08 / UC-09: datasets + evaluation
    max_dataset_mb: int = 2048
    max_dataset_pairs: int = 5000
    eval_default_samples: int = 50

    @property
    def datasets_dir(self) -> str:
        return f"{self.storage_dir.rstrip('/')}/datasets"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
