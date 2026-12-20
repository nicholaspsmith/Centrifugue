import json
import pytest
import centrifugue_config as cc
import centrifugue_midi
import centrifugue_tab


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setattr(cc, "get_config_path", lambda: tmp_path / "config.json")
    return tmp_path


def test_missing_config_returns_defaults():
    assert cc.load_config() == cc.DEFAULT_CONFIG


def test_malformed_config_falls_back_to_defaults(isolated_home):
    (isolated_home / "config.json").write_text("{not json")
    assert cc.load_config() == cc.DEFAULT_CONFIG


def test_partial_config_merges_over_defaults(isolated_home):
    (isolated_home / "config.json").write_text(json.dumps({"output_dir": "/tmp/x"}))
    cfg = cc.load_config()
    assert cfg["output_dir"] == "/tmp/x"
    assert cfg["naming"]["max_length"] == 80
    assert cfg["write_info_json"] is True


def test_output_dir_expands_tilde():
    out = cc.get_output_dir({"output_dir": "~/Music/Centrifugue"})
    assert str(out).startswith("/")
    assert "~" not in str(out)


def test_save_config_writes_and_returns_merged(isolated_home):
    result = cc.save_config({"output_dir": str(isolated_home)})
    assert result["output_dir"] == str(isolated_home)
    on_disk = json.loads((isolated_home / "config.json").read_text())
    assert on_disk["output_dir"] == str(isolated_home)


def test_save_config_rejects_non_writable_dir():
    with pytest.raises(ValueError, match="not writable|cannot"):
        cc.save_config({"output_dir": "/proc/nonexistent/nope"})


def test_save_config_rejects_non_string_output_dir():
    with pytest.raises(ValueError):
        cc.save_config({"output_dir": 42})


def test_midi_defaults_are_on_for_the_pitched_stems():
    midi = cc.load_config()["midi"]
    assert midi["enabled"] is True
    assert midi["stems"] == ["bass", "vocals", "other", "guitar", "piano"]
    assert midi["params"]["bass"]["maximum_frequency"] == 400.0
    assert midi["params"]["vocals"] == {"multiple_pitch_bends": True}


def test_a_partial_midi_block_keeps_the_other_defaults(isolated_home):
    (isolated_home / "config.json").write_text(json.dumps(
        {"midi": {"params": {"bass": {"maximum_frequency": 300}}}}))
    midi = cc.load_config()["midi"]
    assert midi["enabled"] is True
    assert midi["params"]["bass"] == {"maximum_frequency": 300,
                                      "minimum_note_length": 180.0,
                                      "melodia_trick": True}


def test_loading_config_never_shares_the_midi_defaults():
    cc.load_config()["midi"]["stems"].append("drums")
    assert "drums" not in cc.load_config()["midi"]["stems"]


# What the popup's Vocal MIDI setting sends through `set_config`
VOCAL_SINGLE_TRACK = {"midi": {"params": {"vocals": {"multiple_pitch_bends": False}}}}


def test_saving_the_vocal_midi_choice_keeps_the_rest_of_the_block():
    saved = cc.save_config(VOCAL_SINGLE_TRACK)
    midi = cc.load_config()["midi"]
    assert saved["midi"] == midi
    assert midi["params"]["vocals"] == {"multiple_pitch_bends": False}
    assert midi["enabled"] is True
    assert midi["stems"] == ["bass", "vocals", "other", "guitar", "piano"]
    assert midi["params"]["bass"]["maximum_frequency"] == 400.0


def test_saving_the_vocal_midi_choice_keeps_other_vocal_settings(isolated_home):
    (isolated_home / "config.json").write_text(json.dumps(
        {"midi": {"enabled": False,
                  "params": {"vocals": {"onset_threshold": 0.6}}}}))
    cc.save_config(VOCAL_SINGLE_TRACK)
    midi = cc.load_config()["midi"]
    assert midi["enabled"] is False
    assert midi["params"]["vocals"] == {"onset_threshold": 0.6,
                                        "multiple_pitch_bends": False}


def test_saving_the_vocal_midi_choice_replaces_a_broken_block(isolated_home):
    (isolated_home / "config.json").write_text(json.dumps({"midi": "nope"}))
    cc.save_config(VOCAL_SINGLE_TRACK)
    settings = centrifugue_midi.midi_settings(cc.load_config())
    assert settings["enabled"] is True
    assert settings["params"]["vocals"]["multiple_pitch_bends"] is False
    assert settings["params"]["bass"]["maximum_frequency"] == 400.0


# What the popup's tab tuning setting sends through `set_config`
def test_saving_a_tab_tuning_keeps_the_rest_of_the_block():
    cc.save_config({"tab": {"guitar_tuning": "drop_b"}})
    saved = cc.save_config({"tab": {"bass_tuning": "bass_5_string"}})
    tab = cc.load_config()["tab"]
    assert saved["tab"] == tab
    assert (tab["guitar_tuning"], tab["bass_tuning"]) == (
        "drop_b", "bass_5_string")
    assert tab["enabled"] is True and tab["grid"] == 16
    assert tab["weights"] == centrifugue_tab.DEFAULT_WEIGHTS


def test_saving_a_tab_tuning_replaces_a_broken_block(isolated_home):
    (isolated_home / "config.json").write_text(json.dumps({"tab": "nope"}))
    cc.save_config({"tab": {"guitar_tuning": "drop_d"}})
    settings = centrifugue_tab.tab_settings(cc.load_config())
    assert settings["guitar_tuning"] == "drop_d"
    assert settings["enabled"] is True and settings["grid"] == 16


def test_loading_config_never_shares_the_tab_defaults():
    cc.load_config()["tab"]["weights"]["shift"] = 9
    assert cc.load_config()["tab"]["weights"]["shift"] == 1.0
