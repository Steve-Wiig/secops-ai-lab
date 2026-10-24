import pytest
from engine.worker_vote_contract import WorkerVote

def _make_vote(**kwargs):
    defaults = dict(
        proposal_id="p1", proposal_sha256="abc123", worker_id="w1",
        worker_class="c", worker_instance="i", timestamp="t",
        decision="approve", reason="r", evidence_hash="e"
    )
    defaults.update(kwargs)
    return WorkerVote(**defaults)

def test_creation_defaults():
    v = _make_vote()
    assert v.signature is None
    assert v.worker_software_version is None

def test_is_valid_for_candidate_true():
    assert _make_vote(proposal_sha256="abc").is_valid_for_candidate("abc") is True

def test_is_valid_for_candidate_false():
    assert _make_vote(proposal_sha256="abc").is_valid_for_candidate("xyz") is False
