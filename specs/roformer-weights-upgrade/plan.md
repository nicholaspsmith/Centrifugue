# Newer RoFormer Weights: Plan and Measurements

**Goal:** Ultra's vocal stage runs the best checkpoint `audio-separator`
can load on its own, with the old one as a fallback; Ultra works again
under FFmpeg 9; a 6-stem mode exists behind its own option.

**Tech stack after this change:** Python 3.10+ (3.13 here), demucs 4.1.0,
audio-separator 0.49.1, torch 2.13.0 (MPS), torchvision 0.28, ffmpeg CLI.
No torchaudio, no torchcodec.

## Design

- `native-host/centrifugue_separator.py` (new) owns the checkpoint lists
  and reads `audio-separator`'s output filenames. Nothing in it spawns a
  process, so the order, the fallback and the filename matching are unit
  tested.
- `centrifugue_host.py` keeps the subprocess plumbing.
  `run_separator_model` runs one checkpoint; `run_roformer_stage` and
  `run_six_stem_stage` interpret its outputs. The Ultra block walks
  `VOCAL_MODELS` with `first_working`, giving each attempt its own output
  folder so a half-finished run cannot be mistaken for the next one's.
- 6 Stems is a genre mode with `engine: six_stem`. It is tried before the
  quality preset's own pipeline and falls through to it on failure.
- `install.sh` reads the first candidate's name from the host module, so
  the pre-downloaded checkpoint cannot drift from the one Ultra asks for.

## Dependency findings

| Finding | Consequence |
|---------|-------------|
| Demucs 4.0.1 saves FLAC via torchaudio, which needs torchcodec, which loads only FFmpeg 4-8 shared libraries. Homebrew has shipped FFmpeg 9.1 since 2026-12-10. | Ultra's stage 2 wrote nothing and every Ultra job fell back to Detailed MP3 (beads `cf-r3w`). |
| Demucs 4.1.0 encodes FLAC by piping to the `ffmpeg` command and imports neither torchaudio nor torchcodec. It needs Python 3.10+. | `demucs>=4.1.0`; torchaudio, torchcodec and openunmix are uninstalled. Python floor moves from 3.9 to 3.10. |
| audio-separator 0.49.1 needs torch 2.13 on Apple Silicon and imports `audioread` without declaring it. | `audio-separator[cpu]>=0.49.1`, `audioread`, `torch==2.13.0`, `torchvision==0.28.*`. |
| torch 2.13.0 has macOS wheels for CPython 3.10-3.14 only; `python3` here is 3.15. | A venv created fresh by `install.sh` on this machine would fail. Not fixed here (beads `cf-svx`); the existing venv is 3.13. |
| audio-separator 0.49 honours each model's `num_overlap`; 0.44 ran one pass per window. | Viperx (config: 4) took 208 s for a 60 s clip against 82 s under 0.44. Every checkpoint is now run with `--mdxc_overlap 2`. |

The upgrade was replayed on a copy of the live venv (audio-separator
0.44.2, demucs 4.0.1, torch 2.9.1): it ends at the versions above with
`pip check` clean, and both a FLAC Demucs run and a RoFormer run pass.

## Checkpoint benchmark

Method: three 60-second excerpts (0:50 to 1:50), each candidate run
through the `audio-separator` 0.49.1 CLI with `--mdxc_overlap 2` on an
M5 Pro (MPS). Two numbers per run, both in dB relative to the mix and
both lower-is-better:

- **Residue**: how much `htdemucs_ft` still hears as vocals in the
  candidate's instrumental. Vocal left behind ends up in the drums, bass
  and other stems.
- **Bleed**: how much `htdemucs` hears as drums, bass or other in the
  candidate's vocal stem.

These are proxies judged by another model, not a listening test. Below
about -50 dB they all mean "nothing found".

| Checkpoint | Track | Stage time | Residue | Bleed |
|-----------|-------|-----------:|--------:|------:|
| Viperx 1297 (old) | One Mic Queen | 112 s | -23.1 | -44.3 |
| | Raggaboom | 99 s | -27.8 | -50.2 |
| | Duality (Slipknot) | 99 s | -56.6 | -53.8 |
| **Kim MelBand** | One Mic Queen | 46 s | -57.0 | -45.5 |
| | Raggaboom | 42 s | -54.3 | -49.3 |
| | Duality | 43 s | -56.7 | -54.0 |
| Big Beta 6X | One Mic Queen | 111 s | -70.6 | -35.6 |
| | Raggaboom | 165 s | -53.5 | -48.3 |
| | Duality | 103 s | -56.4 | -54.0 |
| Resurrection, as shipped | One Mic Queen | 62 s | -71.1 | -10.0 |
| | Raggaboom | 63 s | -71.4 | -8.9 |
| | Duality | 64 s | -20.3 | -9.2 |
| SW (6 stems; vocal stem only) | One Mic Queen | 55 s | -72.2 | -25.7 |
| | Raggaboom | 55 s | -58.5 | -46.5 |
| | Duality | 55 s | -51.4 | -46.6 |

Big Beta's times overlap other GPU work on this machine and are upper
bounds; its Raggaboom row most of all.

Reading it:

- **Viperx** leaves audible vocal in the instrumental on One Mic Queen
  and Raggaboom (-23 and -28 dB). On Duality it is clean.
- **Kim** is clean on all three, its vocal stem is as free of instruments
  as Viperx's, and it runs in under half the time.
