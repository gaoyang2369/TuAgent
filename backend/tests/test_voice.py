import asyncio
import json
import logging
import sys
import wave
from importlib.machinery import ModuleSpec
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import AsyncOpenAI
from starlette.websockets import WebSocketDisconnect
from test_auth_and_isolation import account, bearer

from app.core.config import Settings
from app.core.errors import AppError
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
    assert cfg["tts_mode"] == "disabled" and not cfg["asr_available"]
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
        voice_tts_enabled=True,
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


@pytest.mark.parametrize("operation", ["asr", "tts"])
@pytest.mark.parametrize(
    "upstream,status,suffix,hint",
    [
        (401, 502, "AUTH_FAILED", "认证失败"),
        (403, 502, "AUTH_FAILED", "认证失败"),
        (402, 502, "QUOTA_EXHAUSTED", "余额不足"),
        (429, 429, "RATE_LIMITED", "过于频繁"),
        ("timeout", 504, "TIMEOUT", "超时"),
        ("connect", 504, "TIMEOUT", "超时"),
        (500, 502, "FAILED", "失败"),
    ],
)
async def test_upstream_errors_are_actionable_and_redacted(
    client, app, monkeypatch, operation, upstream, status, suffix, hint
):
    output = StringIO()
    monkeypatch.setattr(logging.getLogger("app").handlers[0], "stream", output)
    key = "private-test-credential"
    service = app.state.voice = VoiceService(
        Settings(
            _env_file=None,
            voice_api_key=key,
            voice_base_url="https://user:password@voice.test:4040/private-path?token=url-secret",
            voice_asr_model="sense/" + key,
            voice_tts_enabled=True,
            voice_tts_model="cosy/" + key,
        )
    )
    provider = getattr(service, operation)

    def upstream_request(request):
        if upstream == "timeout":
            raise httpx.ReadTimeout("private upstream detail", request=request)
        if upstream == "connect":
            raise httpx.ConnectError("private upstream detail", request=request)
        return httpx.Response(
            upstream,
            json={"error": "private upstream detail"},
            headers={"Retry-After": "12"},
        )

    monkeypatch.setattr(
        provider,
        "client",
        lambda: AsyncOpenAI(
            api_key=key,
            max_retries=0,
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(upstream_request)
            ),
        ),
    )
    headers = bearer(await account(client, role="guest"))
    payload = (
        {"files": {"audio": ("clip.wav", b"wav", "audio/wav")}}
        if operation == "asr"
        else {"json": {"text": "口播"}}
    )
    result = await client.post("voice/" + operation, headers=headers, **payload)
    code = suffix if status == 429 else f"VOICE_{operation.upper()}_{suffix}"
    assert result.status_code == status and result.json()["error"]["code"] == code
    assert hint in result.json()["error"]["message"]
    if status == 429:
        assert result.headers["retry-after"] == "12"
    log_lines = output.getvalue().splitlines()
    warnings = [
        json.loads(line)
        for line in log_lines
        if '"event": "voice_upstream_error"' in line
    ]
    assert len(warnings) == 1
    warning = warnings[0]
    assert warning["level"] == "WARNING" and warning["error_code"] == code
    assert (
        warning["provider"] == "openai"
        and warning["service_origin"] == "https://voice.test:4040"
    )
    assert warning["model"].endswith("/[REDACTED]")
    assert warning["status_code"] == (upstream if isinstance(upstream, int) else None)
    assert warning["request_id"] == result.headers["x-request-id"]
    for secret in (
        key,
        "password",
        "url-secret",
        "private-path",
        "private upstream detail",
    ):
        assert secret not in str(warnings) + result.text


def pcm_wav(rate=16000):
    data = BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(bytes([0, 128, 0, 0, 0, 64]))
    return data.getvalue()


@pytest.fixture
def model_dir(db_url):
    return Path(db_url.removeprefix("sqlite+aiosqlite:///")).parent


