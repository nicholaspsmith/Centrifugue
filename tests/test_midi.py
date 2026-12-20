"""MIDI planning: settings, per-stem parameters, tempo, and the info block.

Basic Pitch itself is never loaded here -- the worker subprocess is replaced
by a function that writes the result file the real one would.
"""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import centrifugue_midi as midi
import centrifugue_midi_worker as worker

INFO_KEYS = {"enabled", "reason", "backend", "basic_pitch", "tempo_used",
             "tempo_source", "files", "failed"}


def _stems(tmp_path, *names):
    stems = {}
    for name in names:
        path = tmp_path / name
        path.write_bytes(b"\x00")
        stems[name.split("_")[0].split(".")[0]] = path
    return stems


def _fake_worker(payload=None, returncode=0, stderr="", seen=None):
    """Stand in for subprocess.run: answer the way the worker would."""
    def run(command, **kwargs):
        request = json.loads(Path(command[2]).read_text())
        if seen is not None:
            seen.update(command=command, request=request, kwargs=kwargs)
        if payload is not None:
            answer = payload(request) if callable(payload) else payload
            Path(command[3]).write_text(json.dumps(answer))
        return SimpleNamespace(returncode=returncode, stdout="junk", stderr=stderr)
    return run


def _all_ok(request):
    return {"basic_pitch": "0.4.0", "error": None, "failed": [],
            "files": [{"stem": job["stem"], "filename": Path(job["output"]).name,
                       "note_count": 7} for job in request["jobs"]]}


# -- per-stem parameters ----------------------------------------------------

def test_bass_is_capped_and_asks_for_longer_notes():
    params = midi.params_for("bass")
    assert params["maximum_frequency"] == 400.0
    assert params["minimum_note_length"] == 180.0
    assert params["melodia_trick"] is True


def test_vocals_keep_a_bend_curve_per_note():
    assert midi.params_for("vocals")["multiple_pitch_bends"] is True
    assert midi.params_for("other")["multiple_pitch_bends"] is False


def test_stems_without_overrides_use_basic_pitch_defaults():
    for stem in ("other", "guitar", "piano"):
        assert midi.params_for(stem) == midi.BASE_PARAMS


def test_every_stem_gets_the_full_parameter_set():
    for stem in ("bass", "vocals", "other", "anything"):
        assert set(midi.params_for(stem)) == set(midi.BASE_PARAMS)


def test_config_overrides_one_parameter_and_keeps_the_rest():
    params = midi.params_for("bass", {"maximum_frequency": 300})
    assert params["maximum_frequency"] == 300
    assert params["minimum_note_length"] == 180.0


def test_malformed_overrides_fall_back_one_at_a_time():
    params = midi.params_for("bass", {
        "maximum_frequency": "high",       # not a number
        "minimum_note_length": -5,         # not positive
        "onset_threshold": 1.5,            # outside 0..1
        "melodia_trick": "yes",            # not a bool
        "midi_tempo": 90,                  # not the user's to set
        "frame_threshold": 0.2,            # the one good value
    })
    assert params == dict(midi.params_for("bass"), frame_threshold=0.2)


def test_infinite_and_absurd_values_are_rejected():
    # JSON reads 1e999 as infinity; passed on, it fails every stem.
    params = midi.params_for("other", {
        "minimum_note_length": float("inf"),
        "minimum_frequency": float("nan"),
        "maximum_frequency": 1e308,
        "onset_threshold": float("inf"),
    })
    assert params == midi.BASE_PARAMS
    assert midi.params_for("other", {"minimum_note_length": 10001}) == midi.BASE_PARAMS
    assert midi.params_for("other", {"maximum_frequency": 20000})[
        "maximum_frequency"] == 20000


def test_a_boolean_is_not_accepted_as_a_number():
    assert midi.params_for("bass", {"maximum_frequency": True}) == midi.params_for("bass")


def test_an_inverted_frequency_range_is_dropped():
    params = midi.params_for("bass", {"minimum_frequency": 500})
    assert (params["minimum_frequency"], params["maximum_frequency"]) == (None, 400.0)


def test_overrides_that_are_not_a_dict_are_ignored():
    assert midi.params_for("bass", ["maximum_frequency", 300]) == midi.params_for("bass")


# -- settings ---------------------------------------------------------------

