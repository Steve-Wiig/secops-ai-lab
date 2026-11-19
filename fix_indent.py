with open('D:\\Secops-ai-lab\\secops-ai-lab\\engine\\slm_triage_worker.py', 'r') as f:
    lines = f.readlines()

# Find the range to re-indent: from "        while True:" to the blank line before "if __name__"
start_idx = None
end_idx = None
for i, line in enumerate(lines):
    if line.rstrip() == '        while True:':
        start_idx = i
    if start_idx is not None and line.rstrip() == 'if __name__ == "__main__":':
        end_idx = i - 1  # The line before "if __name__" (might be blank)
        break

if start_idx is None or end_idx is None:
    print(f"Could not find range: start={start_idx}, end={end_idx}")
else:
    # Re-indent lines from start_idx+1 to end_idx by 4 spaces
    # But skip the "        while True:" line itself (it's at 8 spaces, which is correct)
    # Actually, we need to indent the body of while, not the while itself
    for i in range(start_idx + 1, end_idx + 1):
        if lines[i].strip():  # non-empty line
            lines[i] = '    ' + lines[i]
    
    # Find where to insert the finally block - right before "if __name__"
    # Insert after the last conn.rollback() in the last except block
    finally_insert_idx = end_idx
    # Insert "    finally:\n        conn.close()\n" before the if __name__ line
    indent = '    '
    lines.insert(finally_insert_idx, f'{indent}finally:\n{indent}    conn.close()\n')
    
    with open('D:\\Secops-ai-lab\\secops-ai-lab\\engine\\slm_triage_worker.py', 'w') as f:
        f.writelines(lines)
    
    print(f'Re-indented lines {start_idx+1} to {end_idx} by 4 spaces')
    print(f'Inserted finally block at line {finally_insert_idx + 1}')
