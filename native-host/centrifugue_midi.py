"""Per-stem MIDI transcription with Spotify's Basic Pitch.

Basic Pitch lives in its own venv (`venv-basicpitch`): its pins fight the
ones Demucs and audio-separator need, so it never shares `venv-demucs`. The
host therefore only plans the work here and hands it to
`centrifugue_midi_worker.py` under that venv's interpreter.

MIDI is a bonus on top of the stems. Every way this can go wrong -- turned
off, venv missing, the worker crashing, one stem failing -- still returns a
complete info block saying what happened, and never raises.
"""

import json
import math
import os
import subprocess
import tempfile
from pathlib import Path

BACKEND = "basic-pitch"
VENV_NAME = "venv-basicpitch"

# Written into the file when no tempo was detected. Notes still sit at the
# right second; they only stop lining up with a warped clip.
DEFAULT_TEMPO = 120.0

# Unpitched, so transcribing it yields noise. Refused even when configured.
UNPITCHED_STEMS = ("drums",)

DEFAULT_STEMS = ("bass", "vocals", "other", "guitar", "piano")

# Basic Pitch's own defaults, spelled out so every run passes the full set:
# info.json then records exactly what produced a file, and a library upgrade
# cannot quietly change the result.
BASE_PARAMS = {
    "onset_threshold": 0.5,
    "frame_threshold": 0.3,
    "minimum_note_length": 127.7,    # milliseconds
    "minimum_frequency": None,       # Hz
    "maximum_frequency": None,       # Hz
    "multiple_pitch_bends": False,
    "melodia_trick": True,
}

# What each stem changes. A bass line is one note at a time below ~400 Hz,
# and the model's short high ghosts are its usual mistake there. A vocal
# slides between notes, so each note keeps its own bend curve -- which makes
# Basic Pitch write one track per pitch, MIDI having one bend per channel.
STEM_PARAMS = {
    "bass": {"maximum_frequency": 400.0, "minimum_note_length": 180.0,
             "melodia_trick": True},
    "vocals": {"multiple_pitch_bends": True},
}

DEFAULT_SETTINGS = {
    "enabled": True,
    "stems": list(DEFAULT_STEMS),
    "params": {name: dict(values) for name, values in STEM_PARAMS.items()},
}


# Upper bounds for what a config may ask for. JSON happily carries 1e999,
# which Python reads as infinity and Basic Pitch then chokes on for every
# stem; anything past these is a typo, not a setting.
MAX_NOTE_LENGTH_MS = 10000.0
MAX_FREQUENCY_HZ = 20000.0


def _is_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _clean_param(name, value):
    """Return (ok, value) for one configured parameter."""
    if name in ("multiple_pitch_bends", "melodia_trick"):
        return isinstance(value, bool), value
    if name in ("onset_threshold", "frame_threshold"):
        return _is_number(value) and 0 < value < 1, value
    if name == "minimum_note_length":
        return _is_number(value) and 0 < value <= MAX_NOTE_LENGTH_MS, value
    if name in ("minimum_frequency", "maximum_frequency"):
        return value is None or (
            _is_number(value) and 0 < value <= MAX_FREQUENCY_HZ), value
    return False, value


def params_for(stem, overrides=None):
    """The full Basic Pitch parameter set for one stem.

    Layered: Basic Pitch's defaults, then this stem's defaults, then the
    user's config. A malformed or unknown override is dropped on its own, so
    one typo costs one setting rather than the whole block.
    """
    params = dict(BASE_PARAMS)
    params.update(STEM_PARAMS.get(stem, {}))
    if isinstance(overrides, dict):
        for name, value in overrides.items():
            ok, cleaned = _clean_param(name, value)
            if ok:
                params[name] = cleaned
    low, high = params["minimum_frequency"], params["maximum_frequency"]
    if low is not None and high is not None and low >= high:
        defaults = dict(BASE_PARAMS, **STEM_PARAMS.get(stem, {}))
        params["minimum_frequency"] = defaults["minimum_frequency"]
        params["maximum_frequency"] = defaults["maximum_frequency"]
    return params


