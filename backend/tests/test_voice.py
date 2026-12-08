import asyncio
from pathlib import Path

import httpx
import pytest
from openai import AsyncOpenAI
from test_auth_and_isolation import account, bearer

from app.core.config import Settings
from app.services.speech_sanitizer import GUIDE, sanitize_for_speech
from app.services.voice_service import VoiceService, normalize_transcript


@pytest.mark.parametrize(
    "source,expected",
    [
        ("F 三万零二 和 A零七九零零", "F30002 和 A07900"),
        ("一号电机、G 一二零", "1# 变频电机、G120"),
        ("F300021 F12", "F300021 F12"),
    ],
)
def test_normalize(source, expected):
    assert normalize_transcript(source) == expected


def test_report():
    diagnosis = (
        Path(__file__).resolve().parents[2] / "docs/diagnosis/F30002.md"
    ).read_text("utf8")
    report = "# 运行报告\n## 综合健康结论\n母线出现过压。\n" + diagnosis
    for i in range(2, 7):
        report += f"\n## 第{i}节\n" + "观测数据。" * 80
    spoken = sanitize_for_speech(report)
    assert spoken.startswith("母线出现过压。") and spoken.endswith(GUIDE)
    assert len(spoken) <= 260


def test_visual_blocks():
    assert (
        sanitize_for_speech("项 | 值\n--- | ---\n电压 | 800")
        == "详细数据表已显示在屏幕上。"
    )
    text = "# **结论**\n~~~chart\n{}\n~~~\n\x60\x60\x60python\ncode\n\x60\x60\x60\n|波形|A|\n|---|---|\n|99|0|\n![图](img)\n[手册](https://doc) <b>正常</b>"
    assert sanitize_for_speech(text) == "结论 详细数据表已显示在屏幕上。 手册 正常"


async def test_auth_config_and_limits(app, client):
    for method, path in [("GET", "config"), ("POST", "asr"), ("POST", "tts")]:
        assert (
            await client.request(method, "voice/" + path, json={"text": "问题"})
        ).status_code == 401
    first = bearer(await account(client, "first", role="guest"))
    second = bearer(await account(client, "second"))
    app.state.voice_limit.rpm = 2
    cfg = (await client.get("voice/config", headers=first)).json()
    assert cfg["tts_mode"] == "browser" and not cfg["asr_available"]
    resp = await client.post("voice/tts", headers=first, json={"text": "结论"})
    assert (
        resp.status_code == 503
        and resp.json()["error"]["code"] == "VOICE_TTS_UNAVAILABLE"
    )
    limited = await client.get("voice/config", headers=first)
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
    assert (await client.get("voice/config", headers=second)).status_code == 200


async def test_audio_roundtrip(app, client, monkeypatch):
    settings = Settings(
        _env_file=None,
        voice_api_key="shared",
        voice_asr_api_key="asr-secret",
        voice_tts_api_key="tts-secret",
        voice_asr_max_bytes=8,
    )
    service = app.state.voice = VoiceService(settings)
    assert {"shared", "asr-secret", "tts-secret"} <= set(settings.observation_secrets())
    headers = bearer(await account(client, role="guest"))
    config = (await client.get("voice/config", headers=headers)).json()
    assert config["tts_mode"] == "server" and config["asr_available"]
    assert "secret" not in str(config)
    for data, mime in [
        (b"123456789", "audio/wav"),
        (b"", "audio/wav"),
        (b"x", "text/plain"),
        (b"x" * 20000, "audio/wav"),
    ]:
        resp = await client.post(
            "voice/asr", files={"audio": ("a", data, mime)}, headers=headers
        )
        assert resp.status_code == 400

    def upstream(request):
        if request.url.path.endswith("transcriptions"):
            assert (
                b"sample" in request.content
                and request.headers["authorization"] == "Bearer asr-secret"
            )
            return httpx.Response(200, json={"text": "F三万零二"})
        assert request.url.path.endswith("/audio/speech")
        assert request.headers["authorization"] == "Bearer tts-secret"
        assert b"chart" not in request.content
        return httpx.Response(200, content=b"mp3")

    for provider in (service.tts, service.asr):
        monkeypatch.setattr(
            provider,
            "client",
            lambda p=provider: AsyncOpenAI(
                api_key=p.key,
                base_url="https://voice.test/v1",
                http_client=httpx.AsyncClient(transport=httpx.MockTransport(upstream)),
            ),
        )
    resp = await client.post(
        "voice/asr",
        files={"audio": ("clip", b"sample", "audio/webm;codecs=opus")},
        headers=headers,
    )
    assert resp.json()["text"] == "F30002" and resp.json()["raw_text"] == "F三万零二"
    spoken = await client.post(
        "voice/tts", json={"text": "结论\n~~~chart\n{}\n~~~"}, headers=headers
    )
    assert spoken.content == b"mp3" and spoken.headers["content-type"] == "audio/mpeg"
    long = await client.post(
        "voice/tts", json={"text": "字" * 601, "sanitize": False}, headers=headers
    )
    assert long.status_code == 400


async def test_concurrent_voice_requests_share_one_window(app, client):
    headers = bearer(await account(client, role="guest"))
    app.state.voice_limit.rpm = 3
    responses = await asyncio.gather(
        *(client.get("voice/config", headers=headers) for _ in range(8))
    )
    assert sorted(r.status_code for r in responses) == [200] * 3 + [429] * 5
    assert all(r.headers.get("retry-after") for r in responses if r.status_code == 429)
