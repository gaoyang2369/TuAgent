"""Shared CPU keyword model with one independent decoder stream per socket."""

import sys
from array import array
from importlib.util import find_spec
from pathlib import Path
from threading import Lock

from anyio import to_thread

from app.core.config import Settings


class LocalSherpaKWSProvider:
    def __init__(self, settings: Settings):
        self.settings = settings
        path = settings.voice_local_kws_model_dir
        self.directory = Path(path) if path else None
        self.keywords = (
            Path(settings.voice_local_kws_keywords_file)
            if settings.voice_local_kws_keywords_file
            else Path(__file__).with_name("wake_keywords.txt")
        )
        self.lock = Lock()
        self.spotter = None

    def _models(self):
        if not self.directory:
            return {}
        models = {}
        for part in ("encoder", "decoder", "joiner"):
            matches = sorted(self.directory.glob(f"{part}*.onnx"))
            if not matches:
                return {}
            models[part] = str(
                next((p for p in matches if ".int8." in p.name), matches[0])
            )
        return models

    @property
    def available(self):
        return bool(
            self.settings.voice_kws_provider == "local_sherpa"
            and self.directory
            and (self.directory / "tokens.txt").is_file()
            and self.keywords.is_file()
            and self._models()
            and find_spec("sherpa_onnx") is not None
        )

    def _load(self):
        with self.lock:
            if self.spotter is None:
                from sherpa_onnx import KeywordSpotter

                self.spotter = KeywordSpotter(
                    **self._models(),
                    tokens=str(self.directory / "tokens.txt"),
                    keywords_file=str(self.keywords),
                    keywords_score=self.settings.voice_local_kws_score,
                    keywords_threshold=self.settings.voice_local_kws_threshold,
                    num_threads=self.settings.voice_local_asr_num_threads,
                )
            return self.spotter

    async def preload(self):
        await to_thread.run_sync(self._load)

    def open_session(self):
        return WakeSession(self._load())


class WakeSession:
    def __init__(self, spotter):
        self.spotter = spotter
        self.stream = spotter.create_stream()

    def accept_pcm16(self, chunk: bytes) -> str | None:
        pcm = array("h", chunk)
        if sys.byteorder != "little":
            pcm.byteswap()
        self.stream.accept_waveform(16000, array("f", (s / 32768 for s in pcm)))
        while self.spotter.is_ready(self.stream):
            self.spotter.decode_stream(self.stream)
            keyword = self.spotter.get_result(self.stream)
            if keyword:
                self.reset()
                return keyword
        return None

    def reset(self):
        self.spotter.reset_stream(self.stream)

    def close(self):
        self.stream = None
