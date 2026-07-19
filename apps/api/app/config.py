from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Bike Art API"
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:3001"]
    database_url: str = "postgresql://bike_art:bike_art@localhost:5432/bike_art"
    routing_provider: str = "valhalla"
    valhalla_url: str = "https://valhalla1.openstreetmap.de"
    valhalla_timeout_seconds: float = 8.0
    overpass_url: str = "https://z.overpass-api.de/api/interpreter"
    overpass_timeout_seconds: float = 25.0

    model_config = SettingsConfigDict(env_file=".env", env_prefix="BIKE_ART_")


settings = Settings()
