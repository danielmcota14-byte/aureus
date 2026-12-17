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


class _Alive:
    pid = 999999

    def poll(self):
        return None


def _env(monkeypatch, binaries=True):
    _reports(monkeypatch)
    monkeypatch.setattr(golem_wasm, '_binary', lambda name: f'/x/{name}' if binaries else None)
    monkeypatch.setattr(golem_wasm, '_run', lambda *a, **k: {'available': True, 'returncode': 0, 'stdout': '', 'stderr': ''})
    monkeypatch.setattr(golem_wasm, '_provider_process', lambda: None)
    monkeypatch.setattr(golem_wasm, '_INSTALL_PROCESS', _Alive())
    monkeypatch.setattr(golem_wasm, '_LAST_ERROR', None)


def test_open_installer_does_not_hide_installed_components(monkeypatch):
    _env(monkeypatch)
    assert golem_wasm.status()['state'] == 'ready'


def test_installing_only_while_binaries_are_missing(monkeypatch):
    _env(monkeypatch, binaries=False)
    assert golem_wasm.status()['state'] == 'installing'
    assert 'golemsp' in golem_wasm.start()['error']


def test_wallet_is_read_from_official_file(monkeypatch, tmp_path):
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path))
    (tmp_path / 'ya-provider').mkdir()
    address = '0x' + 'ab' * 20
    (tmp_path / 'ya-provider' / 'globals.json').write_text('{"account": "%s"}' % address)
    assert golem_wasm._wallet_from_settings() == address
