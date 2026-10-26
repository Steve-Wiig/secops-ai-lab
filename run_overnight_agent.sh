#!/bin/bash
# The Overseer: Safely manages the agent lifecycle

cd /home/swiig/Documents/soc-autopilot || exit 1

echo "🌙 Starting Overnight Agent Supervisor..."

while true; do
    echo "[$(date)] 🔄 Refreshing Backlog Scanner..."
    # Run your backlog scanner to generate fresh AUTO_BACKLOG.md
    # (Assuming you have a script or command for this, e.g., python3 overnight/scanner.py)
    # If it's built into your pipeline, just ensure it runs here.
    
    echo "[$(date)] 🤖 Launching Autonomous Aider Loop..."
    python3 engine/autonomous_aider_loop.py
    
    echo "[$(date)] 💤 Agent cycle complete. Sleeping for 2 hours before next cycle..."
    sleep 7200 
done