async def test_local_asr_lazy_offline_concurrent_decode(model_dir, monkeypatch):
    recognizer = Mock()
    streams = [Mock(), Mock()]
    for stream in streams:
        stream.result.text = "F三万零二"
    recognizer.create_stream.side_effect = list(streams)
    factory = Mock(return_value=recognizer)
    module = SimpleNamespace(
        __spec__=ModuleSpec("sherpa_onnx", None),
        OfflineRecognizer=SimpleNamespace(from_sense_voice=factory),
    )
    monkeypatch.setitem(sys.modules, "sherpa_onnx", module)
    for name in ("model.int8.onnx", "tokens.txt"):
        (model_dir / name).touch()
    service = VoiceService(
        Settings(
            _env_file=None,
            voice_asr_provider="local_sherpa",
            voice_local_asr_model_dir=str(model_dir),
        )
    )
    assert (
        service.config()["asr_available"] and service.config()["tts_mode"] == "disabled"
    )
    for audio, mime in [
        (b"bad", "audio/wav"),
        (pcm_wav(48000), "audio/wav"),
        (b"ogg", "audio/ogg"),
    ]:
        with pytest.raises(AppError) as exc:
            await service.transcribe(audio, mime)
        assert exc.value.status == 400
    factory.assert_not_called()
    answers = await asyncio.gather(
        *(service.transcribe(pcm_wav(), "audio/wav") for _ in range(2))
    )
    factory.assert_called_once_with(
        model=str(model_dir / "model.int8.onnx"),
        tokens=str(model_dir / "tokens.txt"),
        provider="cpu",
        use_itn=True,
        num_threads=2,
    )
    assert [result["text"] for result in answers] == ["F30002", "F30002"]
    for stream in streams:
        rate, samples = stream.accept_waveform.call_args.args
        assert rate == 16000 and list(samples) == [-1, 0, 0.5]
        assert stream in [
            call.args[0] for call in recognizer.decode_stream.call_args_list
        ]


async def test_local_asr_missing_files_or_optional_package(model_dir, monkeypatch):
    monkeypatch.setitem(sys.modules, "sherpa_onnx", None)
    service = VoiceService(
        Settings(
            _env_file=None,
            voice_asr_provider="local_sherpa",
            voice_local_asr_model_dir=str(model_dir),
            voice_api_key="cloud-key",
        )
    )
    for name in ("tokens.txt", "model.int8.onnx"):
        (model_dir / name).touch()
        assert not service.config()["asr_available"]
        with pytest.raises(AppError) as exc:
            await service.transcribe(pcm_wav(), "audio/wav")
        assert exc.value.code == "VOICE_ASR_UNAVAILABLE"


async def test_voice_client_pools_close(app, client):
    service = app.state.voice = VoiceService(
        Settings(_env_file=None, voice_api_key="test")
    )
    clients = [provider.client() for provider in (service.asr, service.tts)]
    assert clients == [service.asr.client(), service.tts.client()]
    await service.aclose()
    assert all(c.is_closed() for c in clients)
    await service.aclose()