def test_settings_default_when_the_block_is_missing_or_wrong():
    expected = midi.midi_settings({})
    assert expected["enabled"] is True
    assert expected["stems"] == ["bass", "vocals", "other", "guitar", "piano"]
    for broken in (None, {"midi": None}, {"midi": "on"}, {"midi": []}):
        assert midi.midi_settings(broken) == expected


def test_settings_fall_back_per_field():
    settings = midi.midi_settings({"midi": {
        "enabled": "true", "stems": "bass", "params": ["nope"]}})
    assert settings == midi.midi_settings({})


def test_a_bad_stem_list_falls_back_whole():
    for stems in (["bass", 3], ["bass", ""], {"bass": True}):
        assert midi.midi_settings({"midi": {"stems": stems}})["stems"] == \
            list(midi.DEFAULT_STEMS)


def test_drums_are_never_transcribed_even_when_asked_for():
    settings = midi.midi_settings({"midi": {"stems": ["drums", "bass", "bass"]}})
    assert settings["stems"] == ["bass"]
    assert list(settings["params"]) == ["bass"]


def test_enabled_false_is_respected():
    assert midi.midi_settings({"midi": {"enabled": False}})["enabled"] is False


# -- tempo and naming -------------------------------------------------------

def test_detected_tempo_is_passed_through_exactly():
    assert midi.resolve_tempo(101.33) == (101.33, "analysis")


def test_unknown_tempo_falls_back_to_120():
    for bpm in (None, 0, -3, "fast", True):
        assert midi.resolve_tempo(bpm) == (120.0, "default")


def test_midi_sits_beside_the_audio_with_the_same_name():
    assert midi.midi_path("/x/bass_124bpm_Fmin.flac") == Path("/x/bass_124bpm_Fmin.mid")
    assert midi.midi_path("/x/vocals.mp3") == Path("/x/vocals.mid")


def test_jobs_follow_the_configured_order_and_skip_missing_stems(tmp_path):
    stems = _stems(tmp_path, "other_90bpm_Amin.flac", "drums_90bpm_Amin.flac",
                   "bass_90bpm_Amin.flac")
    jobs = midi.plan_jobs(stems, midi.midi_settings({}))
    assert [job["stem"] for job in jobs] == ["bass", "other"]
    assert jobs[0]["output"] == str(tmp_path / "bass_90bpm_Amin.mid")
    assert jobs[0]["params"]["maximum_frequency"] == 400.0


def test_jobs_can_be_narrowed_to_named_stems(tmp_path):
    stems = _stems(tmp_path, "bass.flac", "vocals.flac", "other.flac")
    jobs = midi.plan_jobs(stems, midi.midi_settings({}), only=["other", "bass"])
    assert [job["stem"] for job in jobs] == ["bass", "other"]


def test_existing_midi_lists_only_stems_that_have_a_file(tmp_path):
    stems = _stems(tmp_path, "bass.flac", "vocals.flac")
    (tmp_path / "bass.mid").write_bytes(b"MThd")
    assert midi.existing_midi(stems) == ["bass"]


def test_will_run_needs_both_the_setting_and_the_venv():
    assert midi.will_run({}, "/venv/python") is True
    assert midi.will_run({}, None) is False
    assert midi.will_run({"midi": {"enabled": False}}, "/venv/python") is False


def _recorded(tempo, *stems):
    return midi.info_block(True, tempo=tempo, tempo_source="analysis",
                           files=[{"stem": name} for name in stems])


def test_recorded_midi_goes_stale_when_the_tempo_moves(tmp_path):
    stems = _stems(tmp_path, "bass.flac", "vocals.flac")
    (tmp_path / "bass.mid").write_bytes(b"MThd")
    (tmp_path / "vocals.mid").write_bytes(b"MThd")
    block = _recorded(101.33, "bass", "vocals")
    assert midi.stale_stems(block, 101.33, stems) == []
    assert midi.stale_stems(block, 98.0, stems) == ["bass", "vocals"]


def test_midi_with_no_record_is_never_offered_for_rewriting(tmp_path):
    # It may be the user's own edit; only files this tool recorded are ours.
    stems = _stems(tmp_path, "bass.flac")
    (tmp_path / "bass.mid").write_bytes(b"MThd")
    assert midi.stale_stems(None, 98.0, stems) == []
    assert midi.stale_stems({"tempo_used": 120.0, "files": []}, 98.0, stems) == []


