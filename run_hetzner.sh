#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────
# Hetzner runner — survives SSH disconnects via tmux
# ──────────────────────────────────────────────────────────
#
# Usage:
#   ./run_hetzner.sh                    # seeds + custom (fastest)
#   ./run_hetzner.sh --crtsh --fresh    # crt.sh scan (recommended)
#   ./run_hetzner.sh --full --fresh     # everything
#
# Reconnect after disconnect:
#   tmux attach -t sfmc
#
# View live log (from another SSH session):
#   tail -f ~/Projects/dommain/scan.log
#
# ──────────────────────────────────────────────────────────

set -euo pipefail
cd "$(dirname "$0")"

SESSION="sfmc"
LOGFILE="scan.log"
ARGS="${@:---crtsh --fresh}"

# Install tmux if missing
if ! command -v tmux &>/dev/null; then
    echo "[*] Installing tmux..."
    apt-get update -qq && apt-get install -y -qq tmux
fi

# Install python deps if missing
pip3 install -q aiodns uvloop aiohttp requests tqdm dnspython 2>/dev/null || true

# If already running in tmux session, just attach
if tmux has-session -t "$SESSION" 2>/dev/null; then
    echo "[*] Session '$SESSION' already running. Attaching..."
    echo "    To kill it: tmux kill-session -t $SESSION"
    exec tmux attach -t "$SESSION"
fi

echo "╔══════════════════════════════════════════════════════╗"
echo "║  SFMC Scanner — Hetzner Mode                        ║"
echo "║                                                      ║"
echo "║  Reconnect after disconnect:  tmux attach -t sfmc    ║"
echo "║  Live log:  tail -f scan.log                         ║"
echo "║  Kill:      tmux kill-session -t sfmc                ║"
echo "╚══════════════════════════════════════════════════════╝"
echo ""
echo "[*] Starting in tmux session '$SESSION' with args: $ARGS"
echo "[*] Output logged to: $LOGFILE"

# Launch in tmux — script + unbuffered output + tee to logfile
tmux new-session -d -s "$SESSION" \
    "python3 -u ns_domain_finder.py $ARGS 2>&1 | tee -a $LOGFILE; echo ''; echo '[DONE] Scan finished. Press enter to close.'; read"

# Attach immediately
exec tmux attach -t "$SESSION"
