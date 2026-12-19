# Newer RoFormer Weights and a 6-Stem Mode

**Date:** 2026-12-19
**Status:** Implemented
**Hardware context:** Apple M5 Pro, macOS 27.2, Homebrew FFmpeg 9.1

## Problem

Ultra's vocal stage runs a 2024 BS-RoFormer checkpoint
(`model_bs_roformer_ep_317_sdr_12.9755.ckpt`, "Viperx 1297"). The
architecture has not changed since, but better-trained weights have been
published, and one of them splits a mix six ways (adding guitar and piano)
in a single pass.

Looking into it turned up a second problem: Ultra had stopped working on
this machine. Homebrew moved FFmpeg to 9.1 on 2026-12-10; Demucs 4.0 writes
FLAC through torchaudio and torchcodec, which only load FFmpeg 4-8, so
Ultra's second stage wrote nothing and every Ultra job fell back to Detailed
MP3 without saying so (beads `cf-r3w`).

## Goals

- Ultra uses the best vocal checkpoint that `audio-separator` can download
  and load by itself, with the old checkpoint kept as a fallback.
- Ultra runs end-to-end again, and keeps running across FFmpeg upgrades.
- An optional 6-stem mode behind its own option. Existing presets and
  genre modes produce the same set of files as before.

## Non-Goals

- Weights hosted only on MVSEP (see "What was not available").
- Ensembles of several vocal checkpoints. They multiply runtime for a gain
  that is small next to the checkpoint swap itself.
- Replacing Demucs for the drums/bass/other split in the 4-stem modes.
- Hiding or disabling the Quality control when 6 Stems is selected.

## Checkpoint survey

`audio-separator` 0.44.2 (installed) lists 18 RoFormer vocal checkpoints;
0.49.1 lists 92 RoFormer checkpoints in all, including every candidate
below. 0.49.1 needs torch >= 2.13 on Apple Silicon.

| Checkpoint | Type | Size | Source | Licence |
|-----------|------|------|--------|---------|
| `model_bs_roformer_ep_317_sdr_12.9755.ckpt` (Viperx 1297, current) | BS-RoFormer, vocals | 610 MB | UVR model repo, github.com/TRvlvr/model_repo | none declared |
| `bs_roformer_vocals_resurrection_unwa.ckpt` (Resurrection) | BS-RoFormer, vocals | 195 MB | huggingface.co/pcunwa/BS-Roformer-Resurrection | none declared |
| `melband_roformer_big_beta6x.ckpt` (Big Beta 6X) | MelBand RoFormer, vocals | 1.6 GB | huggingface.co/pcunwa/Mel-Band-Roformer-big | none declared |
| `vocals_mel_band_roformer.ckpt` (Kim) | MelBand RoFormer, vocals | 913 MB | huggingface.co/KimberleyJSN/melbandroformer | MIT |
| `BS-Roformer-SW.ckpt` (SW) | BS-RoFormer, 6 stems | 667 MB | audio-separator's mirror; credited there to jarredou | unknown |

All five are fetched by `audio-separator` at run time from its own mirror
(`github.com/nomadkaraoke/python-audio-separator`, release `model-configs`)
or the UVR repository. Centrifugue redistributes none of them. Licences
are as shown on each Hugging Face model card on 2026-12-19; "none declared"
is also the position of the checkpoint Ultra has shipped with since July.
SW's upstream repository was not publicly reachable, so its terms could not
be read at all.

`audio-separator` ships a set of recommended ensembles taken from the
community model guide. Its "best overall vocal quality" preset is
Resurrection plus Big Beta 6X, quoting vocal SDR 11.34 and 11.12 for them
on the MVSEP multisong benchmark. Those figures did not survive contact
with this machine; see "Choice".

### What was not available

MVSEP's leaderboard lists newer BS-RoFormer vocal weights, including the
"124 bands" model. `audio-separator` 0.49.1 has no entry for them, and its
model list is the only source this change draws on, so they are out of
reach here. Big Beta 7 exists in unwa's repository but is likewise not in
the 0.49.1 list.

