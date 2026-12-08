import asyncio
import json
from typing import Annotated

from anyio import to_thread
from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.services.voice_service import MIME_EXT, VoiceService


async def get_voice(request: Request, user: CurrentUser):
    request.app.state.voice_limit.record(user.id)
    return request.app.state.voice


Voice = Annotated[VoiceService, Depends(get_voice)]
router = APIRouter(prefix="/voice", tags=["voice"])


@router.get("/config")
async def config(voice: Voice):
    return voice.config()


@router.post(
    "/asr",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["audio"],
                        "properties": {"audio": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def asr(request: Request, voice: Voice):
    if (
        request.headers.get("content-type", "").split(";")[0].lower()
        != "multipart/form-data"
    ):
        raise AppError(400, "VALIDATION_ERROR", "需要 multipart/form-data 音频")
    limit = voice.settings.voice_asr_max_bytes
    body_limit = limit + 16 * 1024  # Include bounded multipart framing.

    async def bounded_stream():
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > body_limit:
                raise MultiPartException("oversize")
            yield chunk

    parser = MultiPartParser(
        request.headers, bounded_stream(), max_files=1, max_fields=0
    )
    parser.spool_max_size = body_limit
    try:
        form = await parser.parse()
    except MultiPartException:
        raise AppError(
            400, "VALIDATION_ERROR", "录音上传格式无效或超过大小上限"
        ) from None
    try:
        audio = form.get("audio")
        if not isinstance(audio, UploadFile) or not audio.size or audio.size > limit:
            raise AppError(400, "VALIDATION_ERROR", "录音为空或超过大小上限")
        mime = (audio.content_type or "").partition(";")[0].strip().lower()
        if mime not in MIME_EXT:
            raise AppError(400, "VALIDATION_ERROR", "不支持的录音格式")
        return await voice.transcribe(await audio.read(), mime)
    finally:
        await form.close()


class SpeechRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200000)
    sanitize: bool = True


@router.post("/tts", responses={200: {"content": {"audio/mpeg": {}}}})
async def tts(body: SpeechRequest, voice: Voice):
    return await voice.speak(body.text, body.sanitize)


IDLE_SECONDS = 30 * 60
MAX_FRAME_BYTES = 64 * 1024


@router.post("/wake/ticket")
async def wake_ticket(request: Request, user: CurrentUser):
    state = request.app.state
    if not state.voice.settings.voice_enabled or not state.voice.kws.available:
        raise AppError(503, "VOICE_KWS_UNAVAILABLE", "实时唤醒服务未启用")
    state.wake_limit.record(user.id)
    return {
        "ticket": state.wake.issue(user.id),
        "expires_in": 30,
        "sample_rate": 16000,
        "channels": 1,
        "encoding": "pcm_s16le",
    }


@router.websocket("/wake/ws")
async def wake_socket(ws: WebSocket, ticket: str = ""):
    state = ws.app.state
    user = state.wake.consume(ticket)
    # Browsers can receive application close codes only after the upgrade.
    await ws.accept()
    if user is None:
        await ws.close(4401)
        return
    active = state.wake.active
    previous = active.get(user)
    active[user] = ws
    session = None
    try:
        if previous is not None:
            await previous.close(4409)
        session = await to_thread.run_sync(state.voice.kws.open_session)
        if active.get(user) is not ws:
            return
        await ws.send_json(
            {"type": "ready", "wake_words": state.voice.config()["wake_words"]}
        )
        while active.get(user) is ws:
            msg = await asyncio.wait_for(ws.receive(), IDLE_SECONDS)
            if msg["type"] == "websocket.disconnect" or active.get(user) is not ws:
                break
            chunk = msg.get("bytes")
            if chunk is not None:
                if not chunk or len(chunk) % 2 or len(chunk) > MAX_FRAME_BYTES:
                    await ws.close(1009 if len(chunk) > MAX_FRAME_BYTES else 1003)
                    break
                keyword = await to_thread.run_sync(session.accept_pcm16, chunk)
                if keyword and active.get(user) is ws:
                    await ws.send_json({"type": "wake", "keyword": keyword})
            else:
                raw = msg.get("text", "")
                if len(raw.encode("utf8")) > MAX_FRAME_BYTES:
                    await ws.close(1009)
                    break
                try:
                    control = json.loads(raw)
                except (ValueError, RecursionError):
                    control = None
                if control == {"type": "reset"}:
                    session.reset()
                elif control == {"type": "ping"}:
                    await ws.send_json({"type": "pong"})
                else:
                    await ws.send_json(
                        {
                            "type": "error",
                            "code": "INVALID_CONTROL",
                            "message": "无效的唤醒控制消息",
                        }
                    )
    except TimeoutError:
        if active.get(user) is ws:
            await ws.close(1001)
    except WebSocketDisconnect:
        pass
    except (ImportError, RuntimeError, ValueError, OSError):
        if active.get(user) is ws:
            await ws.close(1011)
    finally:
        if active.get(user) is ws:
            del active[user]
        if session is not None:
            session.close()