def test_only_recorded_stems_that_still_have_a_file_are_stale(tmp_path):
    stems = _stems(tmp_path, "bass.flac", "vocals.flac", "other.flac")
    (tmp_path / "bass.mid").write_bytes(b"MThd")
    (tmp_path / "other.mid").write_bytes(b"MThd")     # not in the record
    block = _recorded(101.33, "bass", "vocals")       # vocals.mid was deleted
    assert midi.stale_stems(block, 98.0, stems) == ["bass"]


def test_losing_the_tempo_does_not_make_good_midi_stale(tmp_path):
    # A re-analysis that finds a key but no BPM must not rewrite at 120.
    stems = _stems(tmp_path, "bass.flac")
    (tmp_path / "bass.mid").write_bytes(b"MThd")
    assert midi.stale_stems(_recorded(101.33, "bass"), None, stems) == []


def test_the_record_follows_a_rename_that_kept_the_tempo(tmp_path):
    # Key changed, tempo did not: the files moved, nothing was transcribed.
    stems = _stems(tmp_path, "bass_124bpm_Amin.flac", "vocals_124bpm_Amin.flac")
    (tmp_path / "bass_124bpm_Amin.mid").write_bytes(b"MThd")
    block = midi.info_block(True, tempo=124.0, tempo_source="analysis", files=[
        {"stem": "bass", "filename": "bass_124bpm_Fmin.mid"},
        {"stem": "vocals", "filename": "vocals_124bpm_Fmin.mid"}])
    assert midi.follow_renames(block, stems) is True
    assert [f["filename"] for f in block["files"]] == [
        "bass_124bpm_Amin.mid",       # moved with its stem
        "vocals_124bpm_Fmin.mid"]     # no file at the new name: left alone
    assert midi.follow_renames(block, stems) is False
    assert midi.follow_renames(None, stems) is False


def test_a_partial_rerun_keeps_the_record_of_the_other_stems():
    old = midi.info_block(True, version="0.4.0", tempo=101.33,
                          tempo_source="analysis",
                          files=[{"stem": "bass", "note_count": 1},
                                 {"stem": "vocals", "note_count": 2}],
                          failed=[{"stem": "other", "error": "boom"}])
    new = midi.info_block(True, version="0.4.0", tempo=98.0,
                          tempo_source="analysis",
                          files=[{"stem": "bass", "note_count": 9},
                                 {"stem": "other", "note_count": 4}])
    merged = midi.merge_blocks(old, new)
    assert merged["tempo_used"] == 98.0
    assert merged["files"] == [{"stem": "vocals", "note_count": 2},
                               {"stem": "bass", "note_count": 9},
                               {"stem": "other", "note_count": 4}]
    assert merged["failed"] == []
    assert set(merged) == INFO_KEYS


def test_merging_into_nothing_is_the_new_block():
    new = midi.info_block(True, files=[{"stem": "bass"}])
    assert midi.merge_blocks(None, new) == new


# -- info block -------------------------------------------------------------

def test_info_block_always_has_every_key():
    assert set(midi.info_block(False, reason="disabled in config")) == INFO_KEYS
    assert set(midi.info_block(True)) == INFO_KEYS


def test_a_disabled_block_names_no_backend():
    block = midi.info_block(False, reason="disabled in config")
    assert block["backend"] is None and block["basic_pitch"] is None
    assert block["tempo_used"] is None and block["files"] == []


# -- transcribe_stems -------------------------------------------------------

def test_disabled_never_starts_the_worker(tmp_path):
    def run(*args, **kwargs):
        raise AssertionError("worker must not run")
    block = midi.transcribe_stems(_stems(tmp_path, "bass.flac"),
                                  {"midi": {"enabled": False}}, 120,
                                  "/venv/python", run=run)
    assert block["enabled"] is False and block["reason"] == "disabled in config"
    assert set(block) == INFO_KEYS


def test_a_missing_venv_is_reported_not_raised(tmp_path):
    block = midi.transcribe_stems(_stems(tmp_path, "bass.flac"), {}, 120, None)
    assert block["enabled"] is True and block["files"] == []
    assert "venv-basicpitch" in block["reason"]
    assert set(block) == INFO_KEYS


