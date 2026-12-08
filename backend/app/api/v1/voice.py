from typing import Annotated

from fastapi import APIRouter, Depends, Request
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
