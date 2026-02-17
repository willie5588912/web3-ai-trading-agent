#!/bin/bash
# Trading Bot Runner — auto-restarts on crash, logs to file
# Usage: ./run_trading_bot.sh
# To run in background: tmux new-session -d -s trading './run_trading_bot.sh'
# To attach: tmux attach -t trading
# To stop: tmux kill-session -t trading

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# Activate virtual environment
source .venv/bin/activate

LOG_DIR="$SCRIPT_DIR/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/trading_bot_$(date +%Y%m%d).log"

MAX_RESTARTS=50
RESTART_DELAY=30  # seconds between restarts
restart_count=0

echo "========================================" | tee -a "$LOG_FILE"
echo "Trading Bot Starting at $(date)" | tee -a "$LOG_FILE"
echo "Log file: $LOG_FILE" | tee -a "$LOG_FILE"
echo "Max restarts: $MAX_RESTARTS" | tee -a "$LOG_FILE"
echo "========================================" | tee -a "$LOG_FILE"

while [ $restart_count -lt $MAX_RESTARTS ]; do
    echo "" | tee -a "$LOG_FILE"
    echo "[$(date)] Starting trading bot (run #$((restart_count + 1)))" | tee -a "$LOG_FILE"
    echo "----------------------------------------" | tee -a "$LOG_FILE"

    # Run the bot — no --iterations flag = runs indefinitely
    cd "$SCRIPT_DIR/on-chain"
    python uniswap_v4_stateful_trading_agent.py 2>&1 | tee -a "$LOG_FILE"
    exit_code=$?

    echo "" | tee -a "$LOG_FILE"
    echo "[$(date)] Bot exited with code $exit_code" | tee -a "$LOG_FILE"

    if [ $exit_code -eq 0 ]; then
        echo "[$(date)] Clean exit — not restarting" | tee -a "$LOG_FILE"
        break
    fi

    restart_count=$((restart_count + 1))
    echo "[$(date)] Restarting in ${RESTART_DELAY}s... (restart $restart_count/$MAX_RESTARTS)" | tee -a "$LOG_FILE"
    sleep $RESTART_DELAY
done

if [ $restart_count -ge $MAX_RESTARTS ]; then
    echo "[$(date)] Max restarts ($MAX_RESTARTS) reached — giving up" | tee -a "$LOG_FILE"
fi

echo "[$(date)] Trading bot runner exiting" | tee -a "$LOG_FILE"
