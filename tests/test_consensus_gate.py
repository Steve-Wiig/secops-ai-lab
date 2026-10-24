"""
Real unit tests for engine/consensus_gate.py
Tests the extract_json and get_consensus functions with correct API.
"""
import pytest
from unittest.mock import patch, MagicMock
from engine.consensus_gate import extract_json, get_consensus


class TestExtractJson:
    """Test extract_json() function."""

    def test_extract_json_with_valid_approve_json(self):
        text = 'Some reasoning... {"approve": true} more text'
        result = extract_json(text)
        assert result["approve"] is True

    def test_extract_json_with_valid_reject_json(self):
        text = 'Reasoning... {"approve": false, "reason": "bad code"}'
        result = extract_json(text)
        assert result["approve"] is False

    def test_extract_json_with_empty_text(self):
        result = extract_json("")
        assert result["approve"] is False
        assert "Empty response" in result["reason"]

    def test_extract_json_with_no_json(self):
        text = "Just plain text with no JSON"
        result = extract_json(text)
        assert result["approve"] is False
        assert "Failed to parse JSON" in result["reason"]

    def test_extract_json_with_malformed_json_returns_false(self):
        # Malformed JSON returns False, doesn't raise
        text = '{"approve": true, "reason": incomplete'
        result = extract_json(text)
        assert result["approve"] is False
        assert "Failed to parse JSON" in result["reason"]

    def test_extract_json_case_insensitive_pattern(self):
        # The regex pattern is case-insensitive for matching
        # But json.loads() preserves the original case of keys
        text = '{"APPROVE": true}'
        result = extract_json(text)
        # Check for either case since json.loads preserves key case
        assert result.get("approve") is True or result.get("APPROVE") is True


class TestGetConsensus:
    """Test get_consensus() function with mocked LLM calls."""

    @patch('overnight.llm_client.generate')
    @patch('overnight.llm_client._call_gemini')
    def test_get_consensus_returns_tuple(self, mock_gemini, mock_generate):
        mock_generate.return_value = '{"approve": true}'
        mock_gemini.return_value = '{"approve": true}'

        result = get_consensus("test proposal", {"model1": "key1", "model2": "key2"})

        assert isinstance(result, tuple)
        assert len(result) == 3
        assert isinstance(result[0], bool)

    @patch('overnight.llm_client.generate')
    @patch('overnight.llm_client._call_gemini')
    def test_get_consensus_approves_with_both_approvals(self, mock_gemini, mock_generate):
        mock_generate.return_value = '{"approve": true}'
        mock_gemini.return_value = '{"approve": true}'

        approved, vote1, vote2 = get_consensus("test proposal", {"model1": "key1", "model2": "key2"})

        assert approved is True
        assert vote1["approve"] is True
        assert vote2["approve"] is True

    @patch('overnight.llm_client.generate')
    @patch('overnight.llm_client._call_gemini')
    def test_get_consensus_rejects_with_one_rejection(self, mock_gemini, mock_generate):
        mock_generate.return_value = '{"approve": true}'
        mock_gemini.return_value = '{"approve": false}'

        approved, vote1, vote2 = get_consensus("test proposal", {"model1": "key1", "model2": "key2"})

        assert approved is False

    @patch('overnight.llm_client.generate')
    @patch('overnight.llm_client._call_gemini')
    def test_get_consensus_rejects_with_both_rejections(self, mock_gemini, mock_generate):
        mock_generate.return_value = '{"approve": false}'
        mock_gemini.return_value = '{"approve": false}'

        approved, vote1, vote2 = get_consensus("test proposal", {"model1": "key1", "model2": "key2"})

        assert approved is False

    def test_get_consensus_rejects_prohibited_characters(self):
        with pytest.raises(ValueError, match="prohibited characters"):
            get_consensus("test; proposal", {"model1": "key1", "model2": "key2"})
