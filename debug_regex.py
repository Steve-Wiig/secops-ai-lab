from engine.sanitization_common import SECRET_PATTERNS
import re
import sys
sys.path.insert(0, '.')

def _neutralize_capturing_groups(pattern):
    if "(" in pattern and "(?:" not in pattern:
        capturing_group_count = pattern.count("(") - pattern.count("(?:")
        return pattern.replace("(", "(?:", capturing_group_count)
    return pattern

_REGEX_PATTERN_SPECS = []
for _name, _info in SECRET_PATTERNS.items():
    _pattern = _info["pattern"]
    _flags = "i" if "(?i)" in _pattern else ""
    _REGEX_PATTERN_SPECS.append((_name, _pattern, _flags))

def _build_combined_regex_part(name, pattern, flags):
    normalized_pattern = _neutralize_capturing_groups(pattern)
    if normalized_pattern.startswith("(?i)"):
        normalized_pattern = normalized_pattern[4:]
    inline_flags = flags if flags else "-i"
    return f"(?{inline_flags}:(?P<{name}>{normalized_pattern}))"

parts = [_build_combined_regex_part(n, p, f) for n, p, f in _REGEX_PATTERN_SPECS]
combined = "|".join(parts)
print("Combined pattern length:", len(combined))
for i, part in enumerate(parts):
    print(f"Part {i}: {part[:120]}")
try:
    re.compile(combined)
    print("Compiles OK")
except re.PatternError as e:
    print(f"Error: {e}")
    pos = e.args[1] if len(e.args) > 1 else 0
    start = max(0, pos - 30)
    end = min(len(combined), pos + 30)
    print(f"Context: ...{combined[start:end]}...")
