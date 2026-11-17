"""Unit tests for _enforce_no_cot_or_markdown() in engine/consensus_gate.py."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.consensus_gate import _enforce_no_cot_or_markdown


class TestEnforceNoCoTOrMarkdownHappyPath:
    """Happy path: clean JSON output passes validation."""

    def test_valid_json_only(self):
        _enforce_no_cot_or_markdown('{"approve": true, "reason": "safe"}')

    def test_valid_json_with_whitespace(self):
        _enforce_no_cot_or_markdown('  {"approve": false}  ')

    def test_empty_string(self):
        _enforce_no_cot_or_markdown("")


class TestEnforceNoCoTOrMarkdownEdgeCases:
    """Edge cases: borderline inputs."""

    def test_json_with_no_trailing_newline(self):
        _enforce_no_cot_or_markdown('{"approve": true}')

    def test_just_braces(self):
        _enforce_no_cot_or_markdown('{}')


class TestEnforceNoCoTOrMarkdownErrorCases:
    """Error cases: CoT markers or Markdown fences must be rejected."""

    def test_markdown_code_fence(self):
        try:
            _enforce_no_cot_or_markdown('```json\n{"approve": true}\n```')
        except ValueError:
            return
        raise AssertionError("Expected ValueError for Markdown code fence")

    def test_cot_marker_thinking(self):
        try:
            _enforce_no_cot_or_markdown('{"approve": true} thinking about it')
        except ValueError:
            return
        raise AssertionError("Expected ValueError for 'thinking' CoT marker")

    def test_cot_marker_reasoning(self):
        try:
            _enforce_no_cot_or_markdown('{"approve": true} reasoning here')
        except ValueError:
            return
        raise AssertionError("Expected ValueError for 'reasoning' CoT marker")

    def test_cot_marker_let_me_think(self):
        try:
            _enforce_no_cot_or_markdown('let me think about this')
        except ValueError:
            return
        raise AssertionError("Expected ValueError for 'let me think' CoT marker")

    def test_cot_marker_step_by_step(self):
        try:
            _enforce_no_cot_or_markdown('step by step analysis')
        except ValueError:
            return
        raise AssertionError("Expected ValueError for 'step by step' CoT marker")

    def test_cot_marker_i_think(self):
        try:
            _enforce_no_cot_or_markdown('i think this is safe')
        except ValueError:
            return
        raise AssertionError("Expected ValueError for 'i think' CoT marker")

    def test_cot_marker_in_conclusion(self):
        try:
            _enforce_no_cot_or_markdown('in conclusion, this is safe')
        except ValueError:
            return
        raise AssertionError("Expected ValueError for 'in conclusion' CoT marker")

    def test_markdown_fence_in_middle(self):
        try:
            _enforce_no_cot_or_markdown('some text ```json\n{"approve": true}\n``` more text')
        except ValueError:
            return
        raise AssertionError("Expected ValueError for Markdown fence in middle of text")
