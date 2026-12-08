"""Phase 5 route coverage and deployment-facing response guarantees."""

import re

import pytest
from pydantic import ValidationError
from test_auth_and_isolation import account, bearer

from app.core.config import Settings


async def test_every_business_route_requires_authentication(app, client):
    public = {
        ("GET", "/api/v1/health"),
        ("POST", "/api/v1/auth/register"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/refresh"),
    }
    seen = set()
    engineer = bearer(await account(client, "route_auditor"))
    for path, operations in app.openapi()["paths"].items():
        for method, operation in operations.items():
            key = (method.upper(), path)
            if key in public:
                seen.add(key)
            else:
                assert {"HTTPBearer": []} in operation["security"], key
                target = re.sub(r"\{[^}]+\}", "unknown", path).removeprefix("/api/v1/")
                body = (
                    {
                        "files": {
                            "file": ("test.pdf", b"%PDF-test", "application/pdf")
                        },
                        "data": {
                            "document_number": "test",
                            "edition": "2026",
                            "device_series": "G120_SIM",
                            "control_units": "CU240E-2",
                            "firmware_versions": "V4.7",
                        },
                    }
                    if "multipart/form-data"
                    in operation.get("requestBody", {}).get("content", {})
                    else {}
                )
                response = await client.request(method, target, **body)
                assert response.status_code == 401, key
                if path.startswith("/api/v1/admin/"):
                    response = await client.request(method, target, headers=engineer)
                    assert response.status_code == 403, key
    assert seen == public


def test_wildcard_cors_and_short_jwt_rejected(db_url):
    for origin in ["*", "https://*.example.com"]:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, cors_origins=[origin])
    with pytest.raises(ValidationError):
        Settings(_env_file=None, jwt_secret_key="short")


async def test_cors_exposes_download_filename_and_rejects_foreign_origin(client):
    allowed = await client.get("health", headers={"Origin": "http://localhost:5173"})
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    exposed = allowed.headers["access-control-expose-headers"].lower()
    assert "content-disposition" in exposed and "content-range" in exposed
    denied = await client.options(
        "sessions",
        headers={
            "Origin": "https://untrusted.example.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization,Content-Type",
        },
    )
    assert denied.status_code == 400
    assert "access-control-allow-origin" not in denied.headers
