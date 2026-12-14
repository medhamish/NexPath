from __future__ import annotations

import os
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
import wave
import gc
import logging

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field


MODEL_DIR = Path(os.getenv("VOICE_MODEL_DIR", "/models"))
WHISPER_NAME = os.getenv("WHISPER_MODEL", "tiny.en")
PIPER_NAME = os.getenv("PIPER_VOICE", "en_US-amy-low")
VOICE_PATH = MODEL_DIR / "piper" / f"{PIPER_NAME}.onnx"
MAX_AUDIO_BYTES = 15 * 1024 * 1024
runtime: dict[str, Any] = {}
logger = logging.getLogger("nexpath.voice")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    from faster_whisper.utils import download_model

    runtime["whisper_path"] = download_model(WHISPER_NAME, cache_dir=str(MODEL_DIR / "whisper"))
    yield
    runtime.clear()


app = FastAPI(title="NexPath local voice service", docs_url=None, redoc_url=None, lifespan=lifespan)


class SpeechText(BaseModel):
    text: str = Field(min_length=1, max_length=2_000)


@app.get("/health")
def health() -> dict[str, str]:
    ready = bool(runtime.get("whisper_path")) and VOICE_PATH.is_file()
    return {"status": "ready" if ready else "loading", "sttModel": WHISPER_NAME, "ttsModel": PIPER_NAME}


@app.post("/transcribe")
def transcribe(audio: UploadFile = File(...)) -> dict[str, str]:
    data = audio.file.read(MAX_AUDIO_BYTES + 1)
    if not data or len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Audio must be between 1 byte and 15 MB.")
    if not audio.content_type or not audio.content_type.startswith("audio/"):
        raise HTTPException(415, "Upload an audio recording.")
    suffix = {"audio/webm": ".webm", "audio/wav": ".wav", "audio/x-wav": ".wav",
              "audio/ogg": ".ogg", "audio/mp4": ".mp4", "audio/mpeg": ".mp3"}.get(audio.content_type, ".audio")
    with tempfile.NamedTemporaryFile(suffix=suffix) as sample:
        sample.write(data)
        sample.flush()
        from faster_whisper import WhisperModel

        model = WhisperModel(runtime["whisper_path"], device="cpu", compute_type="int8")
        try:
            segments, _info = model.transcribe(
                sample.name, language="en", beam_size=1, vad_filter=True, condition_on_previous_text=False
            )
            text = " ".join(segment.text.strip() for segment in segments).strip()
        except Exception as exc:
            logger.warning("Local audio transcription failed (%s).", type(exc).__name__)
            raise HTTPException(422, "This audio could not be transcribed. Try recording again or type your answer.") from exc
        finally:
            del model
            gc.collect()
    if not text:
        raise HTTPException(422, "No clear speech was detected. Try recording again or type your answer.")
    return {"text": text, "modelId": WHISPER_NAME}


@app.post("/synthesize")
def synthesize(payload: SpeechText) -> Response:
    import io

    from piper_tts import PiperVoice

    voice = PiperVoice.load(str(VOICE_PATH))
    output = io.BytesIO()
    try:
        with wave.open(output, "wb") as wav_file:
            voice.synthesize_wav(payload.text, wav_file)
    finally:
        del voice
        gc.collect()
    return Response(output.getvalue(), media_type="audio/wav", headers={"Cache-Control": "no-store"})
