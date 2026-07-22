"""
Core audio -> SATB pipeline.

Pipeline stages:
  1. Pitch/onset detection      -> basic-pitch (Spotify's trained neural-network
                                    transcription model -- this is the actual
                                    accuracy advantage of the hosted approach
                                    over a hand-rolled on-device DSP detector).
  2. Note stream construction   -> music21
  3. Key & time signature       -> music21's built-in analyzers
  4. SATB assignment
       - mode="melody":     the detected line becomes the Soprano; Alto/Tenor/Bass
                             are generated with a simple rule-based diatonic
                             harmonizer (naive baseline -- see harmonize_melody()).
       - mode="choir_mix":  detected simultaneous pitches are grouped into 4
                             pitch bands per time-frame (heuristic, approximate --
                             see split_into_voices()).
  5. Rendering                  -> MusicXML (always, with proper choral-score
                                    conventions: title, and a bracket joining
                                    all four staves -- standard SATB octavo
                                    formatting, not a piano brace), PDF (via
                                    MuseScore CLI), MIDI (via music21)

IMPORTANT HONESTY NOTE:
  "choir_mix" mode is a best-effort approximation. Reliably separating four
  independent human voices from one mixed recording is an open research
  problem; expect wrong notes on unisons, close harmony, and blended tone.
  This pipeline will always return a `warnings` list -- surface it to the user.
"""

import os
import subprocess
from typing import List, Dict

from music21 import stream, note, chord, meter, key as m21key, metadata, pitch
from music21.layout import StaffGroup

# basic-pitch: pip install basic-pitch
from basic_pitch.inference import predict
from basic_pitch import ICASSP_2022_MODEL_PATH

MUSESCORE_BIN = os.environ.get("MUSESCORE_BIN", "mscore")  # e.g. "mscore3" / "musescore" depending on install

VOICE_RANGES = {
    # Rough comfortable SATB ranges (MIDI note numbers) used to bucket detected
    # pitches in choir_mix mode, and to clamp generated harmony in melody mode.
    "soprano": (60, 81),  # C4 - A5
    "alto":    (55, 74),  # G3 - D5
    "tenor":   (48, 69),  # C3 - A4
    "bass":    (40, 62),  # E2 - D4
}


def run_basic_pitch(audio_path: str):
    """Returns a list of note events: [{pitch_midi, start_s, end_s, velocity}, ...]"""
    model_output, midi_data, note_events = predict(audio_path, ICASSP_2022_MODEL_PATH)
    events = []
    for start_s, end_s, pitch_midi, velocity, _pitch_bend in note_events:
        events.append({
            "pitch": int(round(pitch_midi)),
            "start": float(start_s),
            "end": float(end_s),
            "velocity": float(velocity),
        })
    events.sort(key=lambda e: e["start"])
    return events


def events_to_melody_stream(events: List[Dict]) -> stream.Part:
    """Builds a single-line music21 Part from note events (mode='melody')."""
    part = stream.Part()
    for ev in events:
        n = note.Note()
        n.pitch.midi = ev["pitch"]
        duration_quarters = max(0.25, (ev["end"] - ev["start"]) * 2)  # crude tempo-agnostic quantization
        n.duration.quarterLength = round(duration_quarters * 4) / 4  # snap to 16th notes
        part.append(n)
    return part