## Choice

See `plan.md` for the measurements. In short: **Kim's MelBand RoFormer**
goes first and the old Viperx checkpoint stays as the second candidate.

- **Kim** left far less vocal in the instrumental than Viperx on two of
  the three test tracks, matched it on the third (Slipknot's Duality),
  kept the vocal stem as free of instruments as Viperx does, and ran the
  stage in under half the time. It
  is also the only candidate with a declared licence (MIT), and its file is
  byte-identical to the author's own upload.
- **Resurrection** is unusable through `audio-separator` 0.49.1: the
  config that release ships gives it the wrong STFT hop (441; the author's
  config says 512), and the vocal stem comes out carrying the drums. The
  tool re-downloads the config whenever the local copy fails its checksum,
  so it cannot be corrected locally. Tracked as beads `cf-8mh`.
- **Big Beta 6X** cleared the instrumental as well as Kim but let more of
  the beat into the vocal stem on one track, took about as long as Viperx,
  and is a 1.6 GB download with no declared licence.

## Behaviour

### Vocal stage

- Candidates are tried in order (`centrifugue_separator.VOCAL_MODELS`).
  A checkpoint that will not download, load or produce both outputs counts
  as failed and the next is tried. Only when every candidate fails does the
  job fall back to a plain `htdemucs_ft` run, as before.
- `info.json` records the checkpoint that actually produced the vocals in
  `separation.models[].name`.
- Output files are matched by the stem label `audio-separator` puts in the
  filename, case-insensitively. Viperx names the non-vocal output
  `(Instrumental)`; Kim's checkpoint names it `(other)`.
- Every checkpoint runs with 2 overlapping windows. `audio-separator` 0.49
  began honouring each model's own `num_overlap`; the Viperx config asks
  for 4, which would more than triple the stage against what it cost under
  0.44, and Kim's asks for 1, which leaves window seams unblended.

### 6 Stems

- A fourth genre mode, `sixstem`, shown as **6 Stems** in both extensions:
  vocals, drums, bass, guitar, piano, other.
- It runs BS-RoFormer SW in one pass and writes FLAC, whatever the Quality
  setting. The Quality setting only decides what happens when SW is
  unavailable: the job then runs that preset's normal pipeline and delivers
  the four standard stems rather than failing.
- `info.json`: `separation.genre_mode` is `sixstem`; the model entry has
  `stage: "all"`.
- Key detection adds the guitar and piano stems to its usual bass + other
  input, so it hears the same harmony a 4-stem split would give it.
- The Live Set orders tracks drums, bass, guitar, piano, other, vocals.

### Dependencies

- `demucs >= 4.1.0`: FLAC is written with the `ffmpeg` command, so no
  FFmpeg shared-library version can break it. torchaudio and torchcodec are
  no longer installed, and are removed from an existing venv.
- `audio-separator[cpu] >= 0.49.1`, plus `audioread`, which 0.49.1 imports
  without declaring.
- `torch == 2.13.0`, `torchvision == 0.28.*` (unchanged pins).
- `install.sh` pre-downloads the first vocal candidate. Other checkpoints
  download on first use.

## Error handling

| Failure | Result |
|---------|--------|
| First vocal checkpoint fails | Next candidate runs; `info.json` names it |
| All vocal checkpoints fail | `htdemucs_ft` MP3, "Ultra unavailable" message (unchanged) |
| SW fails in 6 Stems | 4 stems from the selected Quality preset, "6 Stems unavailable" message |
| Venv not yet upgraded after pulling this change | Ultra still falls back to Detailed MP3 (the FFmpeg 9 problem); re-run `./install.sh` |

## Acceptance

- Ultra full-mode job end-to-end on Apple Silicon: FLAC stems, and
  `info.json` names the new checkpoint.
- A/B renders of three dense tracks, old checkpoint against new, with
  objective measurements in the PR. Listening is left to Nick.
- Tests for filename matching, candidate order and fallback, and the
  6-stem stem list.
