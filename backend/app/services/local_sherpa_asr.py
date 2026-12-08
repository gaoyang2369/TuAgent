"""Optional SenseVoice inference for the web recorder's 16 kHz PCM uploads."""

import sys
import wave
from array import array
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path

from anyio import CapacityLimiter, to_thread

from app.core.errors import AppError


class LocalSherpaASRProvider:
    def __init__(self, directory: str, num_threads: int = 2):
        self.num_threads = num_threads
        self.directory = Path(directory) if directory else None
        self.recognizer = None
        self.limiter = CapacityLimiter(1)

    @property
    def available(self):
        return bool(
            self.directory
            and all(
                (self.directory / name).is_file()
                for name in ("model.int8.onnx", "tokens.txt")
            )
            and find_spec("sherpa_onnx") is not None
        )

    async def transcribe(self, audio: bytes, mime: str):
        if mime != "audio/wav":
            raise AppError(
                400, "VALIDATION_ERROR", "本地识别需要 16 kHz 单声道 16 位 PCM WAV 录音"
            )
        return await to_thread.run_sync(self._decode, audio, limiter=self.limiter)

    def _decode(self, audio):
        try:
            with wave.open(BytesIO(audio)) as wav:
                if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (
                    16000,
                    1,
                    2,
                ):
                    raise ValueError
                count = wav.getnframes()
                pcm = wav.readframes(count)
                if not count or len(pcm) != count * 2:
                    raise ValueError
        except (wave.Error, EOFError, ValueError):
            raise AppError(
                400,
                "VALIDATION_ERROR",
                "本地识别需要完整的 16 kHz 单声道 16 位 PCM WAV 录音",
            ) from None

        self._load()
        samples = array("h", pcm)
        if sys.byteorder != "little":
            samples.byteswap()
        stream = self.recognizer.create_stream()
        stream.accept_waveform(
            16000, array("f", (sample / 32768 for sample in samples))
        )
        self.recognizer.decode_stream(stream)
        return stream.result.text

    async def preload(self):
        await to_thread.run_sync(self._load, limiter=self.limiter)

    def _load(self):
        if self.recognizer is None:
            try:
                from sherpa_onnx import OfflineRecognizer

                self.recognizer = OfflineRecognizer.from_sense_voice(
                    model=str(self.directory / "model.int8.onnx"),
                    tokens=str(self.directory / "tokens.txt"),
                    provider="cpu",
                    use_itn=True,
                    num_threads=self.num_threads,
                )
            except (ImportError, OSError, RuntimeError, ValueError):
                raise AppError(
                    503,
                    "VOICE_ASR_UNAVAILABLE",
                    "本地识别器加载失败，请检查 sherpa-onnx 与 SenseVoice 模型配置",
                ) from None