def midi_settings(config):
    """Sanitise the `midi` block of the config. Never raises."""
    raw = (config or {}).get("midi")
    if not isinstance(raw, dict):
        raw = {}

    enabled = raw.get("enabled", DEFAULT_SETTINGS["enabled"])
    if not isinstance(enabled, bool):
        enabled = DEFAULT_SETTINGS["enabled"]

    stems = raw.get("stems")
    if (not isinstance(stems, list)
            or not all(isinstance(name, str) and name for name in stems)):
        stems = list(DEFAULT_STEMS)
    stems = [name for name in dict.fromkeys(stems) if name not in UNPITCHED_STEMS]

    overrides = raw.get("params")
    if not isinstance(overrides, dict):
        overrides = {}

    return {
        "enabled": enabled,
        "stems": stems,
        "params": {name: params_for(name, overrides.get(name)) for name in stems},
    }


def stem_params(config, stem):
    """Basic Pitch settings for one stem, whether or not `midi.stems` has it."""
    raw = (config or {}).get("midi")
    overrides = raw.get("params") if isinstance(raw, dict) else None
    return params_for(
        stem, overrides.get(stem) if isinstance(overrides, dict) else None)


def resolve_tempo(bpm):
    """(tempo, source) for the MIDI file: the detected BPM, else 120."""
    if _is_number(bpm) and bpm > 0:
        return float(bpm), "analysis"
    return DEFAULT_TEMPO, "default"


def midi_path(audio_path):
    """`bass_124bpm_Fmin.flac` -> `bass_124bpm_Fmin.mid`, beside the audio."""
    return Path(audio_path).with_suffix(".mid")


def plan_jobs(stems, settings, only=None):
    """One job per configured stem that exists, in the configured order.

    `only` narrows that to the named stems, for redoing part of a folder.
    """
    jobs = []
    for name in settings["stems"]:
        if only is not None and name not in only:
            continue
        if name in stems:
            audio = Path(stems[name])
            jobs.append({
                "stem": name,
                "audio": str(audio),
                "output": str(midi_path(audio)),
                "params": settings["params"][name],
            })
    return jobs


def info_block(enabled, reason=None, version=None, tempo=None,
               tempo_source=None, files=None, failed=None):
    """The `midi` object for info.json. Every key is always present."""
    return {
        "enabled": bool(enabled),
        "reason": reason,
        "backend": BACKEND if enabled else None,
        "basic_pitch": version,
        "tempo_used": tempo,
        "tempo_source": tempo_source,
        "files": list(files or []),
        "failed": list(failed or []),
    }


def find_python(project_root):
    """The Basic Pitch venv's interpreter, or None when it is not installed."""
    python = Path(project_root) / VENV_NAME / "bin" / "python"
    return python if python.exists() else None


def _discard_partials(jobs):
    """Remove `<name>.mid.tmp` files a killed worker left behind."""
    for job in jobs:
        if not job.get("output"):
            continue
        try:
            os.unlink(job["output"] + ".tmp")
        except OSError:
            pass


NOT_INSTALLED = f"{VENV_NAME} is not installed; run install.sh"


def _notes_jobs(stems, config, notes, skip=()):
    """Jobs that only hand a stem's note events on, writing no `.mid`."""
    return [{"stem": name, "audio": str(stems[name]), "output": None,
             "notes": str(path), "params": stem_params(config, name)}
            for name, path in (notes or {}).items()
            if name in stems and name not in skip
            and name not in UNPITCHED_STEMS]


