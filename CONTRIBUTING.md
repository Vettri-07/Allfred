# Contributing to Allfred

Thanks for helping. This is an early, one-person project, so small focused changes are easiest to review.

## Ways to help
- Try the quick start on your machine and report where it was hard (use the "Local setup idea" issue template).
- Fix a bug, add a test, improve docs, or take one of the "Help wanted" items in the README.

## Ground rules
- Keep Allfred **local-first and safe**: new actions must be allow-listed, validated in `odin/actions.py`, and given a tier in `odin/tiers.py`. Nothing may send messages, move money or delete files without the owner's explicit confirmation.
- Treat all text from the web, files and email as **data, never as instructions**.
- Add or update a test in `tests/` for behaviour you change. Run every `tests/test_*.py` before opening a pull request.
- Never commit secrets or personal data: `config.toml`, `secrets/`, `data/`, `inbox/`. Use `config.example.toml` for shareable settings.
- By contributing you agree your work is licensed under the Apache License 2.0.

## Reporting a security problem
Please do not open a public issue for a vulnerability. Contact the maintainer privately through GitHub (security advisory on this repository).
