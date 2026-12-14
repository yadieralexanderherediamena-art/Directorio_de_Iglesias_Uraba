from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./iglesias_local.db"
    secret_key: str = "dev-only-change-in-production-min-32-chars"
    access_token_expire_minutes: int = 480
    superadmin_email: str = "admin@iglesiasuraba.co"
    superadmin_password: str = "Admin12345!"
    monthly_price_cop: int = 100000
    payment_nequi_number: str = "300 000 0000"
    payment_bank_info: str = "Bancolombia Ahorros #000-000000-00"
    admin_whatsapp: str = "573000000000"
    app_base_url: str = "http://localhost:8000"
    wompi_public_key: str = "pub_test_placeholder"
    wompi_integrity_secret: str = "test_integrity_placeholder"
    wompi_events_secret: str = "test_events_placeholder"
    google_client_id: str = ""
    google_client_secret: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()