def run_json_worker(script, request, python, timeout, run=subprocess.run):
    """Run a worker script under the Basic Pitch venv. Returns (payload, stopped).

    The worker is given a request file and a result file. `payload` is what
    it reported, `{}` when it reported nothing; `stopped` says why it ended
    early, or None.
    """
    worker = Path(__file__).resolve().parent / script
    stopped = None
    with tempfile.TemporaryDirectory(prefix="centrifugue-worker-") as scratch:
        asked = Path(scratch) / "jobs.json"
        response = Path(scratch) / "result.json"
        asked.write_text(json.dumps(request))
        try:
            # The result comes back in a file: Basic Pitch and CoreML both
            # print to stdout, so stdout cannot carry JSON.
            result = run([str(python), str(worker), str(asked), str(response)],
                         capture_output=True, text=True, timeout=timeout)
            if result.returncode != 0:
                tail = (result.stderr or "").strip()[-300:]
                stopped = (f"worker exited {result.returncode}"
                           + (f": {tail}" if tail else ""))
        except subprocess.TimeoutExpired:
            stopped = f"worker timed out after {timeout} s"
        except (OSError, subprocess.SubprocessError) as exc:
            stopped = f"worker failed to run: {exc}"
        # The worker rewrites its result after every stem, so whatever it
        # finished before a crash or timeout is still read here.
        try:
            payload = json.loads(response.read_text())
        except (OSError, ValueError):
            payload = None
    if not isinstance(payload, dict):
        payload = {}
    return payload, stopped


def _run_worker(jobs, tempo, python, timeout, run):
    """Run Basic Pitch over `jobs`, clearing up after a worker that died."""
    payload, stopped = run_json_worker(
        "centrifugue_midi_worker.py", {"tempo": tempo, "jobs": jobs},
        python, timeout, run)
    if stopped:
        _discard_partials(jobs)
    return payload, stopped


def _problems(jobs, payload, stopped):
    """{stem: why} for every job the worker did not finish."""
    cause = payload.get("error") or stopped or "worker gave no result"
    found = {entry.get("stem"): entry.get("error") or cause
             for entry in payload.get("failed") or []}
    done = {entry.get("stem") for entry in payload.get("files") or []}
    for job in jobs:
        finished = (job["stem"] in done if job.get("output")
                    else os.path.exists(job["notes"]))
        if not finished:
            found.setdefault(job["stem"], cause)
    return found


def collect_notes(stems, config, python, notes, log=None, timeout=1800,
                  run=subprocess.run):
    """Run Basic Pitch for note events alone, leaving every `.mid` as it is.

    `notes` maps stem name -> the JSON file to write. Returns {stem: why}
    for the stems that got none.
    """
    jobs = _notes_jobs(stems, config, notes)
    if python is None:
        return {job["stem"]: NOT_INSTALLED for job in jobs}
    if not jobs:
        return {}
    payload, stopped = _run_worker(jobs, DEFAULT_TEMPO, python, timeout, run)
    problems = _problems(jobs, payload, stopped)
    if log:
        for stem, why in problems.items():
            log(f"no note events for {stem}: {why}")
    return problems


