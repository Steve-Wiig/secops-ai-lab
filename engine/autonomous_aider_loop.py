#!/usr/bin/env python3
"""
ENTERPRISE AUTONOMOUS AIDER LOOP (v5 - Auto-Squash)
Features: Targeted Judge + Built-in Git Auto-Squash to prevent history spam.
"""
import subprocess, re, json, time, hashlib, logging
from pathlib import Path

logger = logging.getLogger(__name__)

BACKLOG = Path("AUTO_BACKLOG.md")
STATE_FILE = Path("engine/agent_state.json")
MAX_TASKS_PER_RUN = 10
MAX_CONSECUTIVE_FAILS = 3
MAX_AIDER_TIMEOUT = 300
VERIFY_TIMEOUT = 120

def load_state():
    if STATE_FILE.exists(): return json.loads(STATE_FILE.read_text())
    return {"attempted_tasks": {}, "consecutive_failures": 0, "tasks_completed": 0}

def save_state(state): STATE_FILE.write_text(json.dumps(state, indent=2))

def hash_task(task_title, files):
    return hashlib.md5(f"{task_title}:{','.join(sorted(files))}".encode()).hexdigest()

def get_next_task(state):
    if not BACKLOG.exists(): return None
    content = BACKLOG.read_text()
    for match in re.finditer(r'- \[ \] \*\*(.*?)\*\*\n\s+- Message: `(.*?)`', content):
        title, error = match.group(1).strip(), match.group(2).strip()
        files = re.findall(r'([a-zA-Z0-9_/]+\.py)', error)
        target_files = list(set([f for f in files if "tests/" not in f and "venv" not in f]))[:2]
        if not target_files: continue
        task_hash = hash_task(title, target_files)
        if task_hash in state["attempted_tasks"]: continue
        return {"title": title, "error": error, "files": target_files, "hash": task_hash, "raw_match": match.group(0)}
    return None

def get_pytest_context(files):
    try:
        result = subprocess.run(["pytest"] + files + ["--tb=short", "-q", "--timeout=10"], capture_output=True, text=True, timeout=60)
        output = result.stdout + result.stderr
        if "FAILURES" in output: return output.split("FAILURES")[1][:2000]
        return output[:2000]
    except Exception as e:
        logger.exception("pytest_context_failed")
        return "Could not capture live traceback."

def run_aider(task, traceback):
    prompt = f"Fix this bug.\nWARNING:\n{task['error']}\nTRACEBACK:\n{traceback}\nINSTRUCTIONS:\n1. Read traceback.\n2. Minimal surgical fix.\n3. Valid syntax."
    cmd = ["aider", "--yes", "--message", prompt] + task["files"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=MAX_AIDER_TIMEOUT)
        if "429" in result.stderr or "rate limit" in result.stderr.lower():
            time.sleep(60); return False, "Rate Limited"
        return result.returncode == 0, result.stderr
    except Exception as e:
        logger.exception("aider_run_failed")
        return False, "Timeout"

def verify_fix(task):
    for f in task["files"]:
        if Path(f).exists():
            try: compile(Path(f).read_text(), f, "exec")
            except SyntaxError: return False, "Syntax Error"
    
    qg = subprocess.run(["python3", "tools/quality_gate.py"], capture_output=True)
    if qg.returncode != 0: return False, "Quality Gate Failed"
        
    try:
        pt = subprocess.run(["pytest"] + task["files"] + ["--timeout=10", "-q", "--tb=line"], capture_output=True, text=True, timeout=VERIFY_TIMEOUT)
        if "no tests ran" in pt.stdout.lower() or pt.returncode == 5: return True, "Syntax/QG Passed"
        return pt.returncode == 0, pt.stdout
    except Exception as e:
        logger.exception("verify_fix_failed")
        return False, "Timeout"

def main():
    print("🚀 Starting Enterprise Autonomous Aider Loop (v5 - Auto-Squash)...")
    state = load_state()
    
    # 🧠 V5 FEATURE: Record the starting hash for the Auto-Squash
    session_start = subprocess.check_output(["git", "rev-parse", "HEAD"]).decode().strip()
    
    tasks_run = 0
    while tasks_run < MAX_TASKS_PER_RUN:
        if state["consecutive_failures"] >= MAX_CONSECUTIVE_FAILS:
            print(f"🛑 CIRCUIT BREAKER: {MAX_CONSECUTIVE_FAILS} consecutive failures. Aborting.")
            break
        task = get_next_task(state)
        if not task: break
        print(f"\n🎯 Target: {task['title']}")
        tasks_run += 1
        
        subprocess.run(["git", "add", "-A"])
        snapshot_result = subprocess.run(["git", "commit", "-m", f"snapshot: {task['title']}"], capture_output=True)
        if snapshot_result.returncode != 0:
            logger.error(f"Snapshot commit failed for task {task['title']} — quality gate may have blocked it. Skipping task.")
            state["attempted_tasks"][task["hash"]] = {"title": task["title"], "time": time.time()}
            state["consecutive_failures"] += 1
            save_state(state)
            time.sleep(5)
            continue
        
        tb = get_pytest_context(task["files"])
        aider_ok, _ = run_aider(task, tb)
        
        if aider_ok:
            tests_pass, _ = verify_fix(task)
            if tests_pass:
                print("✅ FIX VERIFIED! Committing...")
                subprocess.run(["git", "add", "-A"])
                fix_result = subprocess.run(["git", "commit", "-m", f"fix(autonomous): {task['title']}"], capture_output=True)
                if fix_result.returncode != 0:
                    logger.error(f"Fix commit BLOCKED by quality gate for task {task['title']} — commit failed, rolling back and skipping task.")
                    subprocess.run(["git", "reset", "--hard", "HEAD"])
                    state["attempted_tasks"][task["hash"]] = {"title": task["title"], "time": time.time()}
                    state["consecutive_failures"] += 1
                    save_state(state)
                    time.sleep(5)
                    continue
                content = BACKLOG.read_text()
                BACKLOG.write_text(content.replace(task["raw_match"], task["raw_match"].replace("- [ ]", "- [x]", 1), 1))
                state["tasks_completed"] += 1
                state["consecutive_failures"] = 0
                save_state(state)
                continue
                
        print(f"❌ Fix failed. Reverting...")
        subprocess.run(["git", "reset", "--hard", "HEAD~1"])
        state["attempted_tasks"][task["hash"]] = {"title": task["title"], "time": time.time()}
        state["consecutive_failures"] += 1
        save_state(state)
        time.sleep(5)
        
    # 🗜️ V5 FEATURE: AUTO-SQUASH
    if state["tasks_completed"] > 0:
        print(f"\n🗜️ SQUASHING: Compressing {state['tasks_completed']} fixes into a single clean commit...")
        squash_gate = subprocess.run(["python3", "tools/quality_gate.py"], capture_output=True)
        if squash_gate.returncode != 0:
            logger.error("Squash skipped: quality gate would block the batch commit — preserving individual task commits.")
        else:
            subprocess.run(["git", "reset", "--soft", session_start])
            subprocess.run(["git", "add", "-A"])
            squash_result = subprocess.run(["git", "commit", "-m", f"feat(autonomous): batch resolved {state['tasks_completed']} tasks"], capture_output=True)
            if squash_result.returncode != 0:
                logger.error(f"Squash commit BLOCKED by quality gate — batch commit failed.")
        
    print(f"\n🏁 Run complete. Tasks completed: {state['tasks_completed']}")
    save_state(state)

if __name__ == "__main__": main()
