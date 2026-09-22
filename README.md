<div align="center">

<img src="melody_logo.png" alt="Melody Logo" width="120" style="border-radius: 50%;" />

# Melody

### Intelligent Autonomous Voice Assistant & Desktop Copilot for Windows

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![Platform: Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6.svg)](https://www.microsoft.com/windows)
[![Tests: 40 Passed](https://img.shields.io/badge/tests-40%2F40%20passing-success.svg)](tests/)
[![Latency: <1ms Offline](https://img.shields.io/badge/local%20latency-%3C1ms-orange.svg)](#benchmarks)

**Melody** is a hybrid, low-latency AI voice assistant and desktop automation copilot engineered specifically for Windows. It marries sub-millisecond local regex execution, semantic gateway intent classification, and large language model reasoning (Gemini 2.5 Flash) to give you instant desktop control with intelligent multi-step task execution.

[Architecture](#architecture) • [Benchmarks](#benchmarks) • [Routing Table](#command-routing-matrix) • [Features](#features) • [Installation](#getting-started) • [Configuration](#configuration)

---

</div>

## Overview

Traditional voice assistants suffer from high cloud latency (1–3 seconds just to pause music or open an app) or rigid offline syntax that fails on natural speech. 

**Melody bridges both worlds using a 3-tier triage architecture:**
1. **Tier 1 (Instant Local):** High-frequency desktop commands (open app, media controls, volume, clipboard typing, window shortcuts) execute in **< 0.5 ms** with zero cloud or network dependencies.
2. **Tier 2 (Jev Semantic Gateway):** Ambiguous or natural-language phrased actions are triaged locally via the Jev semantic router in **15–40 ms** to identify target intents without touching the cloud.
3. **Tier 3 (Gemini 2.5 Cloud Planner):** Complex reasoning, composition queries (*"write an email saying happy birthday"*), compound goals (*"open chrome profile aman, search flights to tokyo, and paste in notepad"*), and question-answering route to Google Gemini 2.5 Flash via Vercel AI Gateway with persistent plan caching.

Melody also includes a **Mobile Companion Web PWA** powered by Cloudflare Tunnels and WebSockets, enabling you to speak to Melody or control your workstation directly from your phone anywhere on your local network or remotely.

---

## Architecture

```mermaid
flowchart TD
    subgraph Audio_Input [Voice & Input Pipeline]
        MIC[Desktop Microphone / USB Mic] --> VOSK[Vosk Offline STT]
        PHONE[Mobile Companion PWA] -->|WebSocket / WebRTC| TUNNEL[Cloudflare Tunnel / LAN]
        TUNNEL --> PHONE_SERVER[phone_server.py]
        PHONE_SERVER --> STT[Speech Recognition Engine]
        VOSK --> WAKE{Wake Word Detected?}
        STT --> WAKE
    end

    subgraph State_Control [State & Gate Control]
        WAKE -->|Yes| GATE{Melody Speaking?}
        GATE -->|Yes: Discard self-trigger| DRAIN[Drop Audio Frame]
        GATE -->|No: User Command| TRIAGE[Tiered Action Triage Engine]
    end

    subgraph Triage_Engine [actions.py: 3-Tier Intent Hierarchy]
        TRIAGE -->|Pattern Matched <0.5ms| T1[Tier 1: Fast Local Path]
        TRIAGE -->|Composition / Complex| T2[Tier 2: Jev Gateway]
        T2 -->|High Conf Local Intent| T1
        T2 -->|Low Conf / Q&A / Complex| T3[Tier 3: Gemini 2.5 Flash]
        T3 -->|Check Cache| CACHE{Plan Cache Hit?}
        CACHE -->|Hit <2ms| PLAN[Execute Cached Plan]
        CACHE -->|Miss| LLM[Vercel AI Gateway / Gemini]
        LLM -->|Save to Cache| PLAN
    end

    subgraph Execution [System Automation Subsystems]
        T1 --> EXEC[Action Dispatcher]
        PLAN --> EXEC
        EXEC --> WIN[pywin32 / Windows Shell]
        EXEC --> COM[Excel COM Automation]
        EXEC --> CHROME[Chrome Profile Switcher]
        EXEC --> SHELL[Scoped PowerShell Runner]
        EXEC --> CLIP[Clipboard Preserving Typer]
    end

    subgraph Feedback [Auditory & Visual Feedback]
        EXEC --> TTS[Azure Cognitive / Edge TTS]
        EXEC --> GUI[Card UI State: Listening / Thinking / Speaking]
    end
```

---

## Benchmarks & Performance

Melody logs exact telemetry at every execution layer via `[timing] layer=... elapsed=...ms total=...ms`.

| Layer | Subsystem | Average Latency | Network Required? | Primary Use Cases |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1** | Fast Offline Regex | **0.3 – 0.8 ms** | ❌ No (Hermetic) | Media keys, volume, opening registered apps, switching tabs, pure typing, scoped CLI commands |
| **Plan Cache** | Disk LRU/TTL Cache | **1.2 – 2.5 ms** | ❌ No | Previously resolved compound goals (e.g., repeated workflows) |
| **Tier 2** | Jev Semantic Gateway | **18 – 45 ms** | ❌ No (Local HTTP) | Semantic classification of fuzzy inputs (`launch calculator`, `drop volume`) |
| **Tier 3** | Gemini 2.5 Flash Planner | **550 – 1200 ms** | 🌐 Yes | Composition (*"compose an email"*), general Q&A, unfamiliar app orchestration, complex compound chains |

---

## Command Routing Matrix

Melody uses strict pattern discriminators so user intent lands on the optimal tier without unnecessary API calls or false positives:

| User Input | Routed Tier | Reason & Mechanism | Execution Handler |
| :--- | :--- | :--- | :--- |
| `"pause music"` / `"mute"` | **Tier 1** | Direct media keyword match | `do_media("playpause")` |
| `"volume up"` / `"unmute"` | **Tier 1** | Direct volume keyword match | `do_media("volumeup")` |
| `"open chrome"` / `"launch excel"` | **Tier 1** | App catalog lookup with fuzzy fallback | `do_open("chrome")` |
| `"switch to second profile"` | **Tier 1** | Dynamic Chrome profile index in `config.json` | `_switch_chrome_profile(index)` |
| `"type hello world"` | **Tier 1** | Short dictation, preserves user clipboard | `do_type("hello world")` |
| `"write an email saying hello"` | **Tier 3** | Bypasses local typing via `_COMPOSITION_TRIGGERS` | `brain.plan_actions` (Gemini) |
| `"ping 8.8.8.8"` / `"git status"` | **Tier 1** | CLI verb check (`_CLI_VERBS`, flags, paths) | `do_shell("ping 8.8.8.8")` |
| `"run a marathon"` | **Tier 3 / Jev** | Non-command shaped noun phrase rejected by shell | Handled safely; never runs shell |
| `"open notepad and write draft"` | **Tier 3** | Compound goal (whole-word splitting) | Multi-step JSON plan generation |
| `"what is quantum computing?"` | **Tier 3** | Direct conversational query | TTS conversational answer |

---

## System Workflow & Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Idle: System Startup

    Idle --> Listening: Wake Word Detected ("Melody")
    Listening --> Thinking: Speech Silence Detected
    
    state Thinking {
        [*] --> FastTriage
        FastTriage --> LocalExecution: Pattern Match Found (<1ms)
        FastTriage --> JevSemantic: Ambiguous Intent
        JevSemantic --> LocalExecution: High Confidence Local
        JevSemantic --> CloudPlanning: Q&A / Low Confidence
        FastTriage --> CloudPlanning: Composition / Compound Goal
        CloudPlanning --> LocalExecution: JSON Action Plan
    }

    Thinking --> Speaking: Action Dispatched with Spoken Confirmation
    
    state Speaking {
        [*] --> TTSActive: Azure / Edge TTS
        TTSActive --> SpeakingGate: Suppress Mic Input (Anti-Feedback)
    }

    Speaking --> Idle: TTS Complete (Gate Released)
    Thinking --> Idle: Silent Execution Complete
```

---

## Features

### 1. Multi-Tier Triage Engine
- **Instant local fast path:** Regex matching for `open`, `close`, `type`, `press`, `volume`, `media`, and shell commands.
- **Composition discrimination:** Natural composition requests like *"draft an email"*, *"write me a letter"*, or *"code for a binary search tree"* automatically bypass offline typing to reach Gemini.
- **CLI shape validation:** Shell execution requires genuine command-line shape (`ping`, flags, paths, CLI verbs). Noun phrases like *"run a test"* or *"run a marathon"* will never trigger destructive shell execution.

### 2. Context-Aware Desktop Automation
- **Window management:** Brings existing app instances to the foreground instead of spawning duplicate processes.
- **Excel COM integration:** Scriptable workbook and cell modification via native Windows COM automation (`win32com.client`).
- **Dynamic Chrome Profile Switching:** Seamless profile switching via hotkeys and configured user profile aliases.
- **Clipboard preservation:** Typing operations save existing clipboard content, stream text via Windows clipboard paste, and restore user data within milliseconds.

### 3. Mobile Companion Remote
- **Zero-config phone pairing:** Generates a real-time QR code upon launch.
- **Cloudflare tunnel integration:** Secure, zero-port-forwarding public tunnel (`cloudflared`) allowing phone access from any Wi-Fi or cellular network.
- **Web audio streaming:** Stream live microphone audio from your phone browser directly into Melody's speech recognizer.
- **Touch quick-actions:** Media playback, volume sliders, app launch buttons, and terminal triggers directly on mobile.

### 4. Anti-Self-Trigger Speaking Gate
- Background speech recognition is automatically paused and audio input queues are purged during active TTS speech.
- Eliminates the infinite feedback loop where the assistant's own voice triggers wake-word activations.

### 5. Hermetic Test Suite
- Comprehensive unit test suite (`tests/test_fast_path.py`) covering 40 distinct triage patterns, edge cases, compound goals, and fallbacks.
- **100% hermetic:** Network calls are strictly blocked via an internal unit test firewall; entire 40-test suite runs in **~0.28 seconds**.

---

## Project Structure

```text
melody/
├── actions.py             # Tier 1 fast-path regex, command handlers, shell/app execution
├── brain.py               # Tier 3 cloud planner (Gemini 2.5 Flash via Vercel AI Gateway)
├── jev.py                 # Tier 2 semantic gateway client & routing definitions
├── main.py                # Core loop, microphone ingestion, STT (Vosk/Whisper), state gate
├── gui.py                 # Floating Card UI with microphone visualizer & status feedback
├── phone_server.py        # Web server & WebSocket bridge for mobile companion PWA
├── speaker.py             # Multi-engine TTS (Azure Cognitive Speech, Edge TTS, SAPI5)
├── app_index.py           # Fast Windows start menu and application path scanner
├── apps_index.json        # Cached index of installed Windows executables and URIs
├── config.json            # Active runtime configuration (credentials gitignored)
├── config.example.json    # Sanitized template configuration
├── requirements.txt       # Python dependencies
├── build_portable.ps1     # PyInstaller standalone build script
├── tests/
│   └── test_fast_path.py  # 40 hermetic unit tests with network isolation
├── README.md              # Documentation, architecture, and guides
└── LICENSE                # MIT License
```

---

## Getting Started

### Prerequisites
- **Operating System:** Windows 10 or Windows 11 (64-bit)
- **Python:** Python 3.10, 3.11, or 3.12
- **Audio:** Working microphone and speakers

### Installation

1. **Clone the repository:**
   ```bash
   git clone https://github.com/northornsmedia/melody.git
   cd melody
   ```

2. **Create a virtual environment:**
   ```bash
   python -m venv venv
   .\venv\Scripts\activate
   ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Set up offline speech recognition model (Vosk):**
   ```bash
   python download_model.py
   ```

5. **Configure credentials:**
   Copy `config.example.json` to `config.json` and provide your API keys:
   ```bash
   copy config.example.json config.json
   ```

---

## Configuration

Edit `config.json` to tailor Melody to your setup:

```json
{
  "wake_words": ["melody", "melanie"],
  "engine": "whisper",
  "whisper_model": "small",
  "tts": true,
  "azure": {
    "key": "YOUR_AZURE_SPEECH_KEY",
    "region": "eastus"
  },
  "vercel": {
    "key": "YOUR_VERCEL_GATEWAY_KEY",
    "model": "google/gemini-2.5-flash",
    "providers": ["vertex"]
  },
  "jev": {
    "enabled": true,
    "min_confidence": 0.6
  },
  "chrome_profiles": [
    {
      "name": "Work",
      "dir": "Profile 1",
      "press_count": 0,
      "aliases": ["first", "1", "work"]
    },
    {
      "name": "Personal",
      "dir": "Profile 2",
      "press_count": 1,
      "aliases": ["second", "2", "personal"]
    }
  ]
}
```

---

## Usage

### Running the Desktop GUI
Launch Melody with the floating interactive status card:
```bash
python gui.py
```

### Running in Headless / Terminal Mode
```bash
python main.py
```

### Running Mobile Companion Remote
Start the phone server and display the Cloudflare Tunnel pairing QR code:
```bash
python phone_server.py
```
Scan the displayed QR code with your smartphone camera to immediately stream audio or control your desktop remotely.

---

## Running Unit Tests

Melody includes a hermetic test suite that validates triage ordering, keyword guards, compound splitting, and fallback mechanics without making network requests.

Run all tests:
```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

Expected output:
```text
Ran 40 tests in 0.280s

OK
```

---

## Security & Roadmap

> [!NOTE]
> Melody is currently in active development (**Build Phase**). Core capabilities prioritize flexibility and speed.

Upcoming milestones (**Lockdown Phase**):
- [ ] **Python execution sandboxing:** Restrict `do_python_exec` behind explicit voice confirmation or containerized environments.
- [ ] **Destructive action confirmation:** Voice prompt confirmation for file deletions, process terminations, or system reboots.
- [ ] **Local biometric / PIN pairing:** Cryptographic authentication for incoming mobile companion WebSocket sessions.

---

## License

This project is licensed under the **MIT License** - see the [LICENSE](LICENSE) file for details.

---

<div align="center">
  <sub>Built by Northorns Media • Engineered for low-latency desktop AI automation</sub>
</div>