def test_nothing_pitched_is_reported(tmp_path):
    block = midi.transcribe_stems(_stems(tmp_path, "drums.flac"), {}, 120,
                                  "/venv/python")
    assert block["reason"] == "no pitched stems to transcribe"


def test_the_worker_gets_the_tempo_and_each_stems_parameters(tmp_path):
    seen = {}
    stems = _stems(tmp_path, "bass_101bpm_Fmin.flac", "vocals_101bpm_Fmin.flac",
                   "drums_101bpm_Fmin.flac")
    block = midi.transcribe_stems(stems, {}, 101.33, "/venv/python",
                                  run=_fake_worker(_all_ok, seen=seen))

    assert seen["command"][0] == "/venv/python"
    assert seen["command"][1].endswith("centrifugue_midi_worker.py")
    assert seen["request"]["tempo"] == 101.33
    assert [job["stem"] for job in seen["request"]["jobs"]] == ["bass", "vocals"]
    assert seen["request"]["jobs"][1]["params"]["multiple_pitch_bends"] is True

    assert set(block) == INFO_KEYS
    assert block["reason"] is None
    assert block["backend"] == "basic-pitch" and block["basic_pitch"] == "0.4.0"
    assert (block["tempo_used"], block["tempo_source"]) == (101.33, "analysis")
    assert block["files"][0] == {
        "stem": "bass", "filename": "bass_101bpm_Fmin.mid", "note_count": 7,
        "params": midi.params_for("bass")}


def test_no_detected_tempo_writes_120_and_says_so(tmp_path):
    seen = {}
    block = midi.transcribe_stems(_stems(tmp_path, "bass.flac"), {}, None,
                                  "/venv/python",
                                  run=_fake_worker(_all_ok, seen=seen))
    assert seen["request"]["tempo"] == 120.0
    assert (block["tempo_used"], block["tempo_source"]) == (120.0, "default")


def test_one_failed_stem_keeps_the_others(tmp_path):
    payload = {"basic_pitch": "0.4.0", "error": None,
               "files": [{"stem": "bass", "filename": "bass.mid", "note_count": 3}],
               "failed": [{"stem": "vocals", "error": "boom"}]}
    logged = []
    block = midi.transcribe_stems(_stems(tmp_path, "bass.flac", "vocals.flac"),
                                  {}, 120, "/venv/python", log=logged.append,
                                  run=_fake_worker(payload))
    assert [f["stem"] for f in block["files"]] == ["bass"]
    assert block["failed"] == [{"stem": "vocals", "error": "boom"}]
    assert block["reason"] is None
    assert any("vocals" in line for line in logged)


def test_a_worker_that_cannot_load_basic_pitch_explains_itself(tmp_path):
    payload = {"basic_pitch": "0.4.0", "files": [], "failed": [],
               "error": "Basic Pitch could not load: no coremltools"}
    block = midi.transcribe_stems(_stems(tmp_path, "bass.flac"), {}, 120,
                                  "/venv/python",
                                  run=_fake_worker(payload, returncode=1))
    assert block["files"] == [] and "coremltools" in block["reason"]


def test_a_crashed_worker_is_reported_with_its_stderr(tmp_path):
    block = midi.transcribe_stems(
        _stems(tmp_path, "bass.flac"), {}, 120, "/venv/python",
        run=_fake_worker(None, returncode=-9, stderr="Killed"))
    assert block["files"] == []
    assert "exited -9" in block["reason"] and "Killed" in block["reason"]
    assert block["failed"] == [{"stem": "bass", "error": block["reason"]}]
    assert set(block) == INFO_KEYS


def test_stems_finished_before_a_timeout_are_still_recorded(tmp_path):
    # The worker rewrites its result after each stem; a timeout must not
    # leave bass.mid on disk while info.json claims there is no MIDI.
    stems = _stems(tmp_path, "bass.flac", "vocals.flac")
    (tmp_path / "vocals.mid.tmp").write_bytes(b"half")

    def run(command, **kwargs):
        Path(command[3]).write_text(json.dumps({
            "basic_pitch": "0.4.0", "error": None, "failed": [],
            "files": [{"stem": "bass", "filename": "bass.mid", "note_count": 5}]}))
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))

    block = midi.transcribe_stems(stems, {}, 120, "/venv/python", run=run)
    assert [f["stem"] for f in block["files"]] == ["bass"]
    assert block["reason"] is None
    assert [f["stem"] for f in block["failed"]] == ["vocals"]
    assert block["failed"][0]["error"] == "worker timed out after 1800 s"
    assert not (tmp_path / "vocals.mid.tmp").exists()