async def test_wake_tickets_and_stream(app, client, monkeypatch):
    assert (await client.post("voice/wake/ticket")).status_code == 401
    headers = bearer(await account(client, role="guest"))
    cfg = (await client.get("voice/config", headers=headers)).json()
    assert (cfg["kws_mode"], cfg["asr_provider"]) == ("server_asr", "openai")
    assert (await client.post("voice/wake/ticket", headers=headers)).status_code == 503
    kws = app.state.voice.kws = Mock(available=True)
    assert (await client.get("voice/config", headers=headers)).json()[
        "kws_mode"
    ] == "server_ws"
    sessions = [Mock(), Mock(), Mock()]
    kws.open_session.side_effect = sessions
    sessions[0].accept_pcm16.return_value = "你好小图"

    async def issue():
        resp = await client.post("voice/wake/ticket", headers=headers)
        assert resp.status_code == 200
        assert resp.json()["expires_in"] == 30
        return resp.json()["ticket"]

    ws_client = TestClient(app)

    def connect(ticket):
        return ws_client.websocket_connect("/api/v1/voice/wake/ws?ticket=" + ticket)

    first, second, third, expired = [await issue() for _ in range(4)]
    with monkeypatch.context() as elapsed:
        elapsed.setattr("app.services.wake_registry.monotonic", lambda: float("inf"))
        for invalid in ("", expired):
            with (
                connect(invalid) as socket,
                pytest.raises(WebSocketDisconnect) as closed,
            ):
                socket.receive_json()
            assert closed.value.code == 4401
    with connect(first) as old:
        assert old.receive_json()["type"] == "ready"
        old.send_bytes(bytes(3200))
        assert old.receive_json() == {"type": "wake", "keyword": "你好小图"}
        old.send_json({"type": "reset"})
        old.send_json({"type": "ping"})
        assert old.receive_json()["type"] == "pong"
        sessions[0].reset.assert_called_once()
        with connect(first) as replay, pytest.raises(WebSocketDisconnect) as closed:
            replay.receive_json()
        assert closed.value.code == 4401
        with connect(second) as new:
            assert new.receive_json()["type"] == "ready"
            with pytest.raises(WebSocketDisconnect) as closed:
                old.receive_json()
            assert closed.value.code == 4409
            new.send_bytes(bytes(65538))
            with pytest.raises(WebSocketDisconnect) as closed:
                new.receive_json()
            assert closed.value.code == 1009
    monkeypatch.setattr("app.api.v1.voice.IDLE_SECONDS", 0.01)
    with connect(third) as idle:
        assert idle.receive_json()["type"] == "ready"
        with pytest.raises(WebSocketDisconnect) as closed:
            idle.receive_json()
        assert closed.value.code == 1001
    assert not app.state.wake.active
    for session in sessions:
        session.close.assert_called_once()


def test_streaming_kws_defaults_and_reset(model_dir, monkeypatch):
    from app.services.local_sherpa_kws import LocalSherpaKWSProvider

    for name in ("encoder.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt"):
        (model_dir / name).touch()
    spotter = Mock()
    spotter.is_ready.return_value = True
    spotter.get_result.return_value = "小图小图"
    factory = Mock(return_value=spotter)
    monkeypatch.setitem(
        sys.modules,
        "sherpa_onnx",
        SimpleNamespace(
            __spec__=ModuleSpec("sherpa_onnx", None), KeywordSpotter=factory
        ),
    )
    provider = LocalSherpaKWSProvider(
        Settings(
            _env_file=None,
            voice_kws_provider="local_sherpa",
            voice_local_kws_model_dir=str(model_dir),
        )
    )
    assert provider.available
    session = provider.open_session()
    provider.open_session()
    factory.assert_called_once()
    words = Path(factory.call_args.kwargs["keywords_file"]).read_text("utf8")
    assert "@你好小图" in words and "@小图小图" in words
    assert session.accept_pcm16(bytes(3200)) == "小图小图"
    spotter.reset_stream.assert_called_once_with(session.stream)
    session.close()


@pytest.mark.parametrize(
    "enabled,tts_enabled,key,mode",
    [
        (True, False, "configured", "disabled"),
        (False, True, "configured", "disabled"),
        (True, True, "", "disabled"),
        (True, True, "configured", "server"),
    ],
)
async def test_tts_opt_in(app, client, monkeypatch, enabled, tts_enabled, key, mode):
    settings = Settings(
        _env_file=None,
        voice_enabled=enabled,
        voice_api_key=key,
        voice_tts_enabled=tts_enabled,
    )
    app.state.voice = VoiceService(settings)
    auth = bearer(await account(client, role="guest"))
    config = (await client.get("voice/config", headers=auth)).json()
    assert config["tts_mode"] == mode
    assert config["asr_available"] == bool(enabled and key)
    if mode == "disabled":
        upstream = Mock(
            side_effect=AssertionError("disabled TTS contacted its provider")
        )
        monkeypatch.setattr(app.state.voice.tts, "speak", upstream)
        result = await client.post("voice/tts", headers=auth, json={"text": "测试"})
        assert result.status_code == 503
        assert result.json()["error"]["code"] == "VOICE_TTS_UNAVAILABLE"
        upstream.assert_not_called()
