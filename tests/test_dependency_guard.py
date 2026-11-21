"""Tests for tools/dependency_guard.py.

stdlib + pytest only. Cross-platform: no shell, no network, no pip.
"""
import sys
from pathlib import Path

# Ensure tools/ is importable whether pytest runs from the repo root or the
# tools/ directory is used as the script dir.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from dependency_guard import (  # noqa: E402
    check,
    find_new_dependencies,
    load_allowlist,
    main,
    normalize_requirement,
    parse_requirements_file,
    parse_requirements_text,
)

P0_PREFIX = "🚨 P0: Unapproved new dependency: "


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def test_normalize_strips_version_comment_extras():
    assert normalize_requirement("requests==2.31") == "requests"
    assert normalize_requirement("numpy>=1.26 # pinned for reproducibility") == "numpy"
    assert normalize_requirement("psycopg2-binary[extra1,extra2]==2.9") == "psycopg2-binary"
    assert normalize_requirement("PyYAML==6.0") == "pyyaml"
    assert normalize_requirement("sentence-transformers~=2.2") == "sentence-transformers"
    assert normalize_requirement("tenacity>8.0,<9.0") == "tenacity"
    assert normalize_requirement("# just a comment") is None
    assert normalize_requirement("    # indented comment") is None
    assert normalize_requirement("   ") is None
    assert normalize_requirement("") is None


def test_parse_text_ignores_blank_and_comments():
    text = "\n# comment line\n\nrequests==2.31\n   \n# another comment\nnumpy>=1.26\n"
    assert parse_requirements_text(text) == {"requests", "numpy"}


def test_find_new_detects_additions_only():
    current = {"a", "b", "c"}
    baseline = {"b", "c"}
    assert find_new_dependencies(current, baseline) == {"a"}

    # Removals are ignored.
    assert find_new_dependencies({"b"}, {"a", "b", "c"}) == set()

    # Unchanged packages are ignored.
    assert find_new_dependencies({"x"}, {"x"}) == set()


def test_allowlist_approves_listed_package(tmp_path):
    allowlist = tmp_path / "allowlist.txt"
    _write(allowlist, "# header comment\nrequests\nnumpy\n\n")
    assert load_allowlist(allowlist) == {"requests", "numpy"}

    assert load_allowlist(None) == set()
    assert load_allowlist(tmp_path / "does-not-exist.txt") == set()


def test_check_returns_only_unapproved_new(tmp_path):
    current = tmp_path / "requirements.txt"
    _write(current, "requests==2.31\nevil-pkg==1.0\nok-pkg==3.0\n")
    baseline_text = "requests==2.31\nok-pkg==2.0\n"
    allowlist = tmp_path / "allowlist.txt"
    _write(allowlist, "ok-pkg\n")

    issues = check(current, baseline_text, allowlist)
    assert issues == [
        f"{P0_PREFIX}evil-pkg (add to tools/dependency_allowlist.txt to approve)"
    ]


def test_check_clean_when_no_new_deps(tmp_path):
    current = tmp_path / "requirements.txt"
    _write(current, "requests==2.31\nnumpy==1.26\n")
    baseline_text = "requests==2.31\nnumpy==1.26\n"
    allowlist = tmp_path / "allowlist.txt"
    _write(allowlist, "requests\nnumpy\n")

    assert check(current, baseline_text, allowlist) == []


def test_main_exit_1_on_unapproved(tmp_path, capsys):
    current = tmp_path / "requirements.txt"
    _write(current, "requests==2.31\nbad-pkg==9.9\n")
    allowlist = tmp_path / "allowlist.txt"
    _write(allowlist, "requests\n")

    # nonexistent baseline ref -> git fails -> fail-closed, all deps treated as new.
    code = main(
        [
            "--current",
            str(current),
            "--baseline-ref",
            "nonexistent-ref",
            "--allowlist",
            str(allowlist),
        ]
    )
    assert code == 1
    out = capsys.readouterr().out
    assert f"{P0_PREFIX}bad-pkg" in out


def test_main_exit_0_when_clean(tmp_path):
    current = tmp_path / "requirements.txt"
    _write(current, "requests==2.31\nnumpy==1.26\n")
    allowlist = tmp_path / "allowlist.txt"
    _write(allowlist, "numpy\nrequests\n")

    code = main(
        [
            "--current",
            str(current),
            "--baseline-ref",
            "nonexistent-ref",
            "--allowlist",
            str(allowlist),
        ]
    )
    assert code == 0


def test_version_bump_same_name_passes(tmp_path):
    current = tmp_path / "requirements.txt"
    _write(current, "requests==3.0.0\n")
    baseline_text = "requests==2.31\n"
    allowlist = tmp_path / "allowlist.txt"
    _write(allowlist, "requests\n")

    assert check(current, baseline_text, allowlist) == []
    code = main(
        [
            "--current",
            str(current),
            "--baseline-ref",
            "nonexistent-ref",
            "--allowlist",
            str(allowlist),
        ]
    )
    assert code == 0
