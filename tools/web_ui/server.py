from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, FileResponse, StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import os
import json
import asyncio
import time
import urllib.request
from pathlib import Path
from openai import OpenAI
import hmac
import logging

log = logging.getLogger("web_ui.server")

# Bearer token for state-mutating web UI routes. Read from env only; never
# hardcoded, never read from a file.
WEBUI_TOKEN = os.environ.get("SOC_WEBUI_TOKEN", "").strip()


def _check_auth(request: Request):
    """Validate Authorization: Bearer <token> for state-mutating routes.

    Returns a JSONResponse to return to the caller when access is denied,
    or None when the request is authorized. Fails closed: if
    SOC_WEBUI_TOKEN is unset/empty, mutating routes return 503 and an error
    is logged instead of silently allowing access.
    """
    token = WEBUI_TOKEN
    if not token:
        log.error("SOC_WEBUI_TOKEN is not set; refusing state-mutating request (fail-closed, 503)")
        return JSONResponse(
            status_code=503,
            content={"error": "Web UI authentication not configured: set the SOC_WEBUI_TOKEN environment variable"},
        )
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return JSONResponse(status_code=401, content={"error": "Missing Authorization: Bearer <token> header"})
    provided_token = auth_header[len("Bearer "):]
    if not hmac.compare_digest(provided_token, token):
        return JSONResponse(status_code=401, content={"error": "Invalid bearer token"})
    return None


app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Initialize OpenRouter client
openrouter_client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.getenv("OPENROUTER_API_KEY"),
)

SYSTEM_PROMPT = "You are an expert SOC/SIEM pipeline developer. Provide concise, actionable Python code or architectural advice."

@app.get("/", response_class=HTMLResponse)
async def get_home():
    try:
        return FileResponse(BASE_DIR / "tools" / "web_ui" / "index.html")
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": "Failed to serve dashboard", "details": str(e)})

@app.get("/api/status")
async def get_status():
    current_task = "Idle"
    task_file = BASE_DIR / ".current_task"
    if task_file.exists():
        current_task = task_file.read_text().strip()
    
    skip_count = 0
    skip_file = BASE_DIR / "skip_list.txt"
    if skip_file.exists():
        skip_count = sum(1 for line in skip_file.read_text().splitlines() if line.strip())
        
    paused_file = BASE_DIR / ".swarm_paused"
    is_paused = paused_file.exists()
        
    return {"current_task": current_task, "skipped_files": skip_count, "paused": is_paused}

@app.post("/api/pause")
async def toggle_pause(request: Request):
    auth_error = _check_auth(request)
    if auth_error is not None:
        return auth_error
    paused_file = BASE_DIR / ".swarm_paused"
    if paused_file.exists():
        paused_file.unlink()
        return {"paused": False}
    else:
        paused_file.touch()
        return {"paused": True}

@app.get("/api/backlog")
async def get_backlog():
    backlog_file = BASE_DIR / "overnight" / "architectural_backlog.json"
    if backlog_file.exists():
        try:
            return json.loads(backlog_file.read_text())
        except json.JSONDecodeError:
            return []
    return []

@app.post("/api/backlog")
async def add_backlog(request: Request):
    auth_error = _check_auth(request)
    if auth_error is not None:
        return auth_error
    data = await request.json()
    backlog_file = BASE_DIR / "overnight" / "architectural_backlog.json"
    items = []
    if backlog_file.exists():
        try:
            items = json.loads(backlog_file.read_text())
        except json.JSONDecodeError:
            items = []
    items.append({"file": data.get("file", "unknown.py"), "task": data.get("task", "No description"), "priority": "high"})
    backlog_file.write_text(json.dumps(items, indent=4))
    return {"status": "success"}

@app.delete("/api/backlog")
async def remove_backlog(request: Request):
    auth_error = _check_auth(request)
    if auth_error is not None:
        return auth_error
    file_to_remove = request.query_params.get("file")
    backlog_file = BASE_DIR / "overnight" / "architectural_backlog.json"
    if file_to_remove and backlog_file.exists():
        try:
            data = json.loads(backlog_file.read_text())
            data = [item for item in data if item.get("file") != file_to_remove]
            backlog_file.write_text(json.dumps(data, indent=4))
            return data
        except json.JSONDecodeError:
            return []
    return []

@app.get("/api/logs")
async def get_logs(lines: int = 50):
    """Return last N lines of swarm log efficiently."""
    import collections
    log_file = BASE_DIR / "overnight" / "continuous_supervisor.log"
    if not log_file.exists():
        # Fallback to dashboard log if swarm log missing
        log_file = BASE_DIR / "tools" / "web_ui" / "dashboard.log"
    if log_file.exists():
        try:
            with open(log_file, 'r') as f:
                tail_lines = list(collections.deque(f, maxlen=min(lines, 200)))
            return {"logs": [l.rstrip(chr(10)) for l in tail_lines]}
        except Exception as e:
            return {"logs": [], "error": str(e)}
    return {"logs": []}

