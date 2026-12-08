"""Offline structural checks; not a substitute for Docker build or nginx -t.

Run with backend/.venv Python after installing deploy/requirements-validation.txt.
No .env files or service credentials are read.
"""

import ast
import fnmatch
import json
import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def main():
    compose = yaml.safe_load(read("docker-compose.yml"))
    services = compose["services"]
    assert set(services) == {"backend", "frontend", "mysql"}
    assert services["mysql"]["image"] == "mysql:8.0"
    assert services["mysql"]["profiles"] == ["mysql"]
    assert "ports" not in services["mysql"] and "ports" not in services["backend"]
    assert services["frontend"]["ports"] == ["${HTTP_PORT:-8080}:80"]
    assert (
        services["frontend"]["depends_on"]["backend"]["condition"] == "service_healthy"
    )
    assert "tuagent_storage:/app/storage" in services["backend"]["volumes"]
    assert "tuagent_mysql:/var/lib/mysql" in services["mysql"]["volumes"]
    config = ast.parse(read("backend/app/core/config.py"))
    fields = {
        field.target.id.upper()
        for cls in config.body
        if isinstance(cls, ast.ClassDef)
        for field in cls.body
        if isinstance(field, ast.AnnAssign)
        and isinstance(field.target, ast.Name)
        and field.target.id != "model_config"
    }
    environment = services["backend"]["environment"]
    assert set(environment) <= fields, set(environment) - fields
    assert environment["ENABLE_RUN_FLIGHT_RECORDER"] == "${ENABLE_RUN_FLIGHT_RECORDER:-false}"
    rules = yaml.safe_load(read("deploy/alerts.yml"))["groups"][0]["rules"]
    assert {rule["alert"] for rule in rules} == {
        "TuAgentHighRunFailureRate", "TuAgentSlowModelTurns",
        "TuAgentTelemetryQueryTimeouts", "TuAgentDailyEstimatedCost",
    }
    assert environment["STORAGE_DIR"] == "/app/storage"
    assert environment["DEFAULT_MANUAL_INDEX_DIR"].startswith("/app/storage/")
    assert environment["CORS_ORIGINS"] == "${CORS_ORIGINS:-[]}"
    template = dict(
        line.split("=", 1)
        for line in read(".env.docker.example").splitlines()
        if line and not line.startswith("#")
    )
    references = set(re.findall(r"(?<!\$)\$\{([A-Z_]+)", read("docker-compose.yml")))
    assert references <= template.keys(), references - template.keys()
    voice_fields = {key for key in fields if key.startswith("VOICE_")}
    assert voice_fields <= environment.keys(), voice_fields - environment.keys()
    assert voice_fields <= template.keys(), voice_fields - template.keys()
    assert services["backend"]["build"]["args"]["INSTALL_LOCAL_VOICE"] == "${INSTALL_LOCAL_VOICE:-false}"
    assert template["INSTALL_LOCAL_VOICE"] == "false"
    assert template["COMPOSE_PROFILES"] == "mysql"
    assert all(
        template[key] == ""
        for key in (
            "JWT_SECRET_KEY",
            "MYSQL_PASSWORD",
            "MYSQL_ROOT_PASSWORD",
            "LLM_API_KEY",
            "METRICS_TOKEN",
            "TELEMETRY_MYSQL_PASSWORD",
        )
    )
    dockerignore = read(".dockerignore").splitlines()

    def ignored(name):
        return any(
            fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch("/" + name, pattern)
            for pattern in dockerignore
            if pattern and not pattern.startswith("#")
        )

    for secret in [
        ".env",
        ".env.local",
        ".env.docker",
        "backend/.env",
        "backend/.env copy.example",
        "backend/.venv",
        "frontend/node_modules",
        "storage",
        "backup.db",
        "data.sqlite3",
    ]:
        assert ignored(secret), secret
    for name in ("backend", "frontend"):
        build = services[name]["build"]
        assert build["context"] == "."
        dockerfile = read(build["dockerfile"])
        for source, destination in re.findall(
            r"^COPY (?!-)(\S+)\s+(\S+)\s*$", dockerfile, re.MULTILINE
        ):
            assert (ROOT / source).exists(), (name, source, destination)
            assert not ignored(source), source
        assert "HEALTHCHECK" in dockerfile and "EXPOSE" in dockerfile
    backend = read("backend/Dockerfile")
    assert "FROM python:3.12-slim" in backend
    assert "USER 10001:10001" in backend
    assert ".[chat-completions,mysql,manual,manual-vector]" in backend
    assert '"--workers"' not in backend and '"--factory"' in backend
    assert "/api/v1/health" in backend
    frontend = read("frontend/Dockerfile")
    assert "FROM node:22-alpine AS build" in frontend
    assert "FROM nginx:1.27-alpine" in frontend
    assert "npm ci" in frontend and "npm run build" in frontend
    assert "frontend/package.json frontend/package-lock.json" in frontend
    nginx = read("deploy/nginx.conf")
    for directive in [
        "proxy_pass http://backend:8000;",
        "proxy_http_version 1.1;",
        'proxy_set_header Connection "";',
        "proxy_buffering off;",
        "proxy_cache off;",
        "chunked_transfer_encoding on;",
        "proxy_read_timeout 600s;",
        "client_max_body_size 110m;",
        "proxy_set_header Range $http_range;",
        "proxy_set_header If-Range $http_if_range;",
        "try_files $uri $uri/ /index.html;",
        "expires 1y;",
        "expires -1;",
        "X-Content-Type-Options nosniff always;",
        "X-Frame-Options SAMEORIGIN always;",
        "Referrer-Policy strict-origin-when-cross-origin always;",
    ]:
        assert directive in nginx, directive
    assert nginx.count("{") == nginx.count("}")
    tracked = (
        subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        .decode()
        .split("\0")
    )
    forbidden = [
        name
        for name in tracked
        if name
        and (
            any(
                part
                in {
                    ".env",
                    ".env.local",
                    ".env.docker",
                    "node_modules",
                    "storage",
                    ".venv",
                }
                for part in Path(name).parts
            )
            or name.endswith((".db", ".sqlite3"))
        )
    ]
    assert not forbidden, forbidden
    print(
        json.dumps(
            {
                "yaml": "ok",
                "backend_environment_names": len(environment),
                "docker_contexts": "ok",
                "nginx_directives": "ok",
                "tracked_sensitive_paths": len(forbidden),
                "runtime_verified": False,
            }
        )
    )


if __name__ == "__main__":
    main()
