#!/usr/bin/env python3
"""
ENTERPRISE AUTONOMOUS AIDER LOOP (v3 - Traceback Engine)
Now captures actual Pytest tracebacks to give Aider the exact root cause.
"""
import subprocess
import re
import json
import time
import hashlib
from pathlib import Path

# --- CONFIGURATION ---
BACKLOG = Path("AUTO_BACKLOG.md")
STATE_FILE = Path("engine/agent_state.json")
MAX_TASKS_PER_RUN = 10
MAX_CONSECUTIVE_FAILS = 3
MAX_AIDER_TIMEOUT = 300
VERIFY_TIMEOUT = 120

def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"attempted_tasks": {}, "consecutive_failures": 0, "tasks_completed": 0}

def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2))

def hash_task(task_title, files):
    raw = f"{task_title}:{','.join(sorted(files))}"
    return hashlib.md5(raw.encode()).hexdigest()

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
        if task_hash in state["attempted_tasks"]:
            continue

        return {"title": title, "error": error, "files": target_files, "hash": task_hash, "raw_match": match.group(0)}
    return None

def get_pytest_context(files):
    """Runs pytest on the target files and extracts the actual traceback."""
    print("🔍 Capturing live Pytest traceback for context...")
    try:
        result = subprocess.run(
            ["pytest"] + files + ["--tb=short", "-q", "--timeout=10"],
            capture_output=True, text=True, timeout=60
        )
        # Extract just the failure section to keep context window small
        output = result.stdout + result.stderr
        if "FAILURES" in output:
            return output.split("FAILURES")[1][:2000] # Truncate to 2000 chars
        return output[:2000]
    except Exception:
        return "Could not capture live traceback."

def run_aider(task, traceback):
    prompt = f"""
    I need you to fix a bug in this codebase.
    
    BACKLOG WARNING:
    {task['error']}
    
    LIVE PYTEST TRACEBACK:
    {traceback}
    
    INSTRUCTIONS:
    1. Read the traceback to find the exact line causing the failure.
    2. Apply the minimal, surgical fix to resolve the error.
    3. Do NOT refactor unrelated code. Ensure syntax is perfectly valid.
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
        return False, "Aider Timeout"

def verify_fix():
    print("⚖️  Running Quality Gate & Pytest...")
    qg = subprocess.run(["python3", "tools/quality_gate.py"], capture_output=True)
    if qg.returncode != 0:
        return False, "Quality Gate Failed"
        
    try:
        pt = subprocess.run(
            ["pytest", "--timeout=10", "-q", "--tb=line", "--lf"], 
            capture_output=True, text=True, timeout=VERIFY_TIMEOUT
        )
        return pt.returncode == 0, pt.stdout
    except subprocess.TimeoutExpired:
        print(f"⏳ Verification timed out after {VERIFY_TIMEOUT}s. Treating as failure.")
        return False, "Pytest Timeout"

def main():
    print("🚀 Starting Enterprise Autonomous Aider Loop (v3 - Traceback Engine)...")
    state = load_state()
    
    tasks_run_this_session = 0
    
    while tasks_run_this_session < MAX_TASKS_PER_RUN:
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
        subprocess.run(["git", "commit", "-n", "-m", f"snapshot: pre-fix {task['title']}"], capture_output=True)
        
        # 2. Gather Context & Execute
        traceback = get_pytest_context(task["files"])
        aider_ok, aider_msg = run_aider(task, traceback)
        
        if aider_ok:
            tests_pass, verify_msg = verify_fix()
            if tests_pass:
                print("✅ FIX VERIFIED! Committing...")
                subprocess.run(["git", "add", "-A"])
                subprocess.run(["git", "commit", "-n", "-m", f"fix(autonomous): {task['title']}"])
                
                content = BACKLOG.read_text()
                content = content.replace(task["raw_match"], task["raw_match"].replace("- [ ]", "- [x]", 1), 1)
                BACKLOG.write_text(content)
                
                state["tasks_completed"] += 1
                state["consecutive_failures"] = 0
                continue
                
        # 3. Handle Failure
        print(f"❌ Fix failed or verification failed. Reverting...")
        subprocess.run(["git", "reset", "--hard", "HEAD~1"])
        
        state["attempted_tasks"][task["hash"]] = {"title": task["title"], "time": time.time()}
        state["consecutive_failures"] += 1
        save_state(state)
        
        time.sleep(5)

    print(f"\n🏁 Run complete. Tasks completed: {state['tasks_completed']}")
    save_state(state)

if __name__ == "__main__":
    main()
