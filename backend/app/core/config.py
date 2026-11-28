from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """
    QueryShark Application Settings and Environment Configuration.
    Loads configurations from environment variables or the root .env file.
    """
    PROJECT_NAME: str = "QueryShark"
    API_V1_STR: str = "/api/v1"
    
    # MySQL Database Connection Details
    MYSQL_HOST: str = "localhost"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = ""
    MYSQL_DATABASE: str = "queryshark_db"
    
    # Query Profiling & Thresholding
    SLOW_QUERY_THRESHOLD_MS: float = 100.0
    DB_POOL_NAME: str = "queryshark_pool"
    DB_POOL_SIZE: int = 20

    # Data Retention
    RETENTION_DAYS: int = 8
    CLEANUP_BATCH_SIZE: int = 10000
    CLEANUP_INTERVAL_SECONDS: int = 3600

    model_config = SettingsConfigDict(
        env_file=ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True
    )

settings = Settings()