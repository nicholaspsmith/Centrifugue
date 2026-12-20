#!/bin/bash
# Centrifugue Installation Script
# Sets up the browser extension and native messaging host for stem separation

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
NATIVE_HOST_DIR="$SCRIPT_DIR/native-host"
HOST_SCRIPT="$NATIVE_HOST_DIR/centrifugue_host.py"
MANIFEST_FILE="$NATIVE_HOST_DIR/com.centrifugue.stemextractor.json"
VENV_DIR="$SCRIPT_DIR/venv-demucs"
MIDI_VENV_DIR="$SCRIPT_DIR/venv-basicpitch"

# Native messaging hosts directories
FIREFOX_NATIVE_DIR="$HOME/Library/Application Support/Mozilla/NativeMessagingHosts"
ZEN_NATIVE_DIR="$HOME/Library/Application Support/zen/NativeMessagingHosts"
CHROME_NATIVE_DIR="$HOME/Library/Application Support/Google/Chrome/NativeMessagingHosts"
ARC_NATIVE_DIR="$HOME/Library/Application Support/Arc/User Data/NativeMessagingHosts"
BRAVE_NATIVE_DIR="$HOME/Library/Application Support/BraveSoftware/Brave-Browser/NativeMessagingHosts"
CHROME_MANIFEST_FILE="$NATIVE_HOST_DIR/com.centrifugue.stemextractor.chrome.json"

echo "=========================================="
echo "  Centrifugue Installation"
echo "  AI-Powered Audio Stem Separation"
echo "=========================================="
echo

# Check system requirements
echo "Checking system requirements..."
echo

# Check for Python 3
if command -v python3 &> /dev/null; then
    PYTHON_VERSION=$(python3 --version 2>&1)
    echo "  [OK] $PYTHON_VERSION"
else
    echo "  [ERROR] Python 3 not found!"
    echo "  Please install Python 3.9 or later"
    exit 1
fi

# Check for yt-dlp
if command -v yt-dlp &> /dev/null; then
    echo "  [OK] yt-dlp found: $(which yt-dlp)"
else
    echo "  [WARNING] yt-dlp not found!"
    echo "  Installing with Homebrew..."
    if command -v brew &> /dev/null; then
        brew install yt-dlp
    else
        echo "  [ERROR] Homebrew not found. Please install yt-dlp manually:"
        echo "  brew install yt-dlp"
        exit 1
    fi
fi

# Check for ffmpeg
if command -v ffmpeg &> /dev/null; then
    echo "  [OK] ffmpeg found: $(which ffmpeg)"
else
    echo "  [WARNING] ffmpeg not found!"
    echo "  Installing with Homebrew..."
    if command -v brew &> /dev/null; then
        brew install ffmpeg
    else
        echo "  [ERROR] Homebrew not found. Please install ffmpeg manually:"
        echo "  brew install ffmpeg"
        exit 1
    fi
fi

echo

# Set up Python virtual environment with Demucs
echo "Setting up Demucs AI environment..."
if [ -d "$VENV_DIR" ] && [ -f "$VENV_DIR/bin/python" ]; then
    echo "  Virtual environment already exists"
else
    echo "  Creating virtual environment..."
    python3 -m venv "$VENV_DIR"

    echo "  Upgrading pip..."
    "$VENV_DIR/bin/pip" install --upgrade pip
fi

# Demucs 4.1 writes FLAC through the ffmpeg command. Earlier releases went
# through torchaudio and torchcodec, which load FFmpeg's shared libraries
# and only know versions 4-8: once Homebrew moved to FFmpeg 9 the Ultra
# preset's FLAC stage wrote nothing and every job fell back to Detailed.
# Installed unconditionally so an existing venv is brought up to date.
echo "  Installing Demucs (this may take a few minutes the first time)..."
"$VENV_DIR/bin/pip" install --quiet "demucs>=4.1.0"
echo "  [OK] Demucs installed"

# Install audio-separator for the RoFormer models (Ultra, 6 Stems).
# torch and torchvision stay pinned as a matched pair: audio-separator
# resolves torch on its own and can pull a build torchvision doesn't match.
# audioread is imported by audio-separator but missing from its declared
# dependencies since librosa 1.0 stopped pulling it in.
echo "  Installing audio-separator (RoFormer models)..."
# Leftovers from Demucs 4.0 that nothing imports any more. In an older venv
# they stay pinned to the torch they came with and would fight the upgrade.
"$VENV_DIR/bin/pip" uninstall --quiet --yes torchaudio torchcodec openunmix 2>/dev/null || true
"$VENV_DIR/bin/pip" install --quiet "audio-separator[cpu]>=0.49.1" audioread \
    "torch==2.13.0" "torchvision==0.28.*"
