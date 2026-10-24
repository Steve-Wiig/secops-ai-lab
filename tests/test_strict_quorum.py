import pytest
from unittest.mock import MagicMock, patch
from engine.strict_quorum import enforce_quorum, QuorumViolation

def _vote(wid, decision="approve", c_hash="h1"):
    v = MagicMock(); v.worker_id = wid; v.decision = decision; v.candidate_hash = c_hash
    return v

def _candidate(gen_id="gen1", diff_hash="h1"):
    c = MagicMock(); c.generator_worker_id = gen_id; c.diff_sha256 = diff_hash
    return c

def test_success():
    with patch('engine.strict_quorum.VoteValidator') as MV:
        MV.return_value.validate.return_value = True
        assert enforce_quorum(_candidate(), [_vote("w1"), _vote("w2"), _vote("w3")]) is True

def test_wrong_count():
    with pytest.raises(QuorumViolation, match="Expected 3 votes"):
        enforce_quorum(_candidate(), [_vote("w1"), _vote("w2")])

def test_not_independent():
    with pytest.raises(QuorumViolation, match="Workers not independent"):
        enforce_quorum(_candidate(), [_vote("w1"), _vote("w1"), _vote("w2")])

def test_self_voting():
    with pytest.raises(QuorumViolation, match="Self-approval is forbidden"):
        enforce_quorum(_candidate(gen_id="w1"), [_vote("w1"), _vote("w2"), _vote("w3")])

def test_hash_mismatch():
    with pytest.raises(QuorumViolation, match="does not match candidate hash"):
        enforce_quorum(_candidate(diff_hash="h1"), [_vote("w1", c_hash="wrong"), _vote("w2"), _vote("w3")])

def test_insufficient_approvals():
    with patch('engine.strict_quorum.VoteValidator') as MV:
        MV.return_value.validate.return_value = True
        with pytest.raises(QuorumViolation, match="Insufficient approvals"):
            enforce_quorum(_candidate(), [_vote("w1", "approve"), _vote("w2", "reject"), _vote("w3", "reject")])
