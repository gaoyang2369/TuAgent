"""Explicit opt-in live acceptance. Uses configured services and deletes only its own user.

Run with backend/.venv Python from the repository root. Requires reportlab and
frontend Playwright Chromium; starts/stops its own backend and Vite preview.
No credentials, tokens or raw service responses are written to evidence files.
"""

import argparse
import asyncio
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def emit(event, **data):
    print(json.dumps({"event": event, **data}, ensure_ascii=True), flush=True)


def serve():
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(
            "app.main:create_app",
            factory=True,
            host="127.0.0.1",
            port=8000,
            access_log=False,
            log_level="warning",
        )
    )

    def stop_on_input():
        sys.stdin.readline()
        server.should_exit = True

    threading.Thread(target=stop_on_input, daemon=True).start()
    server.run()


def port_open(port):
    with socket.socket() as connection:
        return connection.connect_ex(("127.0.0.1", port)) == 0


def wait_http(url, process):
    import httpx

    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError("Acceptance service exited before readiness")
        try:
            if httpx.get(url, timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError("Acceptance service readiness timed out")


def create_pdf(path):
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject
    from reportlab.pdfgen.canvas import Canvas

    output = io.BytesIO()
    canvas = Canvas(output, pagesize=(612, 792), pageCompression=0)
    canvas.setTitle("SINAMICS G120 - synthetic acceptance manual")
    canvas.setFont("Helvetica-Bold", 16)
    canvas.drawString(40, 750, "SINAMICS G120 - ACCEPTANCE TEST ONLY")
    canvas.setFont("Courier", 10)
    lines = [
        "Synthetic document. Not a manufacturer service manual.",
        "4.2 List of faults and alarms",
        "F30002   Power unit: DC link overvoltage",
        "Cause    The DC link voltage is too high.",
        "Remedy   Check supply voltage and braking configuration.",
    ]
    for index, line in enumerate(lines):
        canvas.drawString(40, 718 - index * 24, line)
    canvas.showPage()
    canvas.setFont("Helvetica", 14)
    canvas.drawString(40, 750, "Acceptance test - PDF Range and page navigation")
    canvas.save()
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(output.getvalue())))
    # Real valid uncompressed content large enough to exercise PDF.js Range.
    page = writer.pages[0]
    stream = DecodedStreamObject()
    stream.set_data(page.get_contents().get_data() + b"\n% range padding\n" * 16000)
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    assert "F30002" in PdfReader(path).pages[0].extract_text()


async def cleanup(settings, username, email):
    from sqlalchemy import delete, func, select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.core.database import business_engine
    from app.models.tables import (
        DiagnosisRecord,
        Manual,
        ManualJob,
        Message,
        RefreshToken,
        RunTrace,
        Session,
        User,
        UserDeviceAssignment,
    )

    engine = business_engine(settings.business_url)
    try:
        async with async_sessionmaker(engine)() as db:
            user = await db.scalar(
                select(User).where(User.username == username, User.email == email)
            )
            if user is None:
                emit("cleanup", registered=False)
                return
            user_id = user.id
            session_ids = list(
                await db.scalars(select(Session.id).where(Session.user_id == user_id))
            )
            await db.execute(
                delete(User).where(
                    User.id == user_id, User.username == username, User.email == email
                )
            )
            await db.commit()
            counts = {}
            for model in [
                User,
                Session,
                RefreshToken,
                UserDeviceAssignment,
                RunTrace,
                DiagnosisRecord,
                Manual,
                ManualJob,
            ]:
                column = (
                    model.id
                    if model is User
                    else model.owner_id
                    if model is Manual
                    else model.user_id
                )
                counts[model.__tablename__] = await db.scalar(
                    select(func.count()).select_from(model).where(column == user_id)
                )
            counts["messages"] = await db.scalar(
                select(func.count())
                .select_from(Message)
                .where(Message.session_id.in_(session_ids))
            )
            assert all(n == 0 for n in counts.values()), "Cascade cleanup incomplete"
            base = (settings.storage_dir / "manuals" / "users").resolve()
            target = (base / user_id).resolve()
            # Exact generated account directory; never follow a path outside this scope.
            assert target.parent == base and target.name == user_id
            if target.exists():
                shutil.rmtree(target)
            assert not target.exists()
            emit("cleanup", remaining_rows=counts, private_directory_removed=True)
    finally:
        await engine.dispose()


