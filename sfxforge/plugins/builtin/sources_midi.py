"""Built-in MIDI & Open-Source SoundFont (.sf2) Instrument SourcePlugin powered by TinySoundFont + mido."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np

from sfxforge.core.audio_utils import db_to_linear, ensure_stereo
from sfxforge.core.plugin_base import ParamSpec, PluginKind, PluginMeta, SourcePlugin
from sfxforge.library.soundfonts import GM_PROGRAM_CHOICES, SoundFontManager, parse_program_number

# Cache initialized TinySoundFont Synth instances per (sf_path, sample_rate) so multi-track renders are near-instant
_SYNTH_CACHE: dict[tuple[str, int], tuple[Any, int]] = {}

_NOTE_SEMITONES = {
    "C": 0,
    "C#": 1,
    "DB": 1,
    "D": 2,
    "D#": 3,
    "EB": 3,
    "E": 4,
    "F": 5,
    "F#": 6,
    "GB": 6,
    "G": 7,
    "G#": 8,
    "AB": 8,
    "A": 9,
    "A#": 10,
    "BB": 10,
    "B": 11,
}

# Cache raw SF2 bytes in memory by resolved path so repeated renders are instant
_SF2_BYTES_CACHE: dict[str, bytes] = {}


def note_name_to_midi(token: str) -> int:
    """Convert 'C4', 'F#5', 'Bb3', or '60' into MIDI note number 0-127."""
    s = token.strip()
    if s.isdigit():
        return max(0, min(127, int(s)))
    m = re.match(r"^([A-Ga-g])([#bB]?)(-?\d)$", s)
    if not m:
        raise ValueError(f"Invalid MIDI note token: '{token}' (expected e.g. 'D5', 'F#5', 'Bb4', or '74')")
    letter = m.group(1).upper()
    acc = m.group(2).upper()
    octave = int(m.group(3))
    semi = _NOTE_SEMITONES[letter + acc]
    midi_num = (octave + 1) * 12 + semi
    return max(0, min(127, midi_num))


def parse_inline_notes(
    notes_str: str,
    transpose: int = 0,
    velocity_scale: float = 1.0,
) -> list[tuple[float, float, int, int]]:
    """Parse expressive inline score notation into (start_s, end_s, midi_note, velocity).

    Syntax: comma-separated items `PITCH[+PITCH2...]:START_MS:DUR_MS:VEL`
    Example: `D5:0:180:100, F#5:55:210:105, A5+D6:110:420:112`
    """
    events: list[tuple[float, float, int, int]] = []
    if not notes_str or not notes_str.strip():
        return events
    cursor_ms = 0.0
    for raw_item in notes_str.split(","):
        item = raw_item.strip()
        if not item:
            continue
        parts = [x.strip() for x in item.split(":")]
        pitches_part = parts[0]
        start_ms = float(parts[1]) if len(parts) >= 2 and parts[1] else cursor_ms
        dur_ms = float(parts[2]) if len(parts) >= 3 and parts[2] else 220.0
        vel_raw = int(float(parts[3])) if len(parts) >= 4 and parts[3] else 100
        vel = max(1, min(127, int(round(vel_raw * velocity_scale))))
        for p_tok in pitches_part.split("+"):
            p_tok = p_tok.strip()
            if not p_tok:
                continue
            midi_note = max(0, min(127, note_name_to_midi(p_tok) + transpose))
            events.append((start_ms / 1000.0, (start_ms + dur_ms) / 1000.0, midi_note, vel))
        cursor_ms = start_ms + dur_ms * 0.65
    return events


def parse_midi_file(
    midi_path: Path,
    transpose: int = 0,
    velocity_scale: float = 1.0,
) -> list[tuple[float, float, int, int, int]]:
    """Parse a standard .mid file via mido into (start_s, end_s, channel, midi_note, velocity)."""
    import mido

    mid = mido.MidiFile(str(midi_path))
    active: dict[tuple[int, int], tuple[float, int]] = {}
    out: list[tuple[float, float, int, int, int]] = []
    cur_t = 0.0
    for msg in mid:
        cur_t += float(msg.time)
        if msg.type == "note_on" and msg.velocity > 0:
            ch = int(getattr(msg, "channel", 0))
            n = max(0, min(127, int(msg.note) + (0 if ch == 9 else transpose)))
            v = max(1, min(127, int(round(msg.velocity * velocity_scale))))
            active[(ch, n)] = (cur_t, v)
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            ch = int(getattr(msg, "channel", 0))
            n = max(0, min(127, int(msg.note) + (0 if ch == 9 else transpose)))
            if (ch, n) in active:
                st, v = active.pop((ch, n))
                out.append((st, max(st + 0.02, cur_t), ch, n, v))
    for (ch, n), (st, v) in active.items():
        out.append((st, st + 0.3, ch, n, v))
    return out


class MidiInstrumentSourcePlugin(SourcePlugin):
    """Renders musical motifs, chords, arpeggios, or .mid files through open-source SoundFont (.sf2) instruments."""

    meta = PluginMeta(
        name="midi_instrument",
        kind=PluginKind.SOURCE,
        category="midi_instrument",
        description="Renders MIDI notes/chords/arpeggios or .mid files via open-source SoundFonts (Grand Piano, Celesta, Glockenspiel, Harp, Brass, Timpani, Choir).",
        tags=["midi", "piano", "harp", "celesta", "instrument", "soundfont", "sf2", "ui", "rpg"],
        params=[
            ParamSpec("soundfont", "string", "auto", description="SoundFont name/path ('auto' picks installed MuseScore_General.sf2)"),
            ParamSpec("program", "choice", "0: Acoustic Grand Piano", choices=GM_PROGRAM_CHOICES, description="General MIDI instrument preset"),
            ParamSpec(
                "notes",
                "string",
                "D5:0:180:102, F#5:55:210:106, A5:110:420:112",
                description="Inline notes: PITCH[+CHORD]:START_MS:DUR_MS:VEL, ...",
            ),
            ParamSpec("midi_file", "string", "", description="Optional path to external .mid file (overrides inline notes if set)"),
            ParamSpec("transpose", "int", 0, -24, 24, 1, unit="st", description="Semitone transpose (great for tonal combos!)"),
            ParamSpec("velocity_scale", "float", 1.0, 0.2, 1.5, 0.05, description="Note velocity multiplier"),
            ParamSpec("tail_ms", "float", 750.0, 80.0, 4000.0, 50.0, unit="ms", description="Natural acoustic decay tail after last note-off"),
            ParamSpec("gain_db", "float", 0.0, -24.0, 12.0, 0.5, unit="dB", description="SoundFont internal output gain"),
            ParamSpec("is_drums", "bool", False, description="Use GM percussion drum bank (channel 9)"),
        ],
    )

    def generate(
        self,
        params: dict[str, Any],
        sample_rate: int,
        seed: int = 0,
        workspace_root: Path | None = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        import tinysoundfont

        p = self.meta.resolve_params(params)
        root = workspace_root or Path.cwd()
        sf_mgr = SoundFontManager(root)
        sf_path = sf_mgr.resolve(str(p["soundfont"]))
        sf_key = str(sf_path)
        cache_key = (sf_key, sample_rate)
        if cache_key not in _SYNTH_CACHE:
            if sf_key not in _SF2_BYTES_CACHE:
                _SF2_BYTES_CACHE[sf_key] = sf_path.read_bytes()
            synth_inst = tinysoundfont.Synth(gain=0.0, samplerate=sample_rate)
            sfid_inst = synth_inst.sfload(_SF2_BYTES_CACHE[sf_key], max_voices=256)
            _SYNTH_CACHE[cache_key] = (synth_inst, sfid_inst)

        transpose = int(p["transpose"])
        vel_scale = float(p["velocity_scale"])
        is_drums = bool(p["is_drums"])
        prog_num = parse_program_number(p["program"])

        midi_file_str = str(p["midi_file"]).strip()
        timeline: list[tuple[int, int, int, int, int]] = []  # (sample_idx, priority 0=off/1=on, ch, note, vel)
        last_event_s = 0.0

        if midi_file_str:
            mp = Path(midi_file_str)
            if not mp.is_absolute():
                mp = (root / mp).resolve()
            parsed = parse_midi_file(mp, transpose=transpose, velocity_scale=vel_scale)
            for st, en, ch, n, v in parsed:
                timeline.append((max(0, int(round(st * sample_rate))), 1, ch, n, v))
                timeline.append((max(1, int(round(en * sample_rate))), 0, ch, n, 0))
                last_event_s = max(last_event_s, en)
        else:
            parsed_inline = parse_inline_notes(str(p["notes"]), transpose=transpose, velocity_scale=vel_scale)
            ch = 9 if is_drums else 0
            # Subtle organic humanization per variation if variation > 0
            var_idx = int(p.get("_variation_index", 0))
            rng = np.random.default_rng(seed + var_idx * 43) if var_idx > 0 else None
            for st, en, n, v in parsed_inline:
                if rng is not None:
                    st = max(0.0, st + float(rng.uniform(-0.004, 0.005)))
                    v = max(1, min(127, int(v + rng.integers(-6, 7))))
                timeline.append((max(0, int(round(st * sample_rate))), 1, ch, n, v))
                timeline.append((max(1, int(round(en * sample_rate))), 0, ch, n, 0))
                last_event_s = max(last_event_s, en)

        if not timeline:
            return np.zeros((int(sample_rate * 0.2), 2), dtype=np.float32), {
                "source": f"midi_instrument:{sf_path.name}:empty",
                "license": "MIT",
            }

        timeline.sort(key=lambda x: (x[0], x[1]))
        tail_samples = int(round(float(p["tail_ms"]) * sample_rate / 1000.0))
        total_samples = max(64, int(round(last_event_s * sample_rate)) + tail_samples)

        synth, sfid = _SYNTH_CACHE[cache_key]
        # Hard-silence any residual voices across all channels before rendering this clip
        for ch_reset in range(16):
            try:
                synth.sounds_off(ch_reset)
            except Exception:
                pass
        used_channels = sorted({ev[2] for ev in timeline})
        for ch in used_channels:
            drum_mode = is_drums or (ch == 9)
            synth.program_select(ch, sfid, 128 if drum_mode else 0, 0 if drum_mode else prog_num, is_drums=drum_mode)

        chunks: list[np.ndarray] = []
        cursor = 0
        for ev_samp, ev_type, ch, note, vel in timeline:
            ev_samp = min(ev_samp, total_samples)
            if ev_samp > cursor:
                n_frames = ev_samp - cursor
                raw_view = synth.generate_simple(n_frames)
                arr = np.frombuffer(raw_view, dtype=np.float32).reshape(n_frames, 2).copy()
                chunks.append(arr)
                cursor = ev_samp
            if ev_type == 1:
                synth.noteon(ch, note, vel)
            else:
                synth.noteoff(ch, note)

        if total_samples > cursor:
            rem = total_samples - cursor
            raw_view = synth.generate_simple(rem)
            arr = np.frombuffer(raw_view, dtype=np.float32).reshape(rem, 2).copy()
            chunks.append(arr)

        stereo = ensure_stereo(np.concatenate(chunks, axis=0)) * db_to_linear(float(p["gain_db"]))
        peak = float(np.max(np.abs(stereo)))
        if peak > 0.96:
            stereo = (stereo / peak * 0.92).astype(np.float32)

        return stereo, {
            "source": f"midi_instrument:{sf_path.name}:prog_{prog_num}",
            "soundfont": sf_path.name,
            "program": str(p["program"]),
            "license": "MIT (MuseScore_General/FluidR3)" if "musescore" in sf_path.name.lower() or "fluid" in sf_path.name.lower() else "SoundFont/Verify",
        }
