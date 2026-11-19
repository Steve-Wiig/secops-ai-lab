import subprocess, sys
result = subprocess.run(
    [sys.executable, '-m', 'pytest', 'tests/pipeline/test_aider_budget_shim.py::test_openrouter_requires_broker_reservation', '-v', '--tb=long'],
    capture_output=True, text=True, cwd=r'D:\Secops-ai-lab\secops-ai-lab'
)
output = result.stdout + result.stderr
with open('/tmp/pytest_detail.txt', 'w') as f:
    f.write(output)
print("Length:", len(output))
idx = output.find('FAILURES')
if idx >= 0:
    print(output[idx:idx+5000])
else:
    print(output[-5000:])