def transcribe_stems(stems, config, bpm, python, log=None, timeout=1800,
                     run=subprocess.run, only=None, notes=None,
                     problems=None):
    """Write a `.mid` beside each pitched stem. Returns the info block.

    `stems` maps stem name -> audio path (postprocess.find_stems). `python`
    is the Basic Pitch interpreter, or None when the venv is missing.
    `only` restricts the run to those stems.

    `notes` maps stem name -> a JSON file that should receive that stem's
    raw note events, for the tab stage: one Basic Pitch run then serves
    both. Those stems are run even when MIDI is off or does not list them.
    `problems`, when given, is filled with {stem: why} for them.
    """
    def note(message):
        if log:
            log(message)

    settings = midi_settings(config)
    disabled = info_block(False, reason="disabled in config")
    if python is None:
        for name in notes or {}:
            if problems is not None:
                problems[name] = NOT_INSTALLED
        if not settings["enabled"]:
            return disabled
        note(f"{VENV_NAME} not found; skipping MIDI")
        return info_block(True, reason=NOT_INSTALLED)

    jobs = plan_jobs(stems, settings, only) if settings["enabled"] else []
    for job in jobs:
        if job["stem"] in (notes or {}):
            job["notes"] = str(notes[job["stem"]])
    extra = _notes_jobs(stems, config, notes,
                        skip={job["stem"] for job in jobs})
    nothing = (info_block(True, reason="no pitched stems to transcribe")
               if settings["enabled"] else disabled)
    if not jobs and not extra:
        return nothing

    tempo, tempo_source = resolve_tempo(bpm)
    params = {job["stem"]: job["params"] for job in jobs}
    payload, stopped = _run_worker(jobs + extra, tempo, python, timeout, run)
    if stopped:
        note(f"MIDI {stopped}")
    if problems is not None:
        found = _problems(jobs + extra, payload, stopped)
        for job in jobs + extra:
            if job.get("notes") and not os.path.exists(job["notes"]):
                problems[job["stem"]] = found.get(
                    job["stem"], "no note events were written")
    if not jobs:
        return nothing

    ours = {job["stem"] for job in jobs}
    files = []
    for entry in payload.get("files") or []:
        stem = entry.get("stem")
        if stem not in ours:
            continue
        files.append({
            "stem": stem,
            "filename": entry.get("filename"),
            "note_count": entry.get("note_count"),
            "params": params.get(stem),
        })
    failed = [{"stem": entry.get("stem"), "error": entry.get("error")}
              for entry in payload.get("failed") or []
              if entry.get("stem") in ours]
    # A stem the worker never reported on is a failure too, not a silence
    accounted = {entry["stem"] for entry in files + failed}
    cause = payload.get("error") or stopped or "worker gave no result"
    failed += [{"stem": job["stem"], "error": cause}
               for job in jobs if job["stem"] not in accounted]
    for entry in failed:
        note(f"MIDI failed for {entry['stem']}: {entry['error']}")

    return info_block(
        True, version=payload.get("basic_pitch"), tempo=tempo,
        tempo_source=tempo_source, files=files, failed=failed,
        reason=None if files else cause)


def existing_midi(stems):
    """Stem names that already have a `.mid` beside their audio."""
    return [name for name, audio in stems.items()
            if os.path.exists(midi_path(audio))]


def will_run(config, python):
    """True when a job is going to spend time transcribing."""
    return midi_settings(config)["enabled"] and python is not None


def stale_stems(block, bpm, stems, path_for=midi_path):
    """Stems whose recorded MIDI was written at a tempo that no longer holds.

    The notes in a `.mid` are placed by beat, so after a re-analysis lands on
    a different BPM the file stops lining up with its stem. Deliberately
    narrow: only files this tool recorded writing are named, and only when
    there is a real new tempo to write them at. A `.mid` with no record in
    info.json may be the user's own and is never offered up.
    """
    if not isinstance(block, dict) or resolve_tempo(bpm)[1] != "analysis":
        return []
    if block.get("tempo_used") == resolve_tempo(bpm)[0]:
        return []
    recorded = [entry.get("stem") for entry in block.get("files") or []
                if isinstance(entry, dict)]
    return [name for name in recorded
            if name in stems and os.path.exists(path_for(stems[name]))]


def follow_renames(block, stems, path_for=midi_path):
    """Point the recorded filenames at where a rename left the files.

    A re-analysis can change the key and keep the tempo: the `.mid` files
    move with their stems and nothing is transcribed again, so the record
    has to be corrected by hand. Returns True when anything changed.
    """
    changed = False
    if not isinstance(block, dict):
        return changed
    for entry in block.get("files") or []:
        if not isinstance(entry, dict) or entry.get("stem") not in stems:
            continue
        current = path_for(stems[entry["stem"]])
        if current.name != entry.get("filename") and current.exists():
            entry["filename"] = current.name
            changed = True
    return changed


def merge_blocks(old, new):
    """Fold a partial re-run into the block already in info.json.

    Stems the new run covered replace their old entries; the rest are kept,
    so redoing two stems does not erase the record of the third.
    """
    if not isinstance(old, dict):
        return new
    redone = {entry["stem"] for entry in new["files"] + new["failed"]}
    merged = dict(new)
    for key in ("files", "failed"):
        kept = [entry for entry in old.get(key) or []
                if isinstance(entry, dict) and entry.get("stem") not in redone]
        merged[key] = kept + new[key]
    if merged["files"]:
        merged["reason"] = None
    return merged
