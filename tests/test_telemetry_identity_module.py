from engine.telemetry_identity import event_identity, deduplicate_events

def test_inference_identity():
    e = {"event_type": "inference_attempt", "provider": "p1", "role": "user", "attempt_num": 1, "ts": "t1", "success": True}
    assert event_identity(e)[0] == "inference"

def test_pi_edge_identity():
    e = {"event_type": "pi_heartbeat", "node_id": "pi1", "event_id": "e1"}
    assert event_identity(e)[0] == "pi_edge"

def test_remediation_identity():
    e = {"remediation_id": "r1", "ts": "t1", "target_file": "f.py"}
    assert event_identity(e)[0] == "remediation"

def test_deduplicate_removes_dupes():
    events = [
        {"event_type": "inference_attempt", "provider": "p1", "attempt_num": 1, "ts": "t1"},
        {"event_type": "inference_attempt", "provider": "p1", "attempt_num": 1, "ts": "t1"},
        {"event_type": "inference_attempt", "provider": "p2", "attempt_num": 1, "ts": "t1"}
    ]
    assert len(deduplicate_events(events)) == 2

def test_deduplicate_empty():
    assert deduplicate_events([]) == []
