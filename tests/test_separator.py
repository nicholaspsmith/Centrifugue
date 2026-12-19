from pathlib import Path

import centrifugue_separator as sep


def test_candidates_put_the_new_checkpoint_first_and_keep_the_old_one():
    names = [m["name"] for m in sep.VOCAL_MODELS]
    assert names[0] == "vocals_mel_band_roformer.ckpt"
    assert "model_bs_roformer_ep_317_sdr_12.9755.ckpt" in names[1:]
    assert all(m["kind"] for m in sep.VOCAL_MODELS)


def test_labels_are_read_from_audio_separator_filenames():
    found = sep.labelled_outputs([
        Path("/t/audio_(Vocals)_model_bs_roformer_ep_317_sdr_12.flac"),
        Path("/t/audio_(Instrumental)_model_bs_roformer_ep_317_sdr_12.flac"),
    ])
    assert set(found) == {"vocals", "instrumental"}
    assert found["vocals"].name.startswith("audio_(Vocals)")


def test_label_matching_ignores_case():
    found = sep.labelled_outputs([Path("audio_(vocals)_m.flac"),
                                  Path("audio_(OTHER)_m.flac")])
    assert set(found) == {"vocals", "other"}


def test_the_last_parenthesised_part_is_the_label():
    # A title in parentheses must not be mistaken for the stem label.
    found = sep.labelled_outputs([Path("song_(Live)_(Vocals)_model.flac")])
    assert list(found) == ["vocals"]


def test_files_without_a_label_are_ignored():
    assert sep.labelled_outputs([Path("audio.wav"), Path("notes.txt")]) == {}


def test_vocal_split_with_the_old_checkpoint_naming():
    vocals = Path("audio_(Vocals)_model_bs_roformer_ep_317_sdr_12.flac")
    rest = Path("audio_(Instrumental)_model_bs_roformer_ep_317_sdr_12.flac")
    assert sep.vocal_split([rest, vocals]) == (vocals, rest)


def test_vocal_split_accepts_other_as_the_instrumental():
    # Most vocal checkpoints name everything that is not the vocal "other".
    vocals = Path("audio_(vocals)_vocals_mel_band_roformer.flac")
    rest = Path("audio_(other)_vocals_mel_band_roformer.flac")
    assert sep.vocal_split([vocals, rest]) == (vocals, rest)


def test_vocal_split_prefers_instrumental_over_other():
    vocals = Path("a_(Vocals)_m.flac")
    inst = Path("a_(Instrumental)_m.flac")
    other = Path("a_(Other)_m.flac")
    assert sep.vocal_split([other, vocals, inst]) == (vocals, inst)


def test_vocal_split_needs_both_halves():
    assert sep.vocal_split([Path("a_(Vocals)_m.flac")]) is None
    assert sep.vocal_split([Path("a_(Other)_m.flac")]) is None
    assert sep.vocal_split([]) is None


def test_first_working_runs_candidates_in_order_until_one_succeeds():
    tried = []

    def attempt(model):
        tried.append(model["name"])
        return "result" if model["name"] == "b" else None

    models = [{"name": "a"}, {"name": "b"}, {"name": "c"}]
    assert sep.first_working(models, attempt) == (models[1], "result")
    assert tried == ["a", "b"]


def test_first_working_returns_none_when_every_candidate_fails():
    models = [{"name": "a"}, {"name": "b"}]
    assert sep.first_working(models, lambda model: None) == (None, None)


def _six(*labels):
    return [Path(f"audio_({label})_BS-Roformer-SW.flac") for label in labels]


def test_six_stem_split_maps_every_stem():
    paths = _six("bass", "drums", "other", "vocals", "guitar", "piano")
    found = sep.six_stem_split(paths)
    assert set(found) == set(sep.SIX_STEMS)
    assert found["guitar"].name == "audio_(guitar)_BS-Roformer-SW.flac"


def test_six_stem_split_needs_all_six():
    # A partial result is a failed run: better four honest stems from the
    # fallback than six with a hole in them.
    assert sep.six_stem_split(_six("bass", "drums", "other", "vocals", "guitar")) is None
    assert sep.six_stem_split([]) is None
