"""Which audio-separator checkpoints the Ultra preset uses, and how to read
what audio-separator wrote.

Kept apart from the host so the choices and the filename matching can be
tested without spawning a model.
"""

import re
from pathlib import Path

# Vocal checkpoints for Ultra's first stage, best first. A checkpoint that
# will not download or load costs one failed attempt, then the next is
# tried; only when all of them fail does the job fall back to plain Demucs.
#
# Both are weights that audio-separator fetches itself:
#   - Kim's MelBand RoFormer vocals (Kimberley Jensen, 2024):
#     huggingface.co/KimberleyJSN/melbandroformer, MIT licence.
#   - Viperx 1297 BS-RoFormer (2024), what Ultra shipped with: the UVR model
#     repository, github.com/TRvlvr/model_repo. No licence is declared for
#     the weights.
#
# Why this order, and why the other checkpoints that were tried are not
# here, is measured in specs/roformer-weights-upgrade/plan.md.
VOCAL_MODELS = (
    {"name": "vocals_mel_band_roformer.ckpt", "kind": "mel-band-roformer"},
    {"name": "model_bs_roformer_ep_317_sdr_12.9755.ckpt", "kind": "bs-roformer"},
)

# One checkpoint that splits the mix six ways in a single pass, behind the
# "6 Stems" genre mode. BS-RoFormer SW, as packaged for audio-separator by
# jarredou. No licence is declared for the weights.
SIX_STEM_MODEL = {"name": "BS-Roformer-SW.ckpt", "kind": "bs-roformer"}
SIX_STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")

# Overlapping prediction windows per checkpoint run. audio-separator 0.49
# started honouring each model's own `num_overlap`; the Viperx config asks
# for 4, which more than triples the stage against what Ultra used to cost,
# and Kim's asks for 1, which leaves the seams between windows unblended.
VOCAL_OVERLAP = 2

# audio-separator names its outputs `<input>_(<Stem>)_<model>.<ext>`.
_LABEL = re.compile(r"(?<=_)\(([^()]+)\)(?=_)")


def labelled_outputs(paths):
    """Map each output's stem label, lowercased, to its path."""
    found = {}
    for path in paths:
        labels = _LABEL.findall(Path(path).name)
        if labels:
            found[labels[-1].lower()] = path
    return found


def vocal_split(paths):
    """(vocals, instrumental) from a two-stem run, or None if either is missing.

    Checkpoints disagree on what to call everything that is not the vocal:
    the Viperx weights say Instrumental, most others say Other.
    """
    found = labelled_outputs(paths)
    vocals = found.get("vocals")
    rest = found.get("instrumental") or found.get("other")
    if vocals and rest:
        return vocals, rest
    return None


def six_stem_split(paths):
    """{stem: path} from a six-stem run, or None unless all six are there."""
    found = labelled_outputs(paths)
    if all(name in found for name in SIX_STEMS):
        return {name: found[name] for name in SIX_STEMS}
    return None


def first_working(models, attempt):
    """Try each model in turn; return (model, result) for the first success.

    `attempt(model)` returns None on failure. (None, None) when all fail.
    """
    for model in models:
        result = attempt(model)
        if result is not None:
            return model, result
    return None, None