def test_a_stem_the_worker_never_mentions_counts_as_failed(tmp_path):
    payload = {"basic_pitch": "0.4.0", "error": None, "failed": [],
               "files": [{"stem": "bass", "filename": "bass.mid", "note_count": 5}]}
    block = midi.transcribe_stems(_stems(tmp_path, "bass.flac", "vocals.flac"),
                                  {}, 120, "/venv/python",
                                  run=_fake_worker(payload))
    assert block["failed"] == [{"stem": "vocals", "error": "worker gave no result"}]


def test_only_limits_which_stems_reach_the_worker(tmp_path):
    seen = {}
    midi.transcribe_stems(_stems(tmp_path, "bass.flac", "vocals.flac"), {}, 120,
                          "/venv/python", only=["vocals"],
                          run=_fake_worker(_all_ok, seen=seen))
    assert [job["stem"] for job in seen["request"]["jobs"]] == ["vocals"]


def test_a_worker_that_cannot_start_or_times_out_is_reported(tmp_path):
    def missing(*args, **kwargs):
        raise OSError("no such file")

    def slow(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))

    for run, why in ((missing, "worker failed to run"), (slow, "worker timed out")):
        block = midi.transcribe_stems(_stems(tmp_path, "bass.flac"), {}, 120,
                                      "/venv/python", run=run)
        assert block["files"] == [] and why in block["reason"]
        assert block["tempo_used"] == 120.0


def test_find_python_needs_the_venv_to_exist(tmp_path):
    assert midi.find_python(tmp_path) is None
    python = tmp_path / "venv-basicpitch" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("")
    assert midi.find_python(tmp_path) == python


# -- worker -----------------------------------------------------------------

class _Midi:
    def __init__(self, fail=False):
        self.fail = fail

    def write(self, path):
        if self.fail:
            raise OSError("disk full")
        Path(path).write_bytes(b"MThd")


def test_worker_writes_each_file_and_counts_its_notes(tmp_path):
    calls = []

    def predict(audio, model, **kwargs):
        calls.append((audio, model, kwargs))
        return None, _Midi(), [1, 2, 3]

    jobs = [{"stem": "bass", "audio": "bass.flac",
             "output": str(tmp_path / "bass.mid"),
             "params": {"maximum_frequency": 400.0}}]
    files, failed = worker.transcribe(jobs, 101.33, predict, "MODEL")

    assert files == [{"stem": "bass", "filename": "bass.mid", "note_count": 3}]
    assert failed == []
    assert calls == [("bass.flac", "MODEL",
                      {"midi_tempo": 101.33, "maximum_frequency": 400.0})]
    assert (tmp_path / "bass.mid").read_bytes() == b"MThd"
    assert not (tmp_path / "bass.mid.tmp").exists()


def test_worker_reports_after_every_stem(tmp_path):
    reports = []

    def predict(audio, model, **kwargs):
        if audio == "vocals.flac":
            raise RuntimeError("bad audio")
        return None, _Midi(), [1]

    jobs = [{"stem": name, "audio": f"{name}.flac",
             "output": str(tmp_path / f"{name}.mid"), "params": {}}
            for name in ("bass", "vocals", "other")]
    worker.transcribe(jobs, 120.0, predict, None,
                      checkpoint=lambda files, failed: reports.append(
                          ([f["stem"] for f in files], [f["stem"] for f in failed])))
    assert reports == [(["bass"], []), (["bass"], ["vocals"]),
                       (["bass", "other"], ["vocals"])]


def test_worker_result_file_is_replaced_whole(tmp_path):
    path = tmp_path / "result.json"
    worker.write_result(path, {"files": [1]})
    worker.write_result(path, {"files": [1, 2]})
    assert json.loads(path.read_text()) == {"files": [1, 2]}
    assert list(tmp_path.iterdir()) == [path]


