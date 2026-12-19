"""Transcribe stems to MIDI. Runs under venv-basicpitch, never the host.

    centrifugue_midi_worker.py <jobs.json> <result.json>

`jobs.json` is what centrifugue_midi.transcribe_stems wrote: one tempo and a
list of {stem, audio, output, params}. The answer goes to `result.json`
rather than stdout, which Basic Pitch and CoreML both write to.

One process for the whole folder, so the model loads once.
"""

import json
import os
import sys
from pathlib import Path


def transcribe(jobs, tempo, predict, model, checkpoint=None):
    """Run every job; one stem failing does not stop the rest.

    `checkpoint(files, failed)` is called after each stem, so a worker that
    is killed partway has already reported what it finished.
    """
    files, failed = [], []
    for job in jobs:
        output = Path(job["output"])
        partial = output.with_name(output.name + ".tmp")
        try:
            _, midi, notes = predict(job["audio"], model, midi_tempo=tempo,
                                     **job["params"])
            # Written beside the target and renamed, so a watched folder
            # never shows a half-written file.
            midi.write(str(partial))
            os.replace(partial, output)
        except Exception as exc:  # noqa: BLE001 - reported per stem
            failed.append({"stem": job["stem"], "error": str(exc)[:300]})
            try:
                partial.unlink()
            except OSError:
                pass
        else:
            files.append({"stem": job["stem"], "filename": output.name,
                          "note_count": len(notes)})
        if checkpoint:
            checkpoint(files, failed)
    return files, failed


def write_result(path, result):
    """Replace the result file in one step; the host may read it any time."""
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
               predict, model, checkpoint)
    return 0


if __name__ == "__main__":
    sys.exit(main())
