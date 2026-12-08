"""Audio providers operate on in-memory clips. Diagnosis uses the session API."""

import logging
import re
from contextlib import AsyncExitStack
from time import monotonic
from urllib.parse import urlsplit

import httpx
from openai import APIConnectionError, APIError, APIStatusError, AsyncOpenAI
from starlette.responses import StreamingResponse
from tuagent.redaction import redact_text

from app.core.config import Settings
from app.core.errors import AppError
from app.services.local_sherpa_asr import LocalSherpaASRProvider
from app.services.local_sherpa_kws import LocalSherpaKWSProvider
from app.services.speech_sanitizer import sanitize_for_speech

logger = logging.getLogger(__name__)

DIGITS = str.maketrans("零〇一二两三四五六七八九", "001223456789")
UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
MIME_EXT = {
    "audio/wav": "wav",
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mpeg": "mp3",
}


def normalize_transcript(text: str) -> str:
    def code(match):
        number = match[2].replace(" ", "").translate(DIGITS)
        if any(unit in number for unit in UNITS):
            total = section = digit = 0
            for ch in number:
                if ch.isdigit():
                    digit = int(ch)
                elif ch == "万":
                    total += (section + digit or 1) * 10000
                    section = digit = 0
                else:
                    section += (digit or 1) * UNITS[ch]
                    digit = 0
            number = str(total + section + digit).zfill(5)
        return match[1].upper() + number if len(number) == 5 else match[0]

    text = re.sub(
        r"(?i)(?<![a-z])([fa])\s*([0-9零〇一二两三四五六七八九十百千万](?: *[0-9零〇一二两三四五六七八九十百千万])*)",
        code,
        text,
    )
    text = re.sub(
        r"([一二两三四1-4])\s*号\s*(?:变频)?电机",
        lambda m: f"{m[1].translate(DIGITS)}# 变频电机",
        text,
    )
    return re.sub(r"(?i)G\s*一二零", "G120", text).strip()


class AudioProvider:
    def __init__(self, key, url, timeout, model, secrets):
        self._client = None
        self.secrets = secrets
        self.key = key
        self.url = url
        self.timeout = timeout
        self.model = model

    @property
    def available(self):
        return bool(self.key)

    def upstream_error(self, operation, exc):
        status = exc.status_code if isinstance(exc, APIStatusError) else None
        label = "语音识别" if operation == "ASR" else "语音合成"
        prefix = f"VOICE_{operation}"
        if status in (401, 403):
            error = AppError(
                502,
                prefix + "_AUTH_FAILED",
                "语音服务认证失败，请检查后端语音 API Key 配置",
            )
        elif status == 402:
            error = AppError(
                502,
                prefix + "_QUOTA_EXHAUSTED",
                "语音服务账户余额不足或免费额度不可用，请检查余额或更换语音提供方",
            )
        elif status == 429:
            retry = exc.response.headers.get("Retry-After", "")
            error = AppError(
                429,
                "RATE_LIMITED",
                "上游语音服务请求过于频繁，请稍后重试",
                headers={
                    "Retry-After": retry if re.fullmatch(r"[0-9]{1,6}", retry) else "1"
                },
            )
        elif isinstance(exc, (APIConnectionError, httpx.TransportError)) or status in (
            408,
            504,
        ):
            error = AppError(504, prefix + "_TIMEOUT", label + "超时，请重试")
        else:
            error = AppError(502, prefix + "_FAILED", label + "失败，请重试")
        origin = urlsplit(self.url)
        host = origin.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        if origin.port is not None:
            host += f":{origin.port}"
        logger.warning(
            "voice_upstream_error",
            extra={
                "event": "voice_upstream_error",
                "error_code": error.code,
                "status_code": status,
                "provider": "openai",
                "model": redact_text(self.model, self.secrets),
                "service_origin": redact_text(
                    f"{origin.scheme}://{host}", self.secrets
                ),
            },
        )
        return error

    def client(self):
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.key, base_url=self.url, timeout=self.timeout, max_retries=0
            )
        return self._client

    async def aclose(self):
        if self._client is not None:
            await self._client.close()
            self._client = None


