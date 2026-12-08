"""Audio providers operate on in-memory clips. Diagnosis uses the session API."""

import re
from contextlib import AsyncExitStack
from time import monotonic

from openai import APIError, AsyncOpenAI
from starlette.responses import StreamingResponse

from app.core.config import Settings
from app.core.errors import AppError
from app.services.speech_sanitizer import sanitize_for_speech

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
    def __init__(self, key, url, timeout, model):
        self.key = key
        self.url = url
        self.timeout = timeout
        self.model = model

    def client(self):
        return AsyncOpenAI(
            api_key=self.key, base_url=self.url, timeout=self.timeout, max_retries=0
        )


class OpenAICompatibleASRProvider(AudioProvider):
    async def transcribe(self, audio, mime):
        async with self.client() as client:
            result = await client.audio.transcriptions.create(
                model=self.model, file=(f"clip.{MIME_EXT[mime]}", audio, mime)
            )
            return result.text


class SpeechStream(StreamingResponse):
    """Release the upstream HTTP stream even on downstream disconnect."""

    def __init__(self, response, stack):
        super().__init__(
            response.iter_bytes(),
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
            client = await stack.enter_async_context(self.client())
            response = await stack.enter_async_context(
                client.audio.speech.with_streaming_response.create(
                    model=self.model, input=text, voice=voice, response_format="mp3"
                )
            )
            return SpeechStream(response, stack.pop_all())


class VoiceService:
    def __init__(self, settings: Settings):
        self.settings = settings
        shared = settings.voice_api_key.get_secret_value()
        self.asr = OpenAICompatibleASRProvider(
            settings.voice_asr_api_key.get_secret_value() or shared,
            settings.voice_asr_base_url or settings.voice_base_url,
            settings.voice_asr_timeout_seconds,
            settings.voice_asr_model,
        )
        self.tts = OpenAICompatibleTTSProvider(
            settings.voice_tts_api_key.get_secret_value() or shared,
            settings.voice_tts_base_url or settings.voice_base_url,
            settings.voice_tts_timeout_seconds,
            settings.voice_tts_model,
        )

    def config(self):
        enabled = self.settings.voice_enabled
        return {
            "enabled": enabled,
            "asr_available": enabled and bool(self.asr.key),
            "tts_mode": "server" if enabled and self.tts.key else "browser",
            "wake_words": ["你好小图", "小图小图"],
            "max_audio_bytes": self.settings.voice_asr_max_bytes,
        }

    async def transcribe(self, audio, mime):
        if not self.settings.voice_enabled or not self.asr.key:
            raise AppError(503, "VOICE_ASR_UNAVAILABLE", "语音识别服务未启用")
        start = monotonic()
        try:
            raw = await self.asr.transcribe(audio, mime)
        except APIError:
            raise AppError(502, "VOICE_ASR_FAILED", "语音识别失败，请重试") from None
        return {
            "text": normalize_transcript(raw),
            "raw_text": raw,
            "duration_ms": round((monotonic() - start) * 1000),
        }

    async def speak(self, text, sanitize):
        if not self.settings.voice_enabled or not self.tts.key:
            raise AppError(503, "VOICE_TTS_UNAVAILABLE", "服务端播报未启用")
        spoken = sanitize_for_speech(text) if sanitize else text.strip()
        if not spoken or len(spoken) > self.settings.voice_tts_max_chars:
            raise AppError(400, "VALIDATION_ERROR", "播报文本为空或超过长度上限")
        try:
            return await self.tts.speak(spoken, self.settings.voice_tts_voice)
        except APIError:
            raise AppError(502, "VOICE_TTS_FAILED", "语音合成失败，请重试") from None
