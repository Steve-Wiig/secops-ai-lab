import difflib, subprocess, sys

files = [
    "tests/test_hash_chain_cursor_leak.py",
    "tests/test_hash_chain_crash_simulation.py",
    "tests/test_embeddings.py",
    "tests/test_development_worker_e2e.py",
    "tests/pipeline/test_broker_rate_limit_load.py",
]

compile_results = {}
for f in files:
    r = subprocess.run([sys.executable, "-m", "py_compile", f], capture_output=True, text=True)
    compile_results[f] = (r.returncode, r.stdout, r.stderr)

lines = []
lines.append("REMEDIATION_LOG_PASS19")
lines.append("====================")
lines.append("Objective: Fix sys.modules module-stub pollution in tests by making stubs conditional")
lines.append("on try/except ImportError (stub installed ONLY when the real module is unavailable).")
lines.append("")
lines.append("FILES EDITED (5):")
for f in files:
    lines.append("  - " + f)
lines.append("")
lines.append("FILE NOT TOUCHED: tests/pipeline/test_aider_budget_shim.py (litellm stub already cleans up properly)")
lines.append("")
lines.append("=" * 60)
lines.append("PY_COMPILE RESULTS")
lines.append("=" * 60)
all_pass = True
for f in files:
    rc, out, err = compile_results[f]
    status = "PASS" if rc == 0 else "FAIL"
    if rc != 0:
        all_pass = False
    lines.append(f + ": rc=" + str(rc) + " " + status)
    if out:
        lines.append("  stdout: " + out.strip())
    if err:
        lines.append("  stderr: " + err.strip())
lines.append("")
lines.append("ALL py_compile PASS: " + str(all_pass))
lines.append("")
lines.append("=" * 60)
lines.append("DIFFS (.bak -> edited)")
lines.append("=" * 60)
for f in files:
    with open(f + ".bak") as fh:
        orig = fh.readlines()
    with open(f) as fh:
        new = fh.readlines()
    diff = list(difflib.unified_diff(orig, new, fromfile=f + ".bak", tofile=f, lineterm=""))
    lines.append("--- diff for " + f + " ---")
    if diff:
        lines.extend(diff)
    else:
        lines.append("(no changes)")
    lines.append("")
lines.append("=" * 60)
lines.append("NOTES")
lines.append("=" * 60)
lines.append("- test_hash_chain_cursor_leak.py: psycopg2/extensions/extras stubs (MagicMock) now conditional.")
lines.append("- test_hash_chain_crash_simulation.py: psycopg2/extensions/extras stubs (SimpleNamespace + _MockExtras) now conditional.")
lines.append("  NOTE: The crash-simulation stub shape was intentionally NOT changed to MagicMock because")
lines.append("  insert_chain_links() calls the module-global execute_values() imported from psycopg2.extras,")
lines.append("  and this test relies on _MockExtras.execute_values to actually insert rows into its SQLite")
lines.append("  adapter. A plain MagicMock would silence those inserts and break chain-count assertions.")
lines.append("  The two psycopg2 files therefore retain different stub shapes; each is now conditional so")
lines.append("  no stub is installed when psycopg2 is genuinely present (no session poisoning).")
lines.append("- test_embeddings.py: sentence_transformers stub (MagicMock) now conditional.")
lines.append("- test_development_worker_e2e.py: fcntl stub tightened from `if not in sys.modules`")
lines.append("  to try/except ImportError; stub now SimpleNamespace(flock=lambda...) with a callable flock.")
lines.append("- tests/pipeline/test_broker_rate_limit_load.py: fcntl stub now conditional; flock noop preserved.")
lines.append("")
with open("REMEDIATION_LOG_PASS19.txt", "w") as fh:
    fh.write("\n".join(lines) + "\n")
print("WROTE REMEDIATION_LOG_PASS19.txt; all_pass=" + str(all_pass))