- **Big Beta 6X** matches Kim on residue but puts about 10 dB more of the
  beat into the vocal stem on One Mic Queen, for 2.4 times Kim's run time.
- **Resurrection** fails: a vocal stem with the drums 5 dB under the
  vocal. In passages where Viperx's vocal stem is silent, Resurrection's
  sits at -23 dBFS under a -13 dBFS mix.

### Why Resurrection fails

`audio-separator` 0.49.1 ships
`config_bs_roformer_vocals_resurrection_unwa.yaml` with
`stft_hop_length: 441`. The author's own config
(`BS-Roformer-Resurrection-Config.yaml` in
huggingface.co/pcunwa/BS-Roformer-Resurrection) says 512, and its
`chunk_size` of 785920 is 512 x 1535. The shipped file appears to be the
instrumental model's config (which really is 441) with the chunk size
changed. The checkpoint itself is byte-identical to the author's.

Forcing 512 through the Python API moves the vocal stem's correlation
with Viperx's from 0.82 to 0.96. It cannot be forced through the CLI:
the config is re-downloaded whenever the local file fails its published
checksum. So Resurrection is left out, and beads `cf-8mh` tracks trying it
again once a release ships the right hop.

### 6 Stems

SW's six outputs on the same excerpts, level relative to the mix (dB):

| Track | vocals | drums | bass | guitar | piano | other |
|-------|-------:|------:|-----:|-------:|------:|------:|
| One Mic Queen | -6.3 | -4.4 | -4.4 | -39.9 | -112.0 | -24.8 |
| Raggaboom | -5.0 | -4.2 | -7.1 | -61.1 | -120.5 | -15.8 |
| Duality | -7.9 | -7.5 | -6.8 | -5.7 | -31.9 | -95.7 |

Stems the song does not use come out near-silent rather than missing, and
on a guitar-driven track `other` is the one that empties. The six stems
do not sum exactly back to the mix (about -32 dB of difference).

## End-to-end runs

All through `run_worker_mode` with an isolated `HOME`, so the real
progress files, queue and Downloads folder were never touched.

Whole jobs, download to published folder, M5 Pro. "Old" is the same code
with only the Viperx checkpoint offered.

| Job | Song | Job took | × song | Vocal stage recorded in `info.json` |
|-----|------|----------|--------|-------------------------------------|
| Duality, Ultra, new | 215 s | 317 s | 1.48 | `mel-band-roformer` `vocals_mel_band_roformer.ckpt` |
| Duality, Ultra, old | 215 s | 511 s | 2.38 | `bs-roformer` `model_bs_roformer_ep_317_sdr_12.9755.ckpt` |
| Raggaboom, Ultra, new | 207 s | 286 s | 1.38 | Kim |
| Raggaboom, Ultra, old | 207 s | 483 s | 2.33 | Viperx |
| One mic queen, Ultra, new | 155 s | 220 s | 1.42 | Kim |
| One mic queen, Ultra, old | 155 s | 365 s | 2.36 | Viperx |
| Raggaboom, Ultra, Hip Hop | 207 s | 171 s | 0.82 | Kim; stems `vocals`, `beat` |
| Duality, 6 Stems | 215 s | 222 s | 1.03 | stage `all`, `bs-roformer` `BS-Roformer-SW.ckpt`; six FLAC stems, six `.alc`, one `.als` |

Every job ended `complete` with FLAC stems, `.alc` clips, an `.als` and
key/BPM. Ultra now takes about one and a half times the song's length
where it took about 2.4 times, so the preset's estimate moved from 2.5×
to 1.5× and its label from "~10 min" to "~6 min".

Fallbacks, forced by offering a checkpoint name that does not exist:

- **Ultra, first candidate fails**: the debug log has `vocal checkpoint
  failed: no_such_checkpoint.ckpt`, the job carried on with Kim's and
  recorded it. 232 s for the 155 s song.
- **6 Stems fails** (Fast preset): the log has `six-stem checkpoint
  failed`, the progress line read "6 Stems unavailable, separating 4
  stems...", and the job delivered four MP3 stems from `htdemucs`. 89 s.

### New against old, whole tracks

Same job either way, so only the vocal checkpoint differs. Level of each
stem and how alike the two versions are (correlation; 1.0 is identical).

| Track | Stem | New | Old | Correlation |
|-------|------|-----|-----|-------------|
| Duality | vocals | −22.2 dBFS | −22.0 | 0.988 |
| | other | −22.1 | −22.2 | 0.991 |
| Raggaboom | vocals | −24.0 | −24.5 | 0.955 |
| | other | −30.6 | −29.1 | 0.858 |
| One mic queen | vocals | −23.4 | −23.8 | 0.947 |
| | other | −30.3 | −28.3 | 0.796 |

Drums and bass match to within 0.2 dB and 0.99 on all three. On Duality
the two checkpoints give nearly the same result. On the other two the
new vocal is about half a decibel fuller and `other` is 1.5 to 2 dB
quieter, which fits the excerpt benchmark: the old checkpoint left vocal
in the instrumental there, and the second stage files it under `other`.
Whether that reads as cleaner is for the listening pass; the renders are
in `ab-renders/` in this worktree (not tracked).

## Not done

- Listening. The A/B renders are on disk for that; the numbers above are
  a model's opinion.
- Choosing a Python 3.10-3.14 interpreter in `install.sh` when `python3`
  is newer (beads `cf-svx`).
