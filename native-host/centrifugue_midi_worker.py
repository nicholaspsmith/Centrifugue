"""Transcribe stems to MIDI. Runs under venv-basicpitch, never the host.

    centrifugue_midi_worker.py <jobs.json> <result.json>

`jobs.json` is what centrifugue_midi.transcribe_stems wrote: one tempo and a
list of {stem, audio, output, notes, params}. `output` is the `.mid` to
write and `notes` a JSON file for the raw note events, which the tab stage
reads; either may be absent. The answer goes to `result.json` rather than
stdout, which Basic Pitch and CoreML both write to.

One process for the whole folder, so the model loads once.
"""

import json
import os
import sys
from pathlib import Path


def note_events(notes):
    """Basic Pitch's note tuples as plain JSON values.

    Each is (start s, end s, MIDI pitch, amplitude, bends): `bends` is one
    integer per analysis frame across the note, in steps of
    1/`bend_steps` of a semitone, or None.
    """
    return [[round(float(start), 4), round(float(end), 4), int(pitch),
             round(float(amplitude), 4),
             None if bends is None else [int(step) for step in bends]]
            for start, end, pitch, amplitude, bends in notes]


def transcribe(jobs, tempo, predict, model, checkpoint=None, bend_steps=3):
    """Run every job; one stem failing does not stop the rest.

    `checkpoint(files, failed)` is called after each stem, so a worker that
    is killed partway has already reported what it finished.
    """
    files, failed = [], []
    for job in jobs:
        output = Path(job["output"]) if job.get("output") else None
        partial = output.with_name(output.name + ".tmp") if output else None
        try:
            _, midi, notes = predict(job["audio"], model, midi_tempo=tempo,
                                     **job["params"])
            if output:
                # Written beside the target and renamed, so a watched
                # folder never shows a half-written file.
                midi.write(str(partial))
                os.replace(partial, output)
        except Exception as exc:  # noqa: BLE001 - reported per stem
            failed.append({"stem": job["stem"], "error": str(exc)[:300]})
            if partial:
                try:
                    partial.unlink()
                except OSError:
                    pass
        else:
            if output:
                files.append({"stem": job["stem"], "filename": output.name,
                              "note_count": len(notes)})
            if job.get("notes"):
                # The tab stage reports a missing file itself, so a failure
                # here must not undo the MIDI that was just written
                try:
                    write_result(Path(job["notes"]), {
                        "stem": job["stem"],
                        "bend_steps_per_semitone": bend_steps,
                        "events": note_events(notes)})
                except Exception as exc:  # noqa: BLE001
                    if not output:
                        failed.append({"stem": job["stem"],
                                       "error": str(exc)[:300]})
        if checkpoint:
            checkpoint(files, failed)
    return files, failed


def write_result(path, result):
    """Replace a JSON file in one step; the host may read it any time."""
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(json.dumps(result))
    os.replace(partial, path)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    request, response = Path(argv[0]), Path(argv[1])
    payload = json.loads(request.read_text())

    result = {"basic_pitch": None, "files": [], "failed": [], "error": None}
    try:
        from importlib.metadata import version
        result["basic_pitch"] = version("basic-pitch")
        from basic_pitch import ICASSP_2022_MODEL_PATH
        from basic_pitch.constants import CONTOURS_BINS_PER_SEMITONE
        from basic_pitch.inference import Model, predict
        model = Model(ICASSP_2022_MODEL_PATH)
    except Exception as exc:  # noqa: BLE001 - a broken venv must still answer
        result["error"] = f"Basic Pitch could not load: {exc}"[:300]
        write_result(response, result)
        return 1

    def checkpoint(files, failed):
        write_result(response, dict(result, files=files, failed=failed))

    checkpoint([], [])
    transcribe(payload.get("jobs") or [], payload.get("tempo") or 120.0,
               predict, model, checkpoint,
               bend_steps=CONTOURS_BINS_PER_SEMITONE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
