from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class GeminiSettings(BaseSettings):
    api_key: str = Field(..., alias="GEMINI_API_KEY")

    llm_model: str = Field("gemini-2.5-flash", alias="GEMINI_LLM_MODEL")
    llm_fallback_models: str = Field(
        default="gemini-2.0-flash-lite,gemini-2.0-flash,gemini-1.5-flash,gemini-1.5-flash-8b",
        alias="GEMINI_LLM_FALLBACK_MODELS",
    )

    tts_model: str = Field("gemini-2.5-flash-preview-tts", alias="GEMINI_TTS_MODEL")
    tts_fallback_models: str = Field(
        default="gemini-2.0-flash-preview-tts",
        alias="GEMINI_TTS_FALLBACK_MODELS",
    )

    tts_voice: str = Field("Charon", alias="GEMINI_TTS_VOICE")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def get_llm_models(self) -> list[str]:
        fallbacks = [m.strip() for m in self.llm_fallback_models.split(",") if m.strip()]
        return [self.llm_model] + fallbacks

    def get_tts_models(self) -> list[str]:
        fallbacks = [m.strip() for m in self.tts_fallback_models.split(",") if m.strip()]
        return [self.tts_model] + fallbacks


class AudioSettings(BaseSettings):
    sample_rate: int = Field(24000, alias="AUDIO_SAMPLE_RATE")
    channels: int = Field(1, alias="AUDIO_CHANNELS")
    sample_width: int = Field(2, alias="AUDIO_SAMPLE_WIDTH")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


class AppSettings(BaseSettings):
    host: str = Field("0.0.0.0", alias="APP_HOST")
    port: int = Field(8000, alias="APP_PORT")
    debug: bool = Field(True, alias="APP_DEBUG")
    data_dir: str = Field("/app/data", alias="APP_DATA_DIR")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


class Settings(BaseSettings):
    gemini: GeminiSettings = GeminiSettings()
    audio: AudioSettings = AudioSettings()
    app: AppSettings = AppSettings()

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
