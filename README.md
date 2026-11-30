# Allfred

**A local-first personal assistant for Windows.** Allfred lives on your desktop as a small animated sentinel, listens for a hotkey or a wake word, and does useful things on your own computer: open apps and folders, take notes, set reminders, answer questions with a local language model, and (optionally) take orders from your phone. Speech recognition, the language model and the voice all run on your machine by default. No account is needed and nothing is sent to the cloud unless you switch a feature on.

Its default persona is **ODIN**, a calm, stoic butler, and the Python package is still called `odin`. Both are easy to change in `config.toml`.

> **Status: early.** This is the first public release of a one-person project. It works on the author's Windows 11 laptop and is covered by an automated test suite, but expect rough edges. Windows only for now. **Help is very welcome, especially on making it easier to run on other people's machines (see below).**

## Why Allfred

**Your busy work, handled while you're away.** Allfred keeps working in the background on the things you're too busy to do every day: preparing job applications, drafting replies, tracking deadlines and keeping you on top of your day.

**A brain you own, on a computer you control.** Online assistants need your passwords, personal details and payment information, and anything online can be breached. Allfred runs its AI on your own machine. Your credentials, personal details and payment information stay on your computer and never reach the AI or any cloud service. Because the AI lives on your own hardware, it's easy to trust.

## What it can do

- **Voice and hotkey:** press `Ctrl+Shift+Space` or say the wake word. Speech-to-text uses Whisper (CPU), speech uses Kokoro (local neural voice) with a Windows voice fallback.
- **Local brain:** a small instruction-tuned model served by [Ollama](https://ollama.com) turns what you say into one action from a fixed, allow-listed set.
- **Everyday helpers:** open apps and folders (fuzzy name matching), search your allowed folders, notes, timers, reminders that survive restarts, deadline tracking, system status, volume and media keys.
- **Butler duties:** idle-app closer, health nudges, a morning report, a "needs you" queue, optional phone pings.
- **Phone control (optional):** talk to your own private Discord bot from your phone. Only your account is obeyed.
- **Freelance inbox helper (optional, read-only):** reads platform notification emails, flags likely scams and drafts replies for *you* to send. It has no code path that sends anything.

See [docs/FEATURES.md](docs/FEATURES.md) for the full list.

## Safety model

Allfred is built so that the assistant cannot surprise you:

- The model only returns an **action name and arguments**. `odin/actions.py` validates them. Nothing read from the web, a file or an email is ever treated as a command.
- Actions are in **tiers**: free, ask once, ask twice (money, passwords, trades), never. An action nobody classified asks first.
- It **cannot** delete, move, rename, install, pay, send messages or run shell commands. Those actions do not exist.
- File access is limited to `allowed_folders` in your config, with a deny list for system and credential folders.
- Messages that look like a password, card number or one-time code are refused.
- Secrets (bot tokens, app passwords, API keys) live in the `secrets/` folder, which is git-ignored, and never in `config.toml` or the logs.

## Quick start (Windows 10/11)

1. Install [Python 3.11+](https://www.python.org/downloads/) and [Ollama](https://ollama.com).
2. Clone this repository and open PowerShell in its folder.
3. Run `.\setup.ps1`. It creates a private virtual environment inside the folder and downloads the Whisper model. Nothing is installed system-wide.
4. Copy `config.example.toml` to `config.toml` and edit it (your name, microphone, allowed folders, model).
5. Pull the model named in `config.toml` with Ollama (for example `ollama pull <model>`).
6. For the neural voice, put the Kokoro files `kokoro-v1.0.onnx` and `voices-v1.0.bin` in `data/models/kokoro`, or set `tts_engine = "winrt"` to use a Windows voice.
7. Run `.\run_odin_debug.bat` (with a console) or `.\run_odin.bat` (silent).

Health check: `.venv\Scripts\python.exe tools\selftest.py`. Tests: `python tests\test_router.py` (every `tests\test_*.py` runs on its own).

## Help wanted: make it easy to run locally

The biggest thing holding Allfred back is setup friction. If you have ideas, or want to build any of these, please open an issue or a discussion. **Opinions from people who tried to install it and got stuck are the most valuable thing you can give.**

- A one-click installer or a first-run setup wizard (Python, Ollama, models, mic test).
- Automatic model download and a recommended-model picker for different amounts of RAM and VRAM.
- A CPU-only profile and smaller or quantised models for low-end laptops.
- Better wake-word detection with lower CPU use.
- Linux and macOS ports (the Windows-specific code is in `odin/winctl.py`, `odin/appindex.py` and the launcher scripts).
- Clearer error messages when Ollama, the microphone or a model is missing.
- Packaging (a single `pip install` or a Windows installer).
- Docs, translations and more voices.

Use the "Local setup idea" issue template, or just tell us where you got stuck.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). **Never paste tokens, passwords or your `config.toml` into an issue.**

## License

[Apache License 2.0](LICENSE). See [NOTICE](NOTICE).
