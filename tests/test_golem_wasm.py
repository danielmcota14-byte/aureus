import golem_wasm


def test_runtime_gate_requires_wasmtime(monkeypatch):
    monkeypatch.setattr(golem_wasm, "_exeunit_report", lambda: {
        "available": True, "returncode": 0, "stdout": "Name: vm", "stderr": ""
    })
    ok, _, message = golem_wasm._runtime_gate()
    assert not ok
    assert "wasmtime" in message.lower()


def test_runtime_gate_blocks_vm(monkeypatch):
    monkeypatch.setattr(golem_wasm, "_exeunit_report", lambda: {
        "available": True, "returncode": 0,
        "stdout": "Name: wasmtime\nName: vm", "stderr": ""
    })
    ok, _, message = golem_wasm._runtime_gate()
    assert not ok
    assert "VM" in message


def test_runtime_gate_accepts_only_wasmtime(monkeypatch):
    monkeypatch.setattr(golem_wasm, "_exeunit_report", lambda: {
        "available": True, "returncode": 0, "stdout": "Name: wasmtime", "stderr": ""
    })
    ok, _, _ = golem_wasm._runtime_gate()
    assert ok
