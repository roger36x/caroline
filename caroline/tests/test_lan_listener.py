"""The LAN listener follows DHCP changes only inside the startup network (synthetic topology)."""
import ipaddress
from pathlib import Path

import pytest
import lan_listener
import lan_settings as settings
import remote_auth

ROOT = Path(__file__).resolve().parents[2]
NET = '192.168.50.'


class FakeServer:
    def __init__(self, address):
        self.server_address = address
        self.closed = False

    def serve_forever(self):
        pass

    def shutdown(self):
        pass

    def server_close(self):
        self.closed = True


class Machine:
    """Which synthetic addresses this machine owns and which ones can be bound."""
    def __init__(self, owned, unbindable=()):
        self.owned, self.unbindable, self.bound = set(owned), set(unbindable), []

    def owns(self, ip):
        return str(ip) in self.owned

    def make(self, address):
        if address[0] not in self.owned or address[0] in self.unbindable:
            raise OSError(49, 'cannot assign requested address')
        server = FakeServer(address)
        self.bound.append(server)
        return server

    def candidates(self):
        return sorted(ip + '/24' for ip in self.owned), ''


def listener(machine, wanted=NET + '10/24', persist=None):
    seen, logs = [], []
    item = lan_listener.LanListener(
        ipaddress.IPv4Interface(wanted), 7865, machine.make,
        on_change=lambda l: seen.append((l.address, l.state())), log=logs.append,
        persist=persist, candidates=machine.candidates, owns_address=machine.owns)
    return item, seen, logs


def test_owned_address_binds_once_and_stays():
    machine = Machine({NET + '10'})
    item, seen, _ = listener(machine)
    item.start()
    assert item.address == NET + '10' and item.error == '' and seen[-1][0] == NET + '10'
    assert item.check() is False and len(machine.bound) == 1


def test_dhcp_change_in_same_network_moves_listener_and_persists():
    machine, moves = Machine({NET + '10'}), []
    item, seen, logs = listener(machine, persist=lambda old, new: moves.append((str(old), str(new))))
    item.start()
    machine.owned = {NET + '42', '10.9.0.5'}
    assert item.check() is True
    assert item.active_interface == NET + '42/24' and machine.bound[0].closed
    assert seen[-1] == (NET + '42', {'error': '', 'followed_from': NET + '10/24'})
    assert moves == [(NET + '10/24', NET + '42/24')]
    assert any('更新为 ' + NET + '42' in line for line in logs)


def test_stale_configured_address_follows_at_startup():
    machine = Machine({NET + '42'})
    item, _, _ = listener(machine)
    item.start()
    assert item.address == NET + '42' and item.followed_from == NET + '10/24'


def test_other_network_never_reopens_the_entry():
    machine = Machine({'10.9.0.5', '192.168.60.10'})
    item, seen, logs = listener(machine)
    item.start()
    assert item.address == '' and item.error == 'no_address' and machine.bound == []
    assert seen[-1] == ('', {'error': 'no_address', 'followed_from': ''})
    item.check()
    assert len([line for line in logs if '不属于本机' in line]) == 1   # No log spam per poll.


def test_lost_address_without_replacement_is_reported_then_recovers():
    machine = Machine({NET + '10'})
    item, _, _ = listener(machine)
    item.start()
    machine.owned = {'10.9.0.5'}
    assert item.check() is False and item.error == 'address_lost'
    machine.owned = {NET + '10'}
    assert item.check() is False   # The kept socket serves again; no rebind needed.
    assert item.address == NET + '10' and item.error == '' and len(machine.bound) == 1


def test_bind_failure_keeps_old_listener_and_reports():
    machine = Machine({NET + '10'})
    item, _, _ = listener(machine)
    item.start()
    machine.owned, machine.unbindable = {NET + '42'}, {NET + '42'}
    assert item.check() is False
    assert item.server is machine.bound[0] and item.error == 'bind_failed'


def test_close_stops_listener():
    machine = Machine({NET + '10'})
    item, _, _ = listener(machine)
    item.start()
    item.close()
    assert machine.bound[0].closed and item.check() is False


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'config_path', lambda: tmp_path / 'lan.json')
    monkeypatch.setattr(settings, '_require_local', lambda _: None)
    monkeypatch.setattr(settings, 'candidates', lambda: ([NET + '42/24'], ''))
    monkeypatch.delenv(remote_auth.BIND_ENV, raising=False)
    monkeypatch.setattr(remote_auth, 'bind_host', lambda: '127.0.0.1')


def test_follow_address_rewrites_only_matching_same_network_config(isolated):
    settings.save({'enabled': True, 'interface': NET + '10/24'}, 'new')
    token = settings.read_config()['token']
    assert settings.follow_address(NET + '10/24', '192.168.60.42/24') is False
    assert settings.follow_address(NET + '11/24', NET + '42/24') is False
    assert settings.follow_address(NET + '10/24', NET + '42/24') is True
    config = settings.read_config()
    assert config['interface'] == NET + '42/24' and config['token'] == token


def test_follow_address_never_touches_legacy_env(isolated, monkeypatch):
    monkeypatch.setenv(remote_auth.BIND_ENV, 'lan:' + NET + '10/24')
    assert settings.follow_address(NET + '10/24', NET + '42/24') is False
    assert not settings.config_path().exists()


def test_status_reports_follow_and_failure(isolated, monkeypatch):
    monkeypatch.setenv(remote_auth.BIND_ENV, 'lan:' + NET + '10/24')
    followed = settings.status(NET + '42/24', {'error': '', 'followed_from': NET + '10/24'})
    assert followed['followed_from'] == NET + '10/24' and followed['restart_required'] is False
    failed = settings.status('', {'error': 'no_address', 'followed_from': ''})
    assert failed['listen_failed'] and failed['listen_error'] == 'no_address'
    assert failed['candidates'] == [NET + '42/24']
    # Without listener facts (old callers), nothing is claimed about failure.
    assert settings.status('')['listen_failed'] is False


def test_settings_page_offers_current_addresses_and_follow_notice():
    source = (ROOT / 'frontend/app-settings-core.js').read_text(encoding='utf-8')
    assert "const failed = config.listen_failed && !config.active_missing" in source
    assert "const offers = failed || config.active_missing" in source
    assert "use.onclick = () => { enabled.checked = true; address.value = value; save.onclick(); };" in source
    assert "config.followed_from && config.active_interface" in source
    english = (ROOT / 'frontend/app-i18n-en.js').read_text(encoding='utf-8')
    for key in ('改用 {address}', '可把 CAROLINE_REMOTE_BIND 改为 lan:{address} 后重启 Caroline。',
                '本机地址已变化，局域网入口已从 {from} 自动改用 {address}，二维码已更新。',
                '{address} 已不是本机地址，同一网段内也没有本机地址，局域网入口未开放。',
                '局域网入口未能在 {address} 上开始监听，请查看后端日志。',
                '局域网入口未能开始监听，暂时无法生成二维码。请按下方提示处理。'):
        assert '"' + key + '"' in english
