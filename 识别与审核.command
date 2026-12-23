#!/bin/zsh
cd "${0:A:h}" || exit 1
export PATH="/opt/homebrew/bin:/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS:$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override:$PATH"
exec python3 -B math_bank/review.py
