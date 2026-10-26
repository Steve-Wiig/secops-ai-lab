#!/usr/bin/env python3
"""
ENTERPRISE AUTONOMOUS AIDER LOOP
Features:
- Ouroboros Protection (Memory DB to prevent infinite loops)
- Budget Circuit Breaker (Hard caps on attempts and consecutive failures)
- API Rate Limit Backoff
"""
import subprocess
import re
import json
import time
import hashlib
from pathlib import Path

# --- CONFIGURATION & CIRCUIT BREAKERS ---
BACKLOG = Path("AUTO_BACKLOG.md")
STATE_FILE = Path("engine/agent_state.json")
MAX_TASKS_PER_RUN = 10        # Hard stop after 10 tasks to prevent runaway loops
MAX_CONSECUTIVE_FAILS = 3     # Kill switch: if it fails 3 times in a row, abort run
MAX_AIDER_TIMEOUT = 300       # 5 minutes max per Aider execution
VERIFY_TIMEOUT = 120          # 2 minutes max for Pytest/Quality Gate

# --- STATE MANAGEMENT ---
def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"attempted_tasks": {}, "consecutive_failures": 0, "tasks_completed": 0}

def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2))

def hash_task(task_title, files):
    """Creates a unique fingerprint for a task to prevent Ouroboros loops."""
    raw = f"{task_title}:{','.join(sorted(files))}"
    return hashlib.md5(raw.encode()).hexdigest()

# --- CORE FUNCTIONS ---
def get_next_task(state):
    if not BACKLOG.exists(): return None
    content = BACKLOG.read_text()
    for match in re.finditer(r'- \[ \] \*\*(.*?)\*\*\n\s+- Message: `(.*?)`', content):
        title = match.group(1).strip()
        error = match.group(2).strip()
        
        files = re.findall(r'([a-zA-Z0-9_/]+\.py)', error)
        target_files = list(set([f for f in files if "tests/" not in f and "venv" not in f]))[:2]
        
        if not target_files: continue
        
        task_hash = hash_task(title, target_files)
        # Ouroboros Check: Have we already tried and failed this exact task today?
        if task_hash in state["attempted_tasks"]:
            continue
            
        return {"title": title, "error": error, "files": target_files, "hash": task_hash, "raw_match": match.group(0)}
    return None

def run_aider(task):
    prompt = f"""
    I need you to fix a CI failure in this codebase.
    
    ERROR CONTEXT:
    {task['error']}
    
    INSTRUCTIONS:
    1. Analyze the provided files to find the root cause of the error.
    2. Apply the minimal, surgical fix required to resolve the error.
    3. Do NOT refactor, rename variables, or change any unrelated code.
    4. Ensure all Python syntax is perfectly valid.
    """
    
    cmd = ["aider", "--yes", "--message", prompt] + task["files"]
    print(f"🤖 Executing Aider on: {', '.join(task['files'])}")
    
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=MAX_AIDER_TIMEOUT)
        if "429 Too Many Requests" in result.stderr or "rate limit" in result.stderr.lower():
            print("⏳ API Rate Limit hit. Sleeping for 60s...")
            time.sleep(60)
            return False, "Rate Limited"
        return result.returncode == 0, result.stderr
    except subprocess.TimeoutExpired:
        return False, "Timeout"

def verify_fix():
    print("⚖️  Running Quality Gate & Pytest...")
    qg = subprocess.run(["python3", "tools/quality_gate.py"], capture_output=True)
    if qg.returncode != 0:
        return False, "Quality Gate Failed"
        
    pt = subprocess.run(
        ["pytest", "--timeout=10", "-q", "--tb=line", "--lf"], 
        capture_output=True, text=True, timeout=VERIFY_TIMEOUT
    )
    return pt.returncode == 0, pt.stdout

def main():
    print("🚀 Starting Enterprise Autonomous Aider Loop...")
    state = load_state()
    
    tasks_run_this_session = 0
    
    while tasks_run_this_session < MAX_TASKS_PER_RUN:
        # CIRCUIT BREAKER 1: Consecutive Failures
        if state["consecutive_failures"] >= MAX_CONSECUTIVE_FAILS:
            print(f"🛑 CIRCUIT BREAKER: {MAX_CONSECUTIVE_FAILS} consecutive failures. Aborting run to save API credits.")
            break
            
        task = get_next_task(state)
        if not task:
            print("✅ Backlog empty or all actionable items already attempted. Sleeping.")
            break
            
        print(f"\n🎯 Target: {task['title']}")
        tasks_run_this_session += 1
        
        # 1. Git Snapshot
        subprocess.run(["git", "add", "-A"])
        subprocess.run(["git", "commit", "-m", f"snapshot: pre-fix {task['title']}"], capture_output=True)
        
        # 2. Execute & Verify
        aider_ok, aider_msg = run_aider(task)
        if aider_ok:
            tests_pass, verify_msg = verify_fix()
            if tests_pass:
                print("✅ FIX VERIFIED! Committing...")
                subprocess.run(["git", "add", "-A"])
                subprocess.run(["git", "commit", "-m", f"fix(autonomous): {task['title']}"])
                
                # Mark as done in backlog
                content = BACKLOG.read_text()
                content = content.replace(task["raw_match"], task["raw_match"].replace("- [ ]", "- [x]", 1), 1)
                BACKLOG.write_text(content)
                
                state["tasks_completed"] += 1
                state["consecutive_failures"] = 0 # Reset breaker on success
                continue
                
        # 3. Handle Failure
        print(f"❌ Fix failed or verification failed. Reverting...")
        subprocess.run(["git", "reset", "--hard", "HEAD~1"])
        
        # Record failure in Memory DB to prevent Ouroboros loop
        state["attempted_tasks"][task["hash"]] = {"title": task["title"], "time": time.time()}
        state["consecutive_failures"] += 1
        save_state(state)
        
        time.sleep(5)

    print(f"\n🏁 Run complete. Tasks completed: {state['tasks_completed']}")
    save_state(state)

if __name__ == "__main__":
    main()