@app.get("/api/logs/download")
async def download_logs(request: Request):
    auth_error = _check_auth(request)
    if auth_error is not None:
        return auth_error
    # Log download may expose sensitive operational data; it is protected by
    # the same bearer-token check as the write routes.
    log_file = BASE_DIR / "logs" / "swarm_systemd.log"
    if log_file.exists():
        return FileResponse(log_file, filename='swarm_systemd.log')
    return JSONResponse(status_code=404, content={'detail': 'Log file not found'})

@app.get("/api/usage")
async def get_usage():
    usage_file = BASE_DIR / "overnight" / "openrouter_usage.json"
    api_key = os.getenv("OPENROUTER_API_KEY")
    now = time.time()
    
    # Try to read existing cache
    cached_data = {}
    if usage_file.exists():
        try:
            cached_data = json.loads(usage_file.read_text())
        except json.JSONDecodeError as e:
            log.warning("suppressed exception: %s", e)

    # Check if cache is fresh (< 24 hours)
    if cached_data and "last_updated" in cached_data:
        if now - cached_data["last_updated"] < 86400:
            return cached_data

    # Cache is stale or missing - fetch from OpenRouter API
    total_credits = 0.0
    if api_key:
        try:
            req = urllib.request.Request(
                "https://openrouter.ai/api/v1/credits",
                headers={"Authorization": f"Bearer {api_key}"}
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode())
                # OpenRouter returns credits in a specific format
                total_credits = data.get("data", {}).get("total_credits", 0.0)
        except Exception as e:
            print(f"Failed to fetch OpenRouter credits: {e}")
            # Fall back to cached total_credits if available
            total_credits = cached_data.get("total_credits", 0.0)

    # Preserve local_calls from cache (or backward compat with "used")
    local_calls = cached_data.get("local_calls", cached_data.get("used", 0))

    # Build new cache data
    new_data = {
        "total_credits": total_credits,
        "local_calls": local_calls,
        "last_updated": now
    }
    
    # Save to file
    usage_file.write_text(json.dumps(new_data, indent=4))
    return new_data

@app.post("/api/chat")
async def chat(request: Request):
    auth_error = _check_auth(request)
    if auth_error is not None:
        return auth_error
    data = await request.json()
    message = data.get("message", "")
    file_path = data.get("file_path")

    # If file_path provided, sanitize and read file contents
    if file_path:
        if ".." in file_path:
            return {"reply": "Error: Directory traversal attempt detected."}
        try:
            requested_path = (BASE_DIR / file_path).resolve()
            if not requested_path.is_relative_to(BASE_DIR):
                return {"reply": "Error: File path must be within the project directory."}
            if requested_path.exists() and requested_path.is_file():
                file_contents = requested_path.read_text(encoding="utf-8")
                message = f"Here is the content of {file_path}:\n\n{file_contents}\n\nUser Question: {message}"
            else:
                return {"reply": f"Error: File not found at {file_path}"}
        except Exception as e:
            return {"reply": f"Error reading file: {str(e)}"}

    try:
        completion = openrouter_client.chat.completions.create(
            model="nvidia/nemotron-3-ultra-550b-a55b:free",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": message},
            ],
            temperature=0.3,
            max_tokens=2048,
        )
        if completion.choices and len(completion.choices) > 0:
            reply = completion.choices[0].message.content

            # Increment local_calls on successful completion
            usage_file = BASE_DIR / "overnight" / "openrouter_usage.json"
            try:
                usage_data = json.loads(usage_file.read_text()) if usage_file.exists() else {"local_calls": 0, "total_credits": 0.0, "last_updated": 0}
                usage_data["local_calls"] = usage_data.get("local_calls", 0) + 1
                usage_file.write_text(json.dumps(usage_data, indent=4))
            except Exception as e:
                print(f'Error in server: {e}')  # Fail silently on usage tracking so chat still works

        else:
            reply = "AI provider is currently overloaded. Please try again in a moment."
    except Exception as e:
        reply = f"Error calling OpenRouter: {str(e)}"

    return {"reply": reply}

