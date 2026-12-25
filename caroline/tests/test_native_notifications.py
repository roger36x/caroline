"""The native notification bridge has fixed content and cannot become a web capability."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_notification_bridge_is_main_frame_local_and_fixed_kind_only():
    source = (ROOT / 'desktop/native/main.swift').read_text(encoding='utf-8')
    block = source[source.index('if message.name == "desktopNotification"'):
                   source.index('if message.name == "approvalControl"')]
    assert 'message.frameInfo.isMainFrame' in block
    assert 'message.webView === web' in block
    assert 'origin.protocol == "http"' in block
    assert 'origin.host == "127.0.0.1"' in block
    assert 'origin.port == PORT' in block
    delivery = source[source.index('private func deliverDesktopNotification'):
                      source.index('// ---- 内置浏览器')]
    for kind in ('update_succeeded', 'update_failed'):
        assert kind in delivery
    # Update notices take nothing from the page. A session notice takes only the session name.
    update = source[source.index('private func deliverDesktopNotification'):
                    source.index('private func deliverSessionNotification')]
    assert 'title' not in update.split('{', 1)[0] and 'body["body"]' not in block
    assert 'notificationHistoryKey' in delivery and 'pendingNotificationIDs' in delivery
    assert 'guard granted else {' in delivery
    assert delivery.index('pendingNotificationIDs.remove(eventID)', delivery.index('center.add(request)')) > delivery.index('center.add(request)')


def test_session_notice_has_fixed_text_and_stays_quiet_in_front():
    source = (ROOT / 'desktop/native/main.swift').read_text(encoding='utf-8')
    block = source[source.index('private func deliverSessionNotification'):
                   source.index('// ---- 内置浏览器')]
    for kind in ('turn_completed', 'turn_failed', 'needs_confirmation'):
        assert kind in block
    assert 'content.body = english ? message.1 : message.0' in block
    assert '.controlCharacters' in block and '.prefix(80)' in block
    assert block.index('requestAuthorization') < block.index('guard granted, !NSApp.isActive')
    assert '__openNotifiedSession' in block and 'jsEsc(sessionID)' in block
    # Without this policy WebKit suspends the page seconds after the window is hidden.
    main = source[source.index('let cfg = hardenedConfig()'):source.index('web = WKWebView(frame: frame')]
    assert 'inactiveSchedulingPolicy = .none' in main and '__carolineTurnNotify=1' in main


def test_native_build_links_user_notifications_framework():
    launcher = (ROOT / 'caroline/bin/caroline').read_text(encoding='utf-8')
    assert '-framework UserNotifications' in launcher


def test_frontend_uses_stable_completion_identity_not_message_content():
    source = (ROOT / 'frontend/app-settings-sections.js').read_text(encoding='utf-8')
    assert '`update:${st.completion_id}:${st.completion_outcome}`' in source
    assert 'desktopNotification.postMessage' in source
