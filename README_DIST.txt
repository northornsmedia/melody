========================================================================
                       MELODY - PORTABLE EDITION
========================================================================

Welcome to Melody, your voice-driven AI desktop assistant for Windows.
This folder is 100% portable: no Python installation, no external dependencies,
and zero system setup required.

------------------------------------------------------------------------
WHAT TO DOUBLE-CLICK
------------------------------------------------------------------------
* Melody.exe
  Double-click to start Melody's always-on-top Card GUI and voice loop.
  Listens for wake words ("Melody ...", "Hey Melody ...", "Suno Melody ...")
  and executes fast local and cloud actions.

* MelodyRemote.exe
  Double-click to open the Melody Phone Remote companion card.
  Displays a secure QR code and Cloudflare tunnel link to control your PC
  directly from your smartphone browser (touch trackpad, voice, hotkeys).

------------------------------------------------------------------------
MICROPHONE PERMISSIONS NOTE
------------------------------------------------------------------------
Melody requires microphone access to hear voice commands.
If Melody reports that no audio is received, ensure Windows microphone permissions
are enabled:
  1. Open Windows Settings (Win + I)
  2. Navigate to "Privacy & Security" -> "Microphone"
  3. Turn ON "Microphone access" and "Let desktop apps access your microphone"

------------------------------------------------------------------------
HOW TO USE & HOW TO QUIT
------------------------------------------------------------------------
* Voice Commands:
  Say "melody <command>" e.g.:
    "melody open chrome"
    "melody type hello world"
    "melody press enter"
    "melody search best movies"
    "melody take screenshot"
    "melody volume up" / "melody mute"

* Quitting:
  - Voice: Simply say "melody stop" or "stop"
  - GUI: Close the Melody desktop card window

------------------------------------------------------------------------
KEY ROTATION (NO REBUILD REQUIRED)
------------------------------------------------------------------------
API keys and runtime configurations are loaded directly from the adjacent
"config.json" file.

To rotate or update an API key (Deepgram, Gemini, Groq, Azure, etc.):
  1. Open "config.json" in any text editor (Notepad, VS Code).
  2. Paste your updated key into the corresponding section.
  3. Save the file and restart Melody.exe.
NO RECOMPILATION OR REBUILD IS NEEDED.

------------------------------------------------------------------------
SPEECH ENGINES & MODEL AUTO-DOWNLOAD
------------------------------------------------------------------------
* Cloud STT (Default: Deepgram Nova-3 / Groq):
  Lightning-fast (~150-200ms) transcription. Works out of the box with
  the keys configured in config.json.

* Offline Local Whisper:
  High-accuracy local neural speech model. If selected, downloads and caches
  the model weights on first run to your user profile cache.

* Offline Local Vosk:
  Lightweight fallback model. If selected via --engine vosk and the model
  is not present, Melody will automatically download the small (~40MB) model
  into a local "model\" folder on first run.

========================================================================