@app.get("/stream/logs")
async def stream_logs():
    async def event_generator():
        yield "data: 🟢 Connected to live log stream...\n\n"
        log_file = BASE_DIR / "logs" / "swarm_systemd.log"
        if log_file.exists():
            with open(log_file, "r") as f:
                lines = f.readlines()
                for line in lines[-30:]:
                    yield f"data: {line}\n\n"
                while True:
                    line = f.readline()
                    if not line:
                        await asyncio.sleep(0.5)
                        continue
                    yield f"data: {line}\n\n"
        else:
            yield "data: ⚠️ Log file not found yet. Waiting for swarm...\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(event_generator(), media_type="text/event-stream")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
# ============================================================================
# UNIFIED STATUS API - Real-time system telemetry
# ============================================================================

import os
import json
import subprocess
import urllib.request
from pathlib import Path
from datetime import datetime

try:
    import redis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False

def get_system_status():
    """Returns a comprehensive, real-time snapshot of the autopilot system."""
    
    ROOT = Path(__file__).parent.parent if 'tools' in str(Path(__file__)) else Path(__file__).parent
    
    status = {
        "timestamp": datetime.now().isoformat(),
        "queues": {},
        "workers": {},
        "api_budget": {},
        "backlog": {},
        "processes": {}
    }

    # 1. REDIS QUEUE STATUS
    if REDIS_AVAILABLE:
        try:
            redis_client = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
            redis_client.ping()
            
            status["queues"] = {
                "swarm_backlog": redis_client.llen("soc_autopilot:swarm:backlog") or 0,
                "pi_patches": redis_client.llen("soc_autopilot:pi_patches") or 0,
                "tdd_eval": redis_client.llen("soc_autopilot:tdd_eval_queue") or 0,
                "edge_review": redis_client.llen("soc_autopilot:edge_review") or 0
            }
            status["queues"]["status"] = "online"
        except Exception as e:
            status["queues"] = {"status": "offline", "error": str(e)}
    else:
        status["queues"] = {"status": "unavailable", "error": "redis module not installed"}

    # 2. WORKER STATUS (Laptop, Pi, Phone)
    workers = {}
    
    # Laptop (Local Ollama)
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/ps", method="GET")
        with urllib.request.urlopen(req, timeout=2) as resp:
            data = json.load(resp)
            models = data.get("models", [])
            workers["laptop_qwen7b"] = {
                "status": "online",
                "loaded_models": [f"{m['name']} ({m.get('size', 0)//(1024*1024)}MB)" for m in models],
                "active": len(models) > 0
            }
    except Exception as e:
        workers["laptop_qwen7b"] = {"status": "offline", "loaded_models": [], "active": False, "error": str(e)}

    # Raspberry Pi (Remote Ollama)
    try:
        req = urllib.request.Request("http://192.168.1.31:11434/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2) as resp:
            data = json.load(resp)
            workers["raspberry_pi"] = {
                "status": "online",
                "available_models": [m["name"] for m in data.get("models", [])]
            }
    except Exception as e:
        workers["raspberry_pi"] = {"status": "offline", "available_models": [], "error": str(e)}

    # Phone Worker (Placeholder)
    workers["phone_worker"] = {
        "status": "not_configured",
        "note": "Add MQTT/HTTP health check here"
    }
    
    status["workers"] = workers

    # 3. PROCESS STATUS
    try:
        result = subprocess.run(
            ["pgrep", "-f", "continuous_supervisor"],
            capture_output=True, text=True, timeout=2
        )
        status["processes"]["supervisor"] = "running" if result.returncode == 0 else "stopped"
    except:
        status["processes"]["supervisor"] = "unknown"
    
    try:
        result = subprocess.run(
            ["pgrep", "-f", "self_improver"],
            capture_output=True, text=True, timeout=2
        )
        status["processes"]["self_improver"] = "running" if result.returncode == 0 else "stopped"
    except:
        status["processes"]["self_improver"] = "unknown"
    
    try:
        result = subprocess.run(
            ["pgrep", "-f", "pi_generator"],
            capture_output=True, text=True, timeout=2
        )
        status["processes"]["pi_generator"] = "running" if result.returncode == 0 else "stopped"
    except:
        status["processes"]["pi_generator"] = "unknown"

    # 4. API BUDGET (From OpenRouter quota file)
    quota_file = ROOT / "overnight" / "openrouter_quota.json"
    if quota_file.exists():
        try:
            with open(quota_file) as f:
                quota = json.load(f)
                used = quota.get("day_count", 0)
                status["api_budget"] = {
                    "provider": "OpenRouter",
                    "used_24h": used,
                    "limit_24h": 500,
                    "percentage": round((used / 500) * 100, 1),
                    "status": "paused" if used >= 500 else "active"
                }
        except Exception as e:
            status["api_budget"] = {"error": f"Could not parse quota file: {str(e)}"}
    else:
        status["api_budget"] = {"status": "unknown", "note": "Quota file not found"}

    # 5. BACKLOG METRICS
    backlog_file = ROOT / "overnight" / "fix_backlog.json"
    deadletter_file = ROOT / "overnight" / "fix_backlog_deadletter.json"
    
    try:
        with open(backlog_file) as f:
            data = json.load(f)
            status["backlog"]["pending"] = len(data) if isinstance(data, list) else 0
    except Exception:
        status["backlog"]["pending"] = 0
        
    try:
        with open(deadletter_file) as f:
            data = json.load(f)
            status["backlog"]["dead_lettered"] = len(data) if isinstance(data, list) else 0
    except Exception:
        status["backlog"]["dead_lettered"] = 0

    # 6. RECENT COMMITS (Last 10)
    try:
        result = subprocess.run(
            ["git", "log", "--oneline", "-10"],
            capture_output=True, text=True, timeout=2, cwd=ROOT
        )
        status["recent_commits"] = result.stdout.strip().split('\n') if result.returncode == 0 else []
    except:
        status["recent_commits"] = []

    return status

# ============================================================================
# FASTAPI/FLASK ROUTE EXAMPLES (Uncomment based on your framework)
# ============================================================================

# For FastAPI:
# from fastapi import FastAPI
# app = FastAPI()
# 
# 
@app.get("/api/live-activity")
async def live_activity():
    """Real-time swarm activity feed for dashboard."""
    import sqlite3
    from pathlib import Path
    activities = []
    db_path = Path(__file__).resolve().parent / "dashboard_memory.db"
    try:
        conn = sqlite3.connect(db_path)  # noqa: blocking-init
        rows = conn.execute(
            "SELECT symptom, root_cause, verified FROM fix_patterns ORDER BY rowid DESC LIMIT 10"
        ).fetchall()
        for r in rows:
            activities.append({"event": r[0], "detail": r[1], "verified": bool(r[2])})
        conn.close()
    except Exception as e:
        activities = [{"event": "memory_db_error", "detail": str(e), "verified": False}]
    return {"activities": activities}


@app.get("/api/settings")
async def get_settings():
    """Load current worker settings for dashboard."""
    import os
    return {
        "fixes_per_pass": int(os.environ.get("FIXES_PER_PASS", "3")),
        "max_retries": int(os.environ.get("MAX_RETRIES", "5")),
        "primary_worker": os.environ.get("PRIMARY_WORKER", "aider"),
        "local_model": os.environ.get("LOCAL_MODEL", "qwen2.5-coder:7b"),
    }


@app.post("/api/settings")
async def save_settings(request: Request, body: dict = None):
    """Save worker settings from dashboard (env-only, no persistence yet)."""
    auth_error = _check_auth(request)
    if auth_error is not None:
        return auth_error
    # Stub: log the attempt but don't persist until we have a settings store
    print(f"⚙️ Settings update requested: {body}")
    return {"status": "acknowledged", "note": "Runtime-only; restart required"}


if __name__ == "__main__":
    # Test the API
    print(json.dumps(get_system_status(), indent=2))


@app.get("/api/live-activity")
async def live_activity():
    """Real-time swarm activity feed for dashboard."""
    import sqlite3
    from pathlib import Path
    activities = []
    db_path = Path(__file__).resolve().parent / "dashboard_memory.db"
    try:
        conn = sqlite3.connect(db_path)  # noqa: blocking-init
        rows = conn.execute(
            "SELECT symptom, root_cause, verified FROM fix_patterns ORDER BY rowid DESC LIMIT 10"
        ).fetchall()
        for r in rows:
            activities.append({"event": r[0], "detail": r[1], "verified": bool(r[2])})
        conn.close()
    except Exception as e:
        activities = [{"event": "memory_db_error", "detail": str(e), "verified": False}]
    return {"activities": activities}


@app.get("/api/settings")
async def get_settings():
    """Load current worker settings for dashboard."""
    import os
    return {
        "fixes_per_pass": int(os.environ.get("FIXES_PER_PASS", "3")),
        "max_retries": int(os.environ.get("MAX_RETRIES", "5")),
        "primary_worker": os.environ.get("PRIMARY_WORKER", "aider"),
        "local_model": os.environ.get("LOCAL_MODEL", "qwen2.5-coder:7b"),
    }


@app.post("/api/settings")
async def save_settings(request: dict = None):
    """Save worker settings from dashboard (env-only, no persistence yet)."""
    # Stub: log the attempt but don't persist until we have a settings store
    print(f"⚙️ Settings update requested: {request}")
    return {"status": "acknowledged", "note": "Runtime-only; restart required"}


@app.get("/api/system-status")
def system_status_endpoint():
    return get_system_status()