async def grant_demo_device(settings, username, email, user_id):
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.core.database import business_engine
    from app.models.tables import User, UserDeviceAssignment

    engine = business_engine(settings.business_url)
    try:
        async with async_sessionmaker(engine).begin() as db:
            # Match the newly registered, random fixture identity and original role.
            user = (await db.scalars(select(User).where(
                User.id == user_id, User.username == username, User.email == email, User.role == "guest"
            ).with_for_update())).one()
            user.role = "engineer"
            db.add(UserDeviceAssignment(user_id=user.id, table_name="sim_f30002_overvoltage"))
    finally:
        await engine.dispose()


async def run_browser(settings, payload):
    process = await asyncio.create_subprocess_exec(
        shutil.which("node"), str(ROOT / "frontend/e2e/live-acceptance.mjs"),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, cwd=ROOT / "frontend",
    )
    try:
        async with asyncio.timeout(1200):
            process.stdin.write(json.dumps(payload).encode())
            await process.stdin.drain()
            process.stdin.close()
            async for line in process.stdout:
                event = json.loads(line)
                if event.get("event") == "registered_and_logged_in":
                    await grant_demo_device(settings, payload["username"], payload["email"], event["user_id"])
                print(line.decode().rstrip(), flush=True)
            if await process.wait():
                raise RuntimeError("Browser acceptance failed")
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


def main():
    from app.core.config import Settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", action="store_true", help="Run live writes and a configured model call"
    )
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.serve:
        serve()
        return
    if not args.run:
        parser.error("Explicit --run is required")
    if any(port_open(port) for port in (8000, 4173)):
        raise RuntimeError(
            "Ports 8000/4173 must be free; existing services will not be stopped"
        )
    os.chdir(ROOT / "backend")
    settings = Settings()
    username = "phase5_" + uuid4().hex[:16]
    email = username + "@example.com"
    backend = preview = None
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    temporary_store = tempfile.TemporaryDirectory(prefix="tuagent-acceptance-")
    temporary = temporary_store.name
    try:
        pdf = Path(temporary) / "SINAMICS_acceptance_test.pdf"
        create_pdf(pdf)
        # Logs stay in the OS temp directory, are not published, and are removed.
        with (
            (Path(temporary) / "backend.log").open(
                "w", encoding="utf-8"
            ) as backend_log,
            (Path(temporary) / "preview.log").open(
                "w", encoding="utf-8"
            ) as preview_log,
        ):
            backend = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--serve"],
                stdin=subprocess.PIPE,
                stdout=backend_log,
                stderr=subprocess.STDOUT,
                env=env,
            )
            wait_http("http://127.0.0.1:8000/api/v1/health", backend)
            preview = subprocess.Popen(
                [
                    shutil.which("node"),
                    str(ROOT / "frontend/node_modules/vite/bin/vite.js"),
                    "preview",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "4173",
                    "--strictPort",
                ],
                cwd=ROOT / "frontend",
                stdout=preview_log,
                stderr=subprocess.STDOUT,
                env=env,
            )
            wait_http("http://127.0.0.1:4173/api/v1/health", preview)
            emit(
                "services_ready",
                model_configured=bool(settings.llm_api_key.get_secret_value()),
            )
            payload = {
                "username": username,
                "email": email,
                "password": secrets.token_urlsafe(24),
                "pdf": str(pdf),
                "model": bool(settings.llm_api_key.get_secret_value()),
                "assets": str(ROOT / "docs/assets"),
            }
            asyncio.run(run_browser(settings, payload))
    finally:
        if preview is not None and preview.poll() is None:
            preview.terminate()
            preview.wait(timeout=15)
        if backend is not None and backend.poll() is None:
            backend.stdin.write(b"stop\n")
            backend.stdin.flush()
            try:
                backend.wait(timeout=180)
            except subprocess.TimeoutExpired:
                backend.terminate()
                backend.wait(timeout=15)
                emit("forced_backend_stop", reason="graceful shutdown timeout")
        asyncio.run(cleanup(settings, username, email))
        assert not any(port_open(port) for port in (8000, 4173)), (
            "Acceptance port still open"
        )
        emit("ports_released", ports=[8000, 4173])
        temporary_store.cleanup()


if __name__ == "__main__":
    main()