def test_worker_carries_on_after_a_stem_fails(tmp_path):
    def predict(audio, model, **kwargs):
        if audio == "vocals.flac":
            raise RuntimeError("bad audio")
        return None, _Midi(), []

    jobs = [{"stem": "vocals", "audio": "vocals.flac",
             "output": str(tmp_path / "vocals.mid"), "params": {}},
            {"stem": "bass", "audio": "bass.flac",
             "output": str(tmp_path / "bass.mid"), "params": {}}]
    files, failed = worker.transcribe(jobs, 120.0, predict, None)

    assert [f["stem"] for f in files] == ["bass"]
    assert failed == [{"stem": "vocals", "error": "bad audio"}]
    assert not (tmp_path / "vocals.mid").exists()


def test_worker_leaves_no_partial_file_when_the_write_fails(tmp_path):
    def predict(audio, model, **kwargs):
        return None, _Midi(fail=True), []

    jobs = [{"stem": "bass", "audio": "bass.flac",
             "output": str(tmp_path / "bass.mid"), "params": {}}]
    files, failed = worker.transcribe(jobs, 120.0, predict, None)

    assert files == [] and failed[0]["stem"] == "bass"
    assert list(tmp_path.iterdir()) == []


# -- note events for the tab stage ------------------------------------------

def _writes_notes(request):
    """Answer like the worker: a `.mid` per MIDI job, a notes file per ask."""
    for job in request["jobs"]:
        if job.get("notes"):
            Path(job["notes"]).write_text(json.dumps({"events": []}))
    return {"basic_pitch": "0.4.0", "error": None, "failed": [],
            "files": [{"stem": job["stem"], "filename": Path(job["output"]).name,
                       "note_count": 7}
                      for job in request["jobs"] if job.get("output")]}


def test_note_events_become_plain_json_values():
    class Float(float):
        """Stands in for numpy's float32, which json cannot write."""

    events = worker.note_events([
        (Float(0.50001), Float(1.25), Float(40), Float(0.61239), [0, Float(1)]),
        (1.5, 2.0, 43, 0.4, None)])
    assert events == [[0.5, 1.25, 40, 0.6124, [0, 1]], [1.5, 2.0, 43, 0.4, None]]
    assert json.loads(json.dumps(events)) == events
    assert all(type(value) in (float, int, list, type(None))
               for event in events for value in event)


def test_worker_writes_note_events_beside_the_midi(tmp_path):
    def predict(audio, model, **kwargs):
        return None, _Midi(), [(0.0, 0.5, 40, 0.5, [0, 1, 2])]

    notes = tmp_path / "scratch" / "bass.notes.json"
    notes.parent.mkdir()
    jobs = [{"stem": "bass", "audio": "bass.flac", "params": {},
             "output": str(tmp_path / "bass.mid"), "notes": str(notes)}]
    files, failed = worker.transcribe(jobs, 120.0, predict, None, bend_steps=3)

    assert [f["stem"] for f in files] == ["bass"] and failed == []
    assert json.loads(notes.read_text()) == {
        "stem": "bass", "bend_steps_per_semitone": 3,
        "events": [[0.0, 0.5, 40, 0.5, [0, 1, 2]]]}
    assert list(notes.parent.iterdir()) == [notes]


def test_a_notes_only_job_writes_no_midi(tmp_path):
    def predict(audio, model, **kwargs):
        return None, _Midi(), [(0.0, 0.5, 40, 0.5, None)]

    notes = tmp_path / "guitar.notes.json"
    jobs = [{"stem": "guitar", "audio": "guitar.flac", "params": {},
             "output": None, "notes": str(notes)}]
    files, failed = worker.transcribe(jobs, 120.0, predict, None)

    assert files == [] and failed == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["guitar.notes.json"]


def test_losing_the_note_events_does_not_undo_the_midi(tmp_path):
    def predict(audio, model, **kwargs):
        return None, _Midi(), []

    nowhere = str(tmp_path / "missing" / "notes.json")
    jobs = [{"stem": "bass", "audio": "bass.flac", "params": {},
             "output": str(tmp_path / "bass.mid"), "notes": nowhere},
            {"stem": "guitar", "audio": "guitar.flac", "params": {},
             "output": None, "notes": nowhere}]
    files, failed = worker.transcribe(jobs, 120.0, predict, None)

    assert [f["stem"] for f in files] == ["bass"]
    # A job that was only ever for its notes has nothing else to show
    assert [f["stem"] for f in failed] == ["guitar"]


