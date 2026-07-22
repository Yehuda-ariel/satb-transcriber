"""
SATB Transcriber backend.

Receives an audio file from the Android app, runs it through the transcription
pipeline (transcription.py -- built on Spotify's basic-pitch, a trained
neural-network transcription model, not hand-rolled DSP), and returns
MusicXML + links to a rendered PDF and MIDI file.

Run locally:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload

Deploy behind HTTPS (Render/Fly.io/a VM with nginx+certbot) and point the
Android app's BACKEND_BASE_URL at it.
"""

import os
import shutil
import uuid

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from transcription import transcribe_to_satb

APP_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(APP_DIR, "uploads")
OUTPUT_DIR = os.path.join(APP_DIR, "outputs")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

app = FastAPI(title="SATB Transcriber API")

# Serves generated PDFs/MIDI files at /files/<job_id>/...
app.mount("/files", StaticFiles(directory=OUTPUT_DIR), name="files")


class TranscriptionResponse(BaseModel):
    jobId: str
    keySignature: str
    timeSignature: str
    musicXml: str
    pdfUrl: str
    midiUrl: str
    warnings: list[str] = []


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/transcribe", response_model=TranscriptionResponse)
async def transcribe(audio: UploadFile = File(...), mode: str = Form("melody")):
    if mode not in ("melody", "choir_mix"):
        raise HTTPException(status_code=400, detail="mode must be 'melody' or 'choir_mix'")

    job_id = uuid.uuid4().hex[:12]
    job_output_dir = os.path.join(OUTPUT_DIR, job_id)
    os.makedirs(job_output_dir, exist_ok=True)

    input_path = os.path.join(UPLOAD_DIR, f"{job_id}_{audio.filename}")
    with open(input_path, "wb") as f:
        shutil.copyfileobj(audio.file, f)

    try:
        result = transcribe_to_satb(
            audio_path=input_path,
            mode=mode,
            output_dir=job_output_dir,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Transcription failed: {e}")

    base_url = f"/files/{job_id}"
    return TranscriptionResponse(
        jobId=job_id,
        keySignature=result["key_signature"],
        timeSignature=result["time_signature"],
        musicXml=result["musicxml"],
        pdfUrl=f"{base_url}/{result['pdf_filename']}",
        midiUrl=f"{base_url}/{result['midi_filename']}",
        warnings=result["warnings"],
    )