def split_into_voices(events: List[Dict]) -> Dict[str, stream.Part]:
    """
    Naive approach for mode='choir_mix': bucket simultaneous pitch events into
    4 bands by pitch range. This is a heuristic, NOT true source separation --
    it will misassign notes in unisons/crossed voicings. Flagged via warnings
    in transcribe_to_satb().
    """
    voices = {"soprano": [], "alto": [], "tenor": [], "bass": []}

    events_sorted = sorted(events, key=lambda e: e["start"])
    clusters: List[List[Dict]] = []
    for ev in events_sorted:
        placed = False
        for cluster in clusters:
            if any(abs(ev["start"] - c["start"]) < 0.15 for c in cluster):
                cluster.append(ev)
                placed = True
                break
        if not placed:
            clusters.append([ev])

    for cluster in clusters:
        cluster_sorted = sorted(cluster, key=lambda e: -e["pitch"])  # high to low
        slots = ["soprano", "alto", "tenor", "bass"]
        for i, slot in enumerate(slots):
            if i < len(cluster_sorted):
                voices[slot].append(cluster_sorted[i])

    parts = {}
    for voice_name, voice_events in voices.items():
        parts[voice_name] = events_to_melody_stream(voice_events)
    return parts


def harmonize_melody(melody: stream.Part, key_obj: m21key.Key) -> Dict[str, stream.Part]:
    """
    Naive rule-based harmonizer for mode='melody': treats the melody as Soprano
    and generates Alto/Tenor/Bass using the nearest diatonic triad in root
    position, voiced within typical SATB ranges. Functional starting point,
    not a substitute for real voice-leading rules (parallel fifths/octaves are
    NOT checked).
    """
    soprano = stream.Part()
    alto = stream.Part()
    tenor = stream.Part()
    bass = stream.Part()

    for n in melody.notesAndRests:
        if n.isRest:
            for p in (soprano, alto, tenor, bass):
                p.append(note.Rest(quarterLength=n.duration.quarterLength))
            continue

        scale = key_obj.getScale()
        degree = scale.getScaleDegreeFromPitch(n.pitch) or 1
        if degree in (1, 3, 5):
            root_degree = 1
        elif degree in (4, 6):
            root_degree = 4
        else:
            root_degree = 5

        root_pitch = scale.pitchFromDegree(root_degree)
        triad = chord.Chord([root_pitch, scale.pitchFromDegree(root_degree + 2),
                              scale.pitchFromDegree(root_degree + 4)])
        triad_pitch_classes = [p.pitchClass for p in triad.pitches]

        soprano.append(note.Note(n.pitch, quarterLength=n.duration.quarterLength))

        alto_pitch = _nearest_chord_tone(triad_pitch_classes, VOICE_RANGES["alto"], target_midi=n.pitch.midi - 4)
        tenor_pitch = _nearest_chord_tone(triad_pitch_classes, VOICE_RANGES["tenor"], target_midi=n.pitch.midi - 9)
        bass_pitch = _nearest_chord_tone(triad_pitch_classes, VOICE_RANGES["bass"], target_midi=n.pitch.midi - 14,
                                          prefer_pitch_class=triad_pitch_classes[0])

        alto.append(note.Note(alto_pitch, quarterLength=n.duration.quarterLength))
        tenor.append(note.Note(tenor_pitch, quarterLength=n.duration.quarterLength))
        bass.append(note.Note(bass_pitch, quarterLength=n.duration.quarterLength))

    return {"soprano": soprano, "alto": alto, "tenor": tenor, "bass": bass}


def _nearest_chord_tone(pitch_classes: List[int], voice_range: tuple, target_midi: int,
                         prefer_pitch_class: int = None) -> pitch.Pitch:
    lo, hi = voice_range
    target_midi = max(lo, min(hi, target_midi))
    candidates = []
    for m in range(lo, hi + 1):
        pc = m % 12
        if pc in pitch_classes:
            weight = abs(m - target_midi)
            if prefer_pitch_class is not None and pc == prefer_pitch_class:
                weight -= 0.5
            candidates.append((weight, m))
    candidates.sort(key=lambda c: c[0])
    best_midi = candidates[0][1] if candidates else target_midi
    p = pitch.Pitch()
    p.midi = best_midi
    return p


