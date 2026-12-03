import pytest
from pydantic import ValidationError

from app.core.config import Settings

PRODUCTION = {
    "environment": "production",
    "app_origins": ["https://workspace.example.com"],
    "reset_public_url": "https://workspace.example.com",
    "jwt_secret": "test-signing-key-for-isolated-configuration-validation",
    "database_url": "postgresql+psycopg://pp_app:isolated-test-password@db:5432/pp_associates",
}


def test_production_configuration_accepts_an_exact_https_origin():
    settings = Settings(_env_file=None, **PRODUCTION)
    assert settings.app_origins == [settings.reset_public_url]
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert "isolated-test-password" not in repr(settings)


@pytest.mark.parametrize("changes", [
    {"app_origins": ["http://localhost:5173"], "reset_public_url": None},
    {"app_origins": ["https:///missing-host"], "reset_public_url": None},
    {"app_origins": ["https://workspace.example.com/path"], "reset_public_url": None},
    {"app_origins": ["https://a:b@workspace.example.com"], "reset_public_url": None},
    {"app_origins": ["https://workspace.example.com:invalid"], "reset_public_url": None},
    {"reset_public_url": "https://other.example.com"},
    {"jwt_secret": "short"},
    {"database_url": "postgresql+psycopg://pp_user:pp_dev_password@db:5432/pp_associates"},
    {"database_url": "postgresql+psycopg://pp_app:isolated-test-password@db:5432/"},
])
def test_production_configuration_rejects_invalid_inputs(changes):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{**PRODUCTION, **changes})