def test_one_run_serves_the_midi_and_the_tab(tmp_path):
    seen = {}
    stems = _stems(tmp_path, "bass.flac", "guitar.flac", "vocals.flac")
    notes = {"bass": tmp_path / "bass.notes.json",
             "guitar": tmp_path / "guitar.notes.json"}
    problems = {}
    block = midi.transcribe_stems(
        stems, {"midi": {"stems": ["bass", "vocals"]}}, 120.0, "/venv/python",
        run=_fake_worker(_writes_notes, seen=seen), notes=notes,
        problems=problems)

    asked = {job["stem"]: job for job in seen["request"]["jobs"]}
    assert list(asked) == ["bass", "vocals", "guitar"]
    assert asked["bass"]["notes"] == str(notes["bass"])
    assert asked["bass"]["output"].endswith("bass.mid")
    assert "notes" not in asked["vocals"]
    # Guitar is not in midi.stems: it is run for its notes and nothing else
    assert asked["guitar"]["output"] is None
    assert asked["guitar"]["params"] == midi.params_for("guitar")
    assert [f["stem"] for f in block["files"]] == ["bass", "vocals"]
    assert block["failed"] == [] and problems == {}


def test_notes_are_collected_even_when_midi_is_off(tmp_path):
    seen = {}
    stems = _stems(tmp_path, "bass.flac")
    problems = {}
    block = midi.transcribe_stems(
        stems, {"midi": {"enabled": False}}, 120.0, "/venv/python",
        run=_fake_worker(_writes_notes, seen=seen),
        notes={"bass": tmp_path / "bass.notes.json"}, problems=problems)

    assert block["enabled"] is False and block["files"] == []
    assert [(job["stem"], job["output"]) for job in seen["request"]["jobs"]] == [
        ("bass", None)]
    assert not (tmp_path / "bass.mid").exists()
    assert problems == {}


def test_a_stem_without_notes_says_why(tmp_path):
    stems = _stems(tmp_path, "bass.flac", "guitar.flac")
    notes = {name: tmp_path / f"{name}.notes.json" for name in stems}

    def payload(request):
        return {"basic_pitch": "0.4.0", "error": None, "files": [],
                "failed": [{"stem": "bass", "error": "bad audio"}]}

    problems = {}
    midi.transcribe_stems(stems, {}, 120.0, "/venv/python",
                          run=_fake_worker(payload), notes=notes,
                          problems=problems)
    assert problems == {"bass": "bad audio", "guitar": "worker gave no result"}

    problems = {}
    midi.transcribe_stems(stems, {}, 120.0, None, run=None, notes=notes,
                          problems=problems)
    assert problems == {"bass": midi.NOT_INSTALLED,
                        "guitar": midi.NOT_INSTALLED}


def test_collecting_notes_alone_touches_no_midi(tmp_path):
    seen = {}
    stems = _stems(tmp_path, "bass.flac", "guitar.flac", "drums.flac")
    (tmp_path / "bass.mid").write_bytes(b"mine")
    notes = {name: tmp_path / f"{name}.notes.json" for name in stems}
    problems = midi.collect_notes(
        stems, {}, "/venv/python", notes,
        run=_fake_worker(_writes_notes, seen=seen))

    assert problems == {}
    assert [(job["stem"], job["output"]) for job in seen["request"]["jobs"]] == [
        ("bass", None), ("guitar", None)]
    assert (tmp_path / "bass.mid").read_bytes() == b"mine"
    assert notes["bass"].exists() and not notes["drums"].exists()


def test_collecting_notes_reports_what_it_could_not_get(tmp_path):
    stems = _stems(tmp_path, "bass.flac")
    notes = {"bass": tmp_path / "bass.notes.json"}
    logged = []
    assert midi.collect_notes(stems, {}, None, notes) == {
        "bass": midi.NOT_INSTALLED}
    problems = midi.collect_notes(
        stems, {}, "/venv/python", notes, log=logged.append,
        run=_fake_worker(None, returncode=1, stderr="boom"))
    assert problems == {"bass": "worker exited 1: boom"}
    assert logged == ["no note events for bass: worker exited 1: boom"]
    assert midi.collect_notes(stems, {}, "/venv/python", {}) == {}
