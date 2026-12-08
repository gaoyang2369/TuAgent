"""Install optional CPU speech models. Run from any working directory."""

import argparse
import shutil
import tarfile
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / "storage/voice_models"
RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
MODELS = {
    "kws": ("kws-models", "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"),
    "asr": ("asr-models", "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"),
}


def complete(folder, kind):
    patterns = (
        ("model.int8.onnx",)
        if kind == "asr"
        else ("encoder*.onnx", "decoder*.onnx", "joiner*.onnx")
    )
    return all(
        any(p.is_file() and p.stat().st_size for p in folder.glob(pattern))
        for pattern in (*patterns, "tokens.txt")
    )


def install(kind, base):
    group, name = MODELS[kind]
    folder = DEST / ("sense-voice" if kind == "asr" else "kws")
    folder.mkdir(parents=True, exist_ok=True)
    if not complete(folder, kind):
        url = f"{base.rstrip('/')}/{group}/{name}.tar.bz2"
        print(f"下载 {url}", flush=True)
        with TemporaryDirectory(dir=folder) as staging:
            stage = Path(staging)
            with (
                urlopen(url, timeout=90) as response,
                tarfile.open(fileobj=response, mode="r|bz2") as archive,
            ):
                for item in archive:
                    path = PurePosixPath(item.name)
                    if path.parent != PurePosixPath(name) or not item.isfile():
                        continue
                    if path.name not in (
                        "tokens.txt",
                        "LICENSE",
                    ) and not path.name.endswith(".onnx"):
                        continue
                    if "\\" in path.name or ":" in path.name:
                        raise ValueError("模型包文件名无效")
                    with (
                        archive.extractfile(item) as src,
                        (stage / path.name).open("wb") as dst,
                    ):
                        shutil.copyfileobj(src, dst)
            if not complete(stage, kind):
                raise ValueError("模型包不完整")
            for part in stage.iterdir():
                part.replace(folder / part.name)
    if kind == "kws":
        keywords = folder / "keywords.txt"
        if not keywords.exists():
            shutil.copyfile(ROOT / "backend/app/services/wake_keywords.txt", keywords)
        print(
            f'VOICE_KWS_PROVIDER=local_sherpa\nVOICE_LOCAL_KWS_MODEL_DIR="{folder.as_posix()}"'
        )
        print(f'VOICE_LOCAL_KWS_KEYWORDS_FILE="{keywords.as_posix()}"')
    else:
        print(
            f'VOICE_ASR_PROVIDER=local_sherpa\nVOICE_LOCAL_ASR_MODEL_DIR="{folder.as_posix()}"'
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("all", *MODELS), default="all")
    parser.add_argument("--mirror", default=RELEASES, help="release download base URL")
    args = parser.parse_args()
    print("将以下配置加入 backend/.env，重启后端即可生效。")
    for kind in MODELS if args.only == "all" else (args.only,):
        install(kind, args.mirror)
    print("VOICE_ENABLED=true\nVOICE_LOCAL_PRELOAD=true\nVOICE_LOCAL_ASR_NUM_THREADS=2")


if __name__ == "__main__":
    main()
