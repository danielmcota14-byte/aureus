import golem_wasm


def _reports(monkeypatch, active='cookiescript-wasm'):
    monkeypatch.setattr(golem_wasm, '_exeunit_report', lambda: {
        'available': True, 'returncode': 0,
        'stdout': 'Available ExeUnits:\nName: wasmtime\nVersion: 0.1.0', 'stderr': ''
    })
    monkeypatch.setattr(golem_wasm, '_preset_report', lambda: {
        'list': {'available': True, 'returncode': 0,
                'stdout': 'Available Presets:\nName: cookiescript-wasm\nExeUnit: wasmtime\nName: vm-default\nExeUnit: vm'},
        'active': {'available': True, 'returncode': 0, 'stdout': active}
    })


def test_wasm_gate_accepts_active_wasmtime_preset(monkeypatch):
    _reports(monkeypatch)
    ok, report, message = golem_wasm._wasm_offer_gate()
    assert ok
    assert report['active_wasm_presets'] == ['cookiescript-wasm']
    assert 'Wasmtime' in message


def test_wasm_gate_rejects_when_only_vm_preset_is_active(monkeypatch):
    _reports(monkeypatch, active='vm-default')
    ok, _, message = golem_wasm._wasm_offer_gate()
    assert not ok
    assert 'preset Wasmtime ativo' in message


def test_wasm_gate_rejects_missing_exeunit(monkeypatch):
    monkeypatch.setattr(golem_wasm, '_exeunit_report', lambda: {
        'available': True, 'returncode': 0, 'stdout': 'Name: vm', 'stderr': ''
    })
    ok, _, message = golem_wasm._wasm_offer_gate()
    assert not ok
    assert 'Wasmtime' in message
