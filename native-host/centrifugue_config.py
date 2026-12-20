"""User configuration for Centrifugue.

The host owns ~/.centrifugue/config.json. A missing or broken file must
never fail a job -- callers always get a usable config back.
"""

import copy
import json
import os
from pathlib import Path

from centrifugue_midi import DEFAULT_SETTINGS as _MIDI_DEFAULTS
from centrifugue_tab import DEFAULT_SETTINGS as _TAB_DEFAULTS

DEFAULT_CONFIG = {
    "output_dir": "~/Downloads",
    "naming": {"style": "lowercase_ascii", "max_length": 80},
    "write_info_json": True,
    "cookies_from_browser": "auto",
    "max_paused_jobs": 2,
    # Key/BPM detection and the Ableton hand-off. Detection is cheap next to
    # separation (seconds against minutes), so it is on by default; each way
    # of delivering the result can be turned off independently.
    "analysis": {
        "enabled": True,
        "rename_files": True,
        "write_tags": True,
        "write_als": True,
        # One .alc Live Clip per stem. These are what carries the tempo
        # when a stem is dragged into an existing Set -- Live reads nothing
        # from the audio file itself and would otherwise guess per file.
        "write_alc": True,
        # .asd writing is not implemented -- see
        # centrifugue_ableton.describe_asd_support() for why.
        "write_asd": False,
        "tempo_min": 70.0,
        "tempo_max": 180.0,
    },
    # A .mid beside each pitched stem, transcribed by Basic Pitch in its own
    # venv. `stems` picks which; `params` overrides Basic Pitch settings per
    # stem. The defaults and what is accepted live in centrifugue_midi.
    "midi": copy.deepcopy(_MIDI_DEFAULTS),
    # A Guitar Pro .gp5 beside each guitar and bass stem, written from the
    # same Basic Pitch run as the MIDI. The tunings, the grid and the
    # fingering weights are described in centrifugue_tab.
    "tab": copy.deepcopy(_TAB_DEFAULTS),
}


def get_config_path():
    return Path.home() / ".centrifugue" / "config.json"


def _merge(base, overrides):
    merged = copy.deepcopy(base)
    for key, value in (overrides or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config():
    """Return the effective config. Never raises."""
    try:
        raw = json.loads(get_config_path().read_text())
        if not isinstance(raw, dict):
            return copy.deepcopy(DEFAULT_CONFIG)
        return _merge(DEFAULT_CONFIG, raw)
    except (OSError, ValueError):
        return copy.deepcopy(DEFAULT_CONFIG)


def get_output_dir(config=None):
    cfg = config if config is not None else load_config()
    raw = cfg.get("output_dir") or DEFAULT_CONFIG["output_dir"]
    return Path(os.path.expanduser(str(raw))).expanduser()


def _validate(candidate):
    out = candidate.get("output_dir")
    if out is not None and not isinstance(out, str):
        raise ValueError("output_dir must be a string")
    if out is not None:
        path = Path(os.path.expanduser(out))
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValueError(f"output_dir is not writable: {exc}") from exc
        if not os.access(path, os.W_OK):
            raise ValueError(f"output_dir is not writable: {path}")


def parse_folder_choice(returncode, stdout, stderr):
    """Interpret an osascript `choose folder` result.

    Pure so the edge cases can be tested without opening a dialog. A user
    cancelling is a normal outcome, not an error, and must be reported
    distinctly so the UI stays quiet instead of showing a failure.
    """
    if returncode != 0:
        text = (stderr or "").strip()
        if "User canceled" in text or "-128" in text:
            return {"success": False, "cancelled": True, "error": "Cancelled"}
        return {"success": False, "error": text or "Folder chooser failed"}

    chosen = (stdout or "").strip()
    if not chosen:
        return {"success": False, "cancelled": True, "error": "Cancelled"}

    # `POSIX path of` appends a slash to folders; keep it only for root
    if len(chosen) > 1:
        chosen = chosen.rstrip("/") or "/"
    return {"success": True, "output_dir": chosen}


def save_config(updates):
    """Merge updates into the stored config and persist. Raises ValueError."""
    merged = _merge(load_config(), updates)
    _validate(merged)
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, indent=2) + "\n")
    return merged