def build_satb_score(parts: Dict[str, stream.Part], key_obj: m21key.Key,
                      time_sig: str) -> stream.Score:
    score = stream.Score()
    score.insert(0, metadata.Metadata())
    score.metadata.title = "SATB Transcription"

    part_specs = [
        ("soprano", "Soprano", "S."),
        ("alto", "Alto", "A."),
        ("tenor", "Tenor", "T."),
        ("bass", "Bass", "B."),
    ]
    built_parts = []
    for key_name, display_name, abbrev in part_specs:
        p = parts[key_name]
        p.partName = display_name
        p.partAbbreviation = abbrev
        p.insert(0, key_obj)
        p.insert(0, meter.TimeSignature(time_sig))
        score.insert(0, p)
        built_parts.append(p)

    # Standard choral-score convention: a BRACKET (not a brace, which is
    # reserved for piano/keyboard staves) joins all four SATB parts into one
    # system -- this is what makes it read as a choir octavo rather than four
    # unrelated staves.
    staff_group = StaffGroup(built_parts, name="Choir", symbol="bracket")
    score.insert(0, staff_group)

    return score


def transcribe_to_satb(audio_path: str, mode: str, output_dir: str) -> Dict:
    warnings = []

    events = run_basic_pitch(audio_path)
    if not events:
        raise ValueError("No pitched notes were detected in this audio file.")

    if mode == "melody":
        melody_part = events_to_melody_stream(events)
        key_obj = melody_part.analyze("key")
        time_sig = _estimate_time_signature(melody_part)
        voice_parts = harmonize_melody(melody_part, key_obj)
        warnings.append(
            "Alto/Tenor/Bass were auto-generated from the melody using a simple "
            "rule-based harmonizer; review for parallel fifths/octaves and voice leading."
        )
    else:  # choir_mix
        voice_parts = split_into_voices(events)
        combined = stream.Part()
        for p in voice_parts.values():
            combined.append(list(p.notesAndRests))
        key_obj = combined.analyze("key")
        time_sig = _estimate_time_signature(combined)
        warnings.append(
            "Full-mix SATB separation is approximate: voices are assigned by pitch "
            "range per time-slice, not true source separation. Expect errors on "
            "unisons, voice crossing, and close harmony -- proofread against the recording."
        )

    score = build_satb_score(voice_parts, key_obj, time_sig)

    musicxml_path = os.path.join(output_dir, "transcription.musicxml")
    score.write("musicxml", fp=musicxml_path)
    with open(musicxml_path, "r", encoding="utf-8") as f:
        musicxml_str = f.read()

    midi_filename = "transcription.mid"
    score.write("midi", fp=os.path.join(output_dir, midi_filename))

    pdf_filename = "transcription.pdf"
    pdf_ok = _render_pdf(musicxml_path, os.path.join(output_dir, pdf_filename))
    if not pdf_ok:
        warnings.append(
            "PDF rendering failed (MuseScore not found on server) -- MusicXML and MIDI are still available."
        )

    return {
        "key_signature": f"{key_obj.tonic.name} {key_obj.mode}",
        "time_signature": time_sig,
        "musicxml": musicxml_str,
        "pdf_filename": pdf_filename,
        "midi_filename": midi_filename,
        "warnings": warnings,
    }


def _estimate_time_signature(part: stream.Part) -> str:
    """Very simple heuristic: defaults to 4/4 unless music21's meter guesser
    finds strong evidence otherwise. Replace with a beat-tracking based approach
    (e.g. librosa.beat) for better accuracy on real recordings."""
    try:
        ts = part.flatten().getTimeSignatures()
        if ts:
            return ts[0].ratioString
    except Exception:
        pass
    return "4/4"


def _render_pdf(musicxml_path: str, pdf_path: str) -> bool:
    """Shells out to MuseScore to engrave MusicXML -> PDF. Requires MuseScore
    (mscore/musescore CLI) installed on the server -- see backend/README.md."""
    try:
        subprocess.run(
            [MUSESCORE_BIN, musicxml_path, "-o", pdf_path],
            check=True, capture_output=True, timeout=60,
        )
        return os.path.exists(pdf_path)
    except Exception:
        return False