class OpenAICompatibleASRProvider(AudioProvider):
    async def transcribe(self, audio, mime):
        try:
            result = await self.client().audio.transcriptions.create(
                model=self.model, file=(f"clip.{MIME_EXT[mime]}", audio, mime)
            )
            return result.text
        except APIError as exc:
            raise self.upstream_error("ASR", exc) from None


class SpeechStream(StreamingResponse):
    """Release the upstream HTTP stream even on downstream disconnect."""

    def __init__(self, chunks, stack):
        super().__init__(
            chunks,
            media_type="audio/mpeg",
            headers={"Cache-Control": "no-store"},
        )
        self.stack = stack

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.stack.aclose()


class OpenAICompatibleTTSProvider(AudioProvider):
    async def speak(self, text, voice):
        async with AsyncExitStack() as stack:
            client = self.client()
            response = await stack.enter_async_context(
                client.audio.speech.with_streaming_response.create(
                    model=self.model, input=text, voice=voice, response_format="mp3"
                )
            )

            async def chunks():
                try:
                    async for chunk in response.iter_bytes():
                        yield chunk
                except httpx.TransportError as exc:
                    raise self.upstream_error("TTS", exc) from None

            return SpeechStream(chunks(), stack.pop_all())


class VoiceService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.kws = LocalSherpaKWSProvider(settings)
        shared = settings.voice_api_key.get_secret_value()
        secrets = settings.observation_secrets()
        if settings.voice_asr_provider == "local_sherpa":
            self.asr = LocalSherpaASRProvider(
                settings.voice_local_asr_model_dir, settings.voice_local_asr_num_threads
            )
        else:
            self.asr = OpenAICompatibleASRProvider(
                settings.voice_asr_api_key.get_secret_value() or shared,
                settings.voice_asr_base_url or settings.voice_base_url,
                settings.voice_asr_timeout_seconds,
                settings.voice_asr_model,
                secrets,
            )
        self.tts = OpenAICompatibleTTSProvider(
            settings.voice_tts_api_key.get_secret_value() or shared,
            settings.voice_tts_base_url or settings.voice_base_url,
            settings.voice_tts_timeout_seconds,
            settings.voice_tts_model,
            secrets,
        )

    async def preload(self):
        if self.settings.voice_enabled and self.settings.voice_local_preload:
            providers = [self.kws]
            if isinstance(self.asr, LocalSherpaASRProvider):
                providers.append(self.asr)
            for provider in providers:
                if provider.available:
                    try:
                        await provider.preload()
                    except (AppError, OSError, RuntimeError, ValueError, ImportError):
                        logger.warning("本地语音模型预热失败，请检查模型配置")

    async def aclose(self):
        if isinstance(self.asr, AudioProvider):
            await self.asr.aclose()
        await self.tts.aclose()

    @property
    def tts_available(self):
        return (
            self.settings.voice_enabled
            and self.settings.voice_tts_enabled
            and self.tts.available
        )

    def config(self):
        enabled = self.settings.voice_enabled
        return {
            "enabled": enabled,
            "asr_provider": self.settings.voice_asr_provider,
            "kws_mode": "server_ws" if enabled and self.kws.available else "server_asr",
            "asr_available": enabled and self.asr.available,
            "tts_mode": "server" if self.tts_available else "disabled",
            "wake_words": ["你好小图", "小图小图"],
            "max_audio_bytes": self.settings.voice_asr_max_bytes,
        }

    async def transcribe(self, audio, mime):
        if not self.settings.voice_enabled or not self.asr.available:
            raise AppError(503, "VOICE_ASR_UNAVAILABLE", "语音识别服务未启用")
        start = monotonic()
        raw = await self.asr.transcribe(audio, mime)
        return {
            "text": normalize_transcript(raw),
            "raw_text": raw,
            "duration_ms": round((monotonic() - start) * 1000),
        }

    async def speak(self, text, sanitize):
        if not self.tts_available:
            raise AppError(503, "VOICE_TTS_UNAVAILABLE", "服务端播报未启用")
        spoken = sanitize_for_speech(text) if sanitize else text.strip()
        if not spoken or len(spoken) > self.settings.voice_tts_max_chars:
            raise AppError(400, "VALIDATION_ERROR", "播报文本为空或超过长度上限")
        try:
            return await self.tts.speak(spoken, self.settings.voice_tts_voice)
        except APIError as exc:
            raise self.tts.upstream_error("TTS", exc) from None
