import os

SQLALCHEMY_DATABASE_URI = os.getenv(
    "SQLALCHEMY_DATABASE_URI",
    "sqlite:////app/superset_home/superset.db",
)

SECRET_KEY = os.getenv(
    "SUPERSET_SECRET_KEY",
    "finopsflow-development-secret-change-me",
)

FEATURE_FLAGS = {
    "ENABLE_TEMPLATE_PROCESSING": True,
}

CACHE_CONFIG = {
    "CACHE_TYPE": "RedisCache",
    "CACHE_DEFAULT_TIMEOUT": 300,
    "CACHE_KEY_PREFIX": "finopsflow",
    "CACHE_REDIS_URL": os.getenv("REDIS_URL", "redis://redis:6379/0"),
}

DATA_CACHE_CONFIG = CACHE_CONFIG