echo "  [OK] audio-separator installed"

# librosa powers key/BPM detection. It already arrives as an audio-separator
# dependency, but detection must not silently break if that chain ever
# changes, so declare it directly.
echo "  Installing librosa (key/BPM detection)..."
"$VENV_DIR/bin/pip" install --quiet "librosa>=0.10"
echo "  [OK] librosa installed"

# Pre-download the vocal checkpoint so the first Ultra run doesn't stall.
# The name comes from the host's own list, so the two cannot drift apart.
MODEL_CACHE_DIR="$SCRIPT_DIR/.cache/audio-separator-models"
mkdir -p "$MODEL_CACHE_DIR"
VOCAL_MODEL=$("$VENV_DIR/bin/python" -c "
import sys
sys.path.insert(0, sys.argv[1])
import centrifugue_separator
print(centrifugue_separator.VOCAL_MODELS[0]['name'])" "$NATIVE_HOST_DIR")
if [ -f "$MODEL_CACHE_DIR/$VOCAL_MODEL" ]; then
    echo "  [OK] Ultra vocal model already downloaded"
else
    echo "  Pre-downloading the Ultra vocal model (one-time)..."
    "$VENV_DIR/bin/audio-separator" --download_model_only \
        -m "$VOCAL_MODEL" \
        --model_file_dir "$MODEL_CACHE_DIR" \
        || echo "  [WARN] Model pre-download failed (offline?) - it will download on first Ultra run"
fi

echo

# Basic Pitch turns each pitched stem into MIDI. It gets a venv of its own:
# its pins fight the ones Demucs and audio-separator need. Python 3.11 or
# 3.10 is required -- on those it installs CoreML only, while anything newer
# makes it ask for a TensorFlow build that does not exist for macOS.
# Optional: when this fails, stems are still separated, just without MIDI
# or Guitar Pro tabs.
echo "Setting up Basic Pitch (per-stem MIDI and Guitar Pro tabs)..."
install_basic_pitch() {
    if [ ! -x "$MIDI_VENV_DIR/bin/python" ]; then
        local python=""
        for candidate in python3.11 python3.10; do
            if command -v "$candidate" &> /dev/null; then
                python="$candidate"
                break
            fi
        done
        if [ -n "$python" ]; then
            echo "  Creating virtual environment ($python)..."
            "$python" -m venv "$MIDI_VENV_DIR" || return 1
        elif command -v uv &> /dev/null; then
            echo "  Creating virtual environment (Python 3.11 via uv)..."
            uv venv --quiet --seed --python 3.11 "$MIDI_VENV_DIR" || return 1
        else
            echo "  [WARN] Python 3.11 or 3.10 not found. Install one, then re-run:"
            echo "         brew install python@3.11"
            return 1
        fi
    fi
    # setuptools 81 dropped pkg_resources, which Basic Pitch's resampy imports
    "$MIDI_VENV_DIR/bin/python" -m pip install --quiet \
        "basic-pitch==0.4.0" "setuptools<81" || return 1
    "$MIDI_VENV_DIR/bin/python" -c "import basic_pitch.inference" \
        > /dev/null 2>&1 || return 1
}
if install_basic_pitch; then
    echo "  [OK] Basic Pitch installed"
    # PyGuitarPro writes the Guitar Pro tabs from Basic Pitch's notes. It is
    # pure Python, so it shares this venv. Installed on every run, which is
    # how a venv made before tabs existed gets it. Optional like the rest.
    if "$MIDI_VENV_DIR/bin/python" -m pip install --quiet "pyguitarpro==0.11" \
        && "$MIDI_VENV_DIR/bin/python" -c "import guitarpro" > /dev/null 2>&1; then
        echo "  [OK] PyGuitarPro installed (Guitar Pro tabs)"
    else
        echo "  [WARN] PyGuitarPro is not available - no Guitar Pro tabs will be written"
    fi
else
    echo "  [WARN] Basic Pitch is not available - stems will be saved without MIDI or tabs"
fi

echo

# Update the native messaging manifest
echo "Configuring native messaging host..."
cat > "$MANIFEST_FILE" << EOF
{
  "name": "com.centrifugue.stemextractor",
  "description": "Centrifugue native messaging host for audio stem separation",
  "path": "$HOST_SCRIPT",
  "type": "stdio",
  "allowed_extensions": ["centrifugue@nicholassmith.dev"]
}
EOF
echo "  Manifest created: $MANIFEST_FILE"

# Make host script executable
chmod +x "$HOST_SCRIPT"

# Create native messaging directories and symlinks
echo "Installing for browsers..."

mkdir -p "$FIREFOX_NATIVE_DIR"
ln -sf "$MANIFEST_FILE" "$FIREFOX_NATIVE_DIR/com.centrifugue.stemextractor.json"
echo "  [OK] Firefox: $FIREFOX_NATIVE_DIR"

mkdir -p "$ZEN_NATIVE_DIR"
ln -sf "$MANIFEST_FILE" "$ZEN_NATIVE_DIR/com.centrifugue.stemextractor.json"
echo "  [OK] Zen Browser: $ZEN_NATIVE_DIR"

# Create Chrome-specific manifest (uses allowed_origins instead of allowed_extensions)
# Keep the extension ID from a previous run if one was already configured;
# otherwise use a placeholder the user must replace after loading the extension
EXTENSION_ID="YOUR_EXTENSION_ID_HERE"
if [ -f "$CHROME_MANIFEST_FILE" ]; then
    EXISTING_ID=$(sed -n 's|.*chrome-extension://\([a-p]\{32\}\)/.*|\1|p' "$CHROME_MANIFEST_FILE")
    if [ -n "$EXISTING_ID" ]; then
        EXTENSION_ID="$EXISTING_ID"
    fi
fi
cat > "$CHROME_MANIFEST_FILE" << EOF
{
  "name": "com.centrifugue.stemextractor",
  "description": "Centrifugue native messaging host for audio stem separation",
  "path": "$HOST_SCRIPT",
  "type": "stdio",
  "allowed_origins": ["chrome-extension://$EXTENSION_ID/"]
}
EOF

mkdir -p "$CHROME_NATIVE_DIR"
ln -sf "$CHROME_MANIFEST_FILE" "$CHROME_NATIVE_DIR/com.centrifugue.stemextractor.json"
echo "  [OK] Chrome: $CHROME_NATIVE_DIR (requires extension ID update)"

mkdir -p "$ARC_NATIVE_DIR"
ln -sf "$CHROME_MANIFEST_FILE" "$ARC_NATIVE_DIR/com.centrifugue.stemextractor.json"
echo "  [OK] Arc: $ARC_NATIVE_DIR (requires extension ID update)"

mkdir -p "$BRAVE_NATIVE_DIR"
ln -sf "$CHROME_MANIFEST_FILE" "$BRAVE_NATIVE_DIR/com.centrifugue.stemextractor.json"
echo "  [OK] Brave: $BRAVE_NATIVE_DIR (requires extension ID update)"

echo

# Point git at the tracked hooks so the XPI rebuilds whenever
# extension-firefox/ is committed (.git/hooks is not version controlled)
echo "Configuring git hooks..."
if [ -d "$SCRIPT_DIR/.githooks" ] && git -C "$SCRIPT_DIR" rev-parse --git-dir > /dev/null 2>&1; then
    chmod +x "$SCRIPT_DIR/.githooks/"* 2>/dev/null || true
    git -C "$SCRIPT_DIR" config core.hooksPath .githooks
    echo "  [OK] core.hooksPath -> .githooks (auto-rebuilds the XPI on commit)"
else
    echo "  [SKIP] not a git checkout, or .githooks missing"
fi

echo
echo "=========================================="
echo "  Installation Complete!"
echo "=========================================="
echo
echo "=== Firefox / Zen Browser ==="
echo
echo "Permanent install (survives browser restarts):"
echo "1. Run: $SCRIPT_DIR/build-xpi.sh"
echo "2. Open about:config and set xpinstall.signatures.required = false"
echo "3. Open about:addons -> gear icon -> 'Install Add-on From File...'"
echo "4. Select: $SCRIPT_DIR/dist/centrifugue-firefox.xpi"
echo
echo "Temporary install (cleared on restart):"
echo "1. Open Firefox or Zen Browser"
echo "2. Go to: about:debugging#/runtime/this-firefox"
echo "3. Click 'Load Temporary Add-on'"
echo "4. Navigate to: $SCRIPT_DIR/extension-firefox"
echo "5. Select the manifest.json file"
echo
echo "=== Google Chrome / Brave / Arc ==="
echo
echo "1. Open the browser and go to: chrome://extensions (brave://extensions in Brave)"
echo "2. Enable 'Developer mode' (top right)"
echo "3. Click 'Load unpacked'"
echo "4. Navigate to: $SCRIPT_DIR/extension-chrome"
echo "5. Copy the extension ID shown under the extension name"
echo "6. Edit: $CHROME_MANIFEST_FILE"
echo "7. Replace YOUR_EXTENSION_ID_HERE with your extension ID"
echo
echo "A floating button will appear on YouTube video pages."
echo "Click it to download MP3 or extract stems!"
echo
echo "Stems will be saved to: ~/Downloads"
echo
