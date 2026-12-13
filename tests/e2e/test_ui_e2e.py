"""Driving the real interface in a real browser.

Everything here is located by data-testid, so a restyle does not break the
suite and a rename shows up as a failure rather than a silent no-op.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect


def select_mailbox(page, address: str):
    """Click a mailbox and wait for its list to finish loading.

    The header updates immediately but the messages arrive over HTTP, so
    without waiting for the list to settle a count() can run against a
    spinner and see nothing.
    """
    page.click(f'[data-testid="mailbox"][data-address="{address}"]')
    expect(page.locator('[data-testid="list-subtitle"]')).to_have_text(address)
    page.wait_for_function(
        """() => {
            const list = document.querySelector('[data-testid="message-list"]');
            if (!list) return false;
            return list.querySelector('[data-testid="message-row"]')
                || list.querySelector('[data-testid="empty-mailbox"]');
        }""",
        timeout=15_000,
    )


def open_message(page, contains: str):
    row = page.locator('[data-testid="message-row"]', has_text=contains).first
    row.click()
    expect(page.locator('[data-testid="message-headline"]')).to_be_visible()
    return row


# ---------------------------------------------------------------- shell


def test_the_app_loads_with_its_identity(ui):
    expect(ui).to_have_title("tahidromos")
    logo = ui.locator('[data-testid="brand-logo"]')
    expect(logo).to_be_visible()
    assert ui.evaluate(
        '() => { const i = document.querySelector(\'[data-testid="brand-logo"]\');'
        ' return i.complete && i.naturalWidth > 0; }'), "the logo did not load"

    for panel in ("sidebar", "message-pane", "reader"):
        expect(ui.locator(f'[data-testid="{panel}"]')).to_be_visible()


def test_the_counters_agree_with_the_api(ui, api):
    overview = api.get("/overview").json()
    expect(ui.locator('[data-testid="stat-unread-value"]')).to_have_text(str(overview["unread"]))
    expect(ui.locator('[data-testid="stat-total-value"]')).to_have_text(str(overview["total"]))

    mailboxes = sum(len(app["mailboxes"]) for app in overview["apps"])
    expect(ui.locator('[data-testid="stat-mailboxes-value"]')).to_have_text(str(mailboxes))
    expect(ui.locator('[data-testid="mailbox"]')).to_have_count(mailboxes)


def test_apps_group_their_mailboxes(ui, api):
    for app in api.get("/overview").json()["apps"]:
        group = ui.locator(f'[data-testid="app-group"][data-app="{app["name"]}"]')
        expect(group).to_have_count(1)
        expect(group.locator('[data-testid="app-domain"]')).to_have_text(f'@{app["domain"]}')
        expect(group.locator('[data-testid="mailbox"]')).to_have_count(len(app["mailboxes"]))


def test_an_app_group_collapses_and_remembers(ui):
    group = ui.locator('[data-testid="app-group"]').first
    header = group.locator('[data-testid="app-header"]')

    header.click()
    expect(group).to_have_class(re.compile(r"collapsed"))

    ui.reload(wait_until="networkidle")
    reopened = ui.locator('[data-testid="app-group"]').first
    expect(reopened).to_have_class(re.compile(r"collapsed"))

    reopened.locator('[data-testid="app-header"]').click()
    expect(reopened).not_to_have_class(re.compile(r"collapsed"))


def test_the_theme_toggles_and_persists(ui):
    start = ui.evaluate("() => document.documentElement.dataset.theme")
    ui.click('[data-testid="theme-toggle"]')
    flipped = ui.evaluate("() => document.documentElement.dataset.theme")
    assert flipped != start

    ui.reload(wait_until="networkidle")
    assert ui.evaluate("() => document.documentElement.dataset.theme") == flipped

    ui.click('[data-testid="theme-toggle"]')
    assert ui.evaluate("() => document.documentElement.dataset.theme") == start


# ---------------------------------------------------------------- reading


def test_opening_a_message_shows_its_headers(ui, api):
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")

    expect(ui.locator('[data-testid="meta-from"]')).to_contain_text("@")
    expect(ui.locator('[data-testid="meta-to"]')).to_contain_text("alice@tahidromos.test")
    expect(ui.locator('[data-testid="meta-message-id"]')).to_contain_text("@")
    expect(ui.locator('[data-testid="meta-date"]')).not_to_be_empty()


def test_reading_does_not_mark_a_message_read(ui, api):
    """Browsing must not perturb a test waiting on an unread count."""
    before = api.get("/overview").json()["unread"]
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    ui.wait_for_timeout(600)
    assert api.get("/overview").json()["unread"] == before


def test_marking_read_moves_the_badge(ui, api, unique):
    api.post("/send", {"from": "alice", "to": "dave",
                       "subject": f"badge {unique}", "text": "x"})
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "dave@tahidromos.test")

    badge = ui.locator('[data-testid="mailbox"][data-address="dave@tahidromos.test"]'
                       ' [data-testid="mailbox-badge"]')
    before = int(badge.get_attribute("data-unread"))

    open_message(ui, f"badge {unique}")
    ui.click('[data-testid="seen-toggle"]')
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Marked read")
    expect(badge).to_have_attribute("data-unread", str(before - 1))


def test_the_body_can_be_read_three_ways(ui):
    """An HTML email opens RENDERED — that is what it is for; text and raw are a click away."""
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")

    expect(ui.locator('[data-testid="view-html"]')).to_have_class(re.compile(r"\bon\b"))
    expect(ui.locator('[data-testid="preview-frame"]')).to_be_visible()

    ui.click('[data-testid="view-text"]')
    expect(ui.locator('[data-testid="message-body"]')).to_contain_text("Thanks")

    ui.click('[data-testid="view-raw"]')
    expect(ui.locator('[data-testid="message-body"]')).to_contain_text("Message-ID:")

    ui.click('[data-testid="view-html"]')
    expect(ui.locator('[data-testid="preview-frame"]')).to_be_visible()


def test_a_plain_text_message_opens_on_its_text(ui, api, unique):
    api.post("/send", {"from": "alice", "to": "dave", "subject": f"plain {unique}", "text": "just words"})
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "dave@tahidromos.test")
    open_message(ui, f"plain {unique}")
    expect(ui.locator('[data-testid="view-text"]')).to_have_class(re.compile(r"\bon\b"))
    expect(ui.locator('[data-testid="view-html"]')).to_have_count(0)
    expect(ui.locator('[data-testid="message-body"]')).to_contain_text("just words")


@pytest.mark.parametrize("width", [1024, 900, 700])
def test_the_reader_is_usable_on_narrow_screens(ui, width):
    """Below 1180px the reader replaces the list. It used to land in a 0px grid track: the
    message collapsed to a sliver and the preview shrank to 25%."""
    ui.set_viewport_size({"width": width, "height": 900})
    if width > 760:
        select_mailbox(ui, "alice@tahidromos.test")
    else:
        # the sidebar is hidden on phones; pick the mailbox before narrowing
        ui.set_viewport_size({"width": 1500, "height": 900})
        select_mailbox(ui, "alice@tahidromos.test")
        ui.set_viewport_size({"width": width, "height": 900})
    open_message(ui, "receipt")

    reader = ui.locator('[data-testid="reader"]')
    box = reader.bounding_box()
    assert box and box["width"] > width * 0.6, f"reader is {box and box['width']}px of {width}px"
    expect(ui.locator('[data-testid="preview-frame"]')).to_be_visible()
    ui.wait_for_timeout(500)
    zoom = int(ui.locator('[data-testid="zoom-level"]').inner_text().rstrip("%"))
    assert zoom >= 50, f"the preview was squeezed to {zoom}%"

    ui.click('[data-testid="back-to-list"]')
    expect(ui.locator('[data-testid="message-list"]')).to_be_visible()
    expect(reader).to_be_hidden()


def test_a_stale_zoom_from_the_old_build_is_ignored(ui):
    """The old build saved a fitted 0.25 under "zoom"; it must not shrink anything now."""
    ui.evaluate("localStorage.setItem('zoom', '0.25')")
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    expect(ui.locator('[data-testid="zoom-level"]')).to_have_text("100%")
    assert ui.evaluate("localStorage.getItem('zoom')") is None


def test_a_fitted_zoom_is_not_remembered_as_a_number(ui):
    """Fitting in a narrow window must not freeze every later preview at that size."""
    ui.set_viewport_size({"width": 900, "height": 900})
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    ui.wait_for_timeout(500)
    assert ui.evaluate("localStorage.getItem('previewZoom')") == "fit"

    ui.set_viewport_size({"width": 1500, "height": 950})
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    expect(ui.locator('[data-testid="zoom-level"]')).to_have_text("100%")


def _conversation(api, unique, to="dave"):
    """Three messages of ONE conversation in one mailbox: the first email and two replies."""
    root = f"<conv-{unique}@tahidromos.test>"
    first = f"<conv-{unique}-1@tahidromos.test>"
    api.post("/send", {"from": "alice", "to": to, "subject": f"Trip {unique}", "text": "first: hello",
                       "headers": {"Message-ID": root}})
    api.post("/send", {"from": "bob", "to": to, "subject": f"Re: Trip {unique}", "text": "second: a reply",
                       "headers": {"Message-ID": first, "In-Reply-To": root, "References": root}})
    api.post("/send", {"from": "alice", "to": to, "subject": f"Re: Trip {unique}", "text": "third: reply to the reply",
                       "headers": {"In-Reply-To": first, "References": f"{root} {first}"}})
    api.post("/wait", {"user": to, "text_contains": "third: reply to the reply", "timeout": 30})


def test_threads_group_and_ungroup(ui, api, unique):
    """Conversations are the default; the Threads pill flattens and the choice is remembered."""
    _conversation(api, unique)
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "dave@tahidromos.test")
    expect(ui.locator('[data-testid="threads-toggle"]')).to_have_class(re.compile(r"\bon\b"))
    assert ui.locator('[data-testid="thread-group"]').count() > 0
    expect(ui.locator('[data-testid="thread-header"]').first).to_contain_text("message")

    ui.click('[data-testid="threads-toggle"]')
    expect(ui.locator('[data-testid="thread-group"]')).to_have_count(0)
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "dave@tahidromos.test")
    expect(ui.locator('[data-testid="thread-group"]')).to_have_count(0)      # remembered

    ui.click('[data-testid="threads-toggle"]')
    expect(ui.locator('[data-testid="thread-group"]').first).to_be_visible()


def test_replies_sit_under_their_first_email_oldest_first(ui, api, unique):
    _conversation(api, unique)
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "dave@tahidromos.test")
    group = ui.locator('[data-testid="thread-group"]', has_text=f"Trip {unique}")
    expect(group).to_have_attribute("data-count", "3")
    rows = group.locator('[data-testid="message-row"]')
    expect(rows).to_have_count(3)
    snippets = [rows.nth(i).locator('[data-testid="message-snippet"]').inner_text() for i in range(3)]
    assert [s.split(":")[0] for s in snippets] == ["first", "second", "third"], snippets
    assert rows.nth(0).get_attribute("data-level") is None          # the first email is not indented
    assert rows.nth(1).get_attribute("data-level") == "1"
    assert rows.nth(2).get_attribute("data-level") == "2"           # a reply to the reply nests deeper

    group.locator('[data-testid="thread-header"]').click()          # fold the replies away
    expect(rows.nth(1)).to_be_hidden()
    expect(rows.nth(0)).to_be_visible()
    group.locator('[data-testid="thread-header"]').click()
    expect(rows.nth(1)).to_be_visible()


def test_an_open_message_shows_the_whole_conversation_top_down(ui, api, unique):
    _conversation(api, unique)
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "dave@tahidromos.test")
    group = ui.locator('[data-testid="thread-group"]', has_text=f"Trip {unique}")
    group.locator('[data-testid="message-row"]').nth(1).click()

    items = ui.locator('[data-testid="conversation-item"]')
    expect(items).to_have_count(3)
    texts = [items.nth(i).inner_text() for i in range(3)]
    assert "first" in texts[0] and "second" in texts[1] and "third" in texts[2], texts
    expect(items.nth(1)).to_have_attribute("data-current", "true")

    items.nth(2).click()                                            # jump along the conversation
    expect(ui.locator('[data-testid="conversation-item"]').nth(2)).to_have_attribute("data-current", "true")


def test_the_help_dialog_explains_the_place(ui):
    ui.click('[data-testid="help-button"]')
    dialog = ui.locator('[data-testid="help-dialog"]')
    expect(dialog).to_be_visible()
    for phrase in ("Apps and mailboxes", "collapse", "captured", "Conversations", "Clear all", "/wait"):
        expect(dialog).to_contain_text(phrase)
    ui.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    ui.click('[data-testid="help-button"]')
    ui.click('[data-testid="help-close"]')
    expect(dialog).to_be_hidden()


# ---------------------------------------------------------------- writing


def test_composing_delivers_to_the_recipient(ui, api, unique):
    select_mailbox(ui, "alice@tahidromos.test")
    ui.click('[data-testid="compose-button"]')

    expect(ui.locator('[data-testid="composer-title"]')).to_have_text("New message")
    expect(ui.locator('[data-testid="composer-from"]')).to_have_value("alice@tahidromos.test")

    ui.fill('[data-testid="composer-to"]', "bob@tahidromos.test")
    ui.fill('[data-testid="composer-subject"]', f"From the browser {unique}")
    ui.fill('[data-testid="composer-body"]', "Typed into the real interface.")
    ui.click('[data-testid="composer-send"]')

    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Sent")
    expect(ui.locator('[data-testid="composer-sheet"]')).not_to_have_class(re.compile(r"open"))

    arrived = api.post("/wait", {"user": "bob@tahidromos.test",
                                 "subject_contains": unique, "timeout": 20})
    assert arrived.status_code == 200
    assert "Typed into the real interface." in arrived.json()["text"]


def test_composing_to_an_unknown_address_creates_the_mailbox(ui, api, unique):
    """The address does not have to exist first."""
    address = f"ghost-{unique}@tahidromos.test"
    select_mailbox(ui, "alice@tahidromos.test")

    ui.click('[data-testid="compose-button"]')
    ui.fill('[data-testid="composer-to"]', address)
    ui.fill('[data-testid="composer-subject"]', f"Conjured {unique}")
    ui.fill('[data-testid="composer-body"]', "You did not exist a moment ago.")
    ui.click('[data-testid="composer-send"]')
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Sent")

    assert api.post("/wait", {"user": address, "subject_contains": unique,
                              "timeout": 20}).status_code == 200

    # and it must show up in the sidebar, tagged
    ui.reload(wait_until="networkidle")
    row = ui.locator(f'[data-testid="mailbox"][data-address="{address}"]')
    expect(row).to_have_count(1)
    expect(row.locator('[data-testid="tag-new"]')).to_be_visible()


def test_replying_from_the_browser_threads(ui, api, unique):
    api.post("/send", {"from": "bob", "to": "alice",
                       "subject": f"Please reply {unique}", "text": "Well?"})
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, f"Please reply {unique}")

    ui.click('[data-testid="reply-button"]')
    expect(ui.locator('[data-testid="composer-title"]')).to_have_text("Reply")
    expect(ui.locator('[data-testid="composer-to"]')).to_be_disabled()
    expect(ui.locator('[data-testid="composer-thread-note"]')).to_contain_text("threaded onto")

    ui.fill('[data-testid="composer-body"]', "Replied from the browser.")
    ui.click('[data-testid="composer-send"]')
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Replied")

    back = api.post("/wait", {"user": "bob@tahidromos.test",
                              "subject_contains": unique, "unseen_only": True,
                              "timeout": 20}).json()
    assert back["subject"] == f"Re: Please reply {unique}"
    assert back["in_reply_to"] is not None


def test_forwarding_from_the_browser_carries_attachments(ui, api, unique):
    sent = api.post("/scenarios", {"name": "attachment", "to": "alice", "seed": 5}).json()
    api.post("/wait", {"user": "alice@tahidromos.test",
                       "message_id": sent["message_id"], "timeout": 20})

    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "Invoice")

    ui.click('[data-testid="forward-button"]')
    expect(ui.locator('[data-testid="composer-title"]')).to_have_text("Forward")
    expect(ui.locator('[data-testid="composer-subject"]')).to_have_value(re.compile(r"^Fwd: "))
    expect(ui.locator('[data-testid="composer-thread-note"]')).to_contain_text("attachment")

    ui.fill('[data-testid="composer-to"]', "carol@tahidromos.test")
    ui.fill('[data-testid="composer-body"]', f"Forwarded from the browser {unique}")
    ui.click('[data-testid="composer-send"]')
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Forwarded")

    arrived = api.post("/wait", {"user": "carol@tahidromos.test",
                                 "subject_contains": "Invoice", "unseen_only": True,
                                 "timeout": 20}).json()
    assert arrived["subject"].startswith("Fwd:")
    assert arrived["in_reply_to"] is None, "a forward is not a reply"
    names = {a["filename"] for a in arrived["attachments"]}
    assert "invoice-10432.pdf" in names, f"attachments lost: {names}"


def test_escape_closes_the_composer(ui):
    select_mailbox(ui, "alice@tahidromos.test")
    ui.click('[data-testid="compose-button"]')
    expect(ui.locator('[data-testid="composer-sheet"]')).to_have_class(re.compile(r"open"))
    ui.keyboard.press("Escape")
    expect(ui.locator('[data-testid="composer-sheet"]')).not_to_have_class(re.compile(r"open"))


# ---------------------------------------------------------------- preview


def test_the_device_preview_resizes_the_frame(ui):
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    ui.click('[data-testid="view-html"]')
    expect(ui.locator('[data-testid="preview-frame"]')).to_be_visible()

    for device, width, height in [("iPhone SE", 375, 667),
                                  ("iPad mini", 768, 1024),
                                  ("Outlook (600)", 600, 900)]:
        ui.select_option('[data-testid="device-select"]', device)
        expect(ui.locator('[data-testid="device-dims"]')).to_have_text(f"{width} × {height}")
        frame = ui.locator('[data-testid="device-frame"]')
        assert abs(frame.evaluate("el => el.getBoundingClientRect().width / "
                                  "(el.style.transform.match(/[\\d.]+/)?.[0] ?? 1)")
                   - width) < 3, f"{device} frame is not {width}px"


@pytest.mark.parametrize("preset", ["Laptop", "Desktop"])
def test_a_device_wider_than_the_reader_is_fitted_inside_the_window(ui, preset):
    """A scaled frame still takes up its full width in the layout. The reader's grid track grew
    to hold it and pushed the reader past the window, and "fit" measured that widened stage, so
    it stayed at 100% and never pulled the preview back."""
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    ui.click('[data-testid="view-html"]')
    ui.select_option('[data-testid="device-select"]', preset)
    ui.click('[data-testid="zoom-fit"]')
    ui.wait_for_timeout(300)

    layout = ui.evaluate("""() => {
        const stage = document.querySelector('[data-testid="preview-stage"]');
        return { app: document.querySelector('[data-testid="reader"]').parentElement.scrollWidth,
                 window: innerWidth, stageContent: stage.scrollWidth, stageVisible: stage.clientWidth };
    }""")
    assert layout["app"] <= layout["window"], \
        f"the app is {layout['app']}px wide in a {layout['window']}px window"
    assert layout["stageContent"] <= layout["stageVisible"] + 1, \
        f"the fitted preview is {layout['stageContent']}px wide in a {layout['stageVisible']}px stage"
    zoom = int(ui.locator('[data-testid="zoom-level"]').inner_text().rstrip("%"))
    assert zoom < 100, f"{preset} was not fitted: {zoom}%"


def test_the_template_is_readable_at_phone_width(ui):
    """A template that overflows at 393px is broken, however good it looks wide."""
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    ui.click('[data-testid="view-html"]')
    ui.select_option('[data-testid="device-select"]', "iPhone 15")
    ui.wait_for_timeout(700)

    overflow = ui.evaluate("""() => {
        const f = document.querySelector('[data-testid="preview-frame"]');
        const d = f.contentDocument;
        return { scroll: d.documentElement.scrollWidth, frame: f.clientWidth };
    }""")
    assert overflow["scroll"] <= overflow["frame"] + 2, \
        f"content is {overflow['scroll']}px in a {overflow['frame']}px frame"


def test_the_email_carries_its_own_logo(ui):
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    ui.click('[data-testid="view-html"]')
    ui.wait_for_timeout(700)

    logo = ui.evaluate("""() => {
        const d = document.querySelector('[data-testid="preview-frame"]').contentDocument;
        const img = d.querySelector('img[src^="data:image/png"]');
        return img ? { loaded: img.complete && img.naturalWidth > 0 } : null;
    }""")
    assert logo and logo["loaded"], "the inlined mark is missing or did not decode"


def test_the_code_is_legible_in_the_one_time_password_template(ui):
    """A white code on a white card is the bug this guards."""
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "sign-in code")
    ui.click('[data-testid="view-html"]')
    ui.wait_for_timeout(700)

    contrast = ui.evaluate("""() => {
        const d = document.querySelector('[data-testid="preview-frame"]').contentDocument;
        const cell = [...d.querySelectorAll('td')]
            .find(td => !td.children.length && /^\\d{6}$/.test(td.textContent.trim()));
        if (!cell) return null;
        const rgb = s => (s.match(/\\d+/g) || []).slice(0, 3).map(Number);
        const lum = ([r, g, b]) => 0.2126*r + 0.7152*g + 0.0722*b;
        return { text: lum(rgb(getComputedStyle(cell).color)),
                 background: lum(rgb(getComputedStyle(d.body).backgroundColor)) };
    }""")
    assert contrast, "no six-digit code cell found"
    assert abs(contrast["text"] - contrast["background"]) > 100, \
        f"code and background are too close: {contrast}"


def test_zoom_controls_work(ui):
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    ui.click('[data-testid="view-html"]')
    ui.wait_for_timeout(500)

    ui.click('[data-testid="zoom-in"]')
    after = ui.locator('[data-testid="zoom-level"]').inner_text()
    ui.click('[data-testid="zoom-out"]')
    expect(ui.locator('[data-testid="zoom-level"]')).not_to_have_text(after)

    ui.click('[data-testid="zoom-fit"]')
    expect(ui.locator('[data-testid="zoom-level"]')).to_contain_text("%")


def test_saving_a_png_downloads_a_real_image(ui, tmp_path):
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    ui.click('[data-testid="view-html"]')
    ui.wait_for_timeout(900)

    with ui.expect_download(timeout=30_000) as download:
        ui.click('[data-testid="save-png"]')
    saved = tmp_path / "preview.png"
    download.value.save_as(saved)

    assert saved.stat().st_size > 5_000, "the PNG is suspiciously small"
    assert saved.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"


def test_downloading_the_eml_gives_a_real_message(ui, tmp_path):
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")

    with ui.expect_download(timeout=30_000) as download:
        ui.click('[data-testid="download-eml"]')
    saved = tmp_path / "message.eml"
    download.value.save_as(saved)

    body = saved.read_text(errors="replace")
    assert "Message-ID:" in body and "Subject:" in body


# ---------------------------------------------------------------- spam


def test_the_spam_badge_explains_a_flagged_message(ui):
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "WIN FREE MONEY")

    badge = ui.locator('[data-testid="spam-badge"]')
    expect(badge).to_be_visible()
    assert badge.get_attribute("data-verdict") in ("suspicious", "spam")

    ui.click('[data-testid="spam-toggle"]')
    expect(ui.locator('[data-testid="spam-rules"]')).to_be_visible()
    assert ui.locator('[data-testid="spam-rule"]').count() > 0


def test_a_template_is_not_flagged(ui):
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    badge = ui.locator('[data-testid="spam-badge"]')
    expect(badge).to_be_visible()
    assert badge.get_attribute("data-verdict") == "ham", \
        "a template we ship should never be flagged"


# ---------------------------------------------------------------- capture


def test_the_capture_mailbox_holds_what_would_have_escaped(ui, api):
    capture = api.get("/overview").json()["capture_address"]
    select_mailbox(ui, capture)

    row = ui.locator(f'[data-testid="mailbox"][data-address="{capture}"]')
    expect(row.locator('[data-testid="tag-capture"]')).to_be_visible()
    assert ui.locator('[data-testid="message-row"]').count() > 0


def test_emptying_a_mailbox_clears_it(ui, api, unique):
    address = f"disposable-{unique}@tahidromos.test"
    api.post("/send", {"from": "alice", "to": address,
                       "subject": f"temp {unique}", "text": "x"})
    api.post("/wait", {"user": address, "subject_contains": unique, "timeout": 20})

    ui.reload(wait_until="networkidle")
    select_mailbox(ui, address)
    assert ui.locator('[data-testid="message-row"]').count() >= 1

    ui.click('[data-testid="empty-button"]')
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Deleted")
    expect(ui.locator('[data-testid="empty-mailbox"]')).to_be_visible()


# ---------------------------------------------------------------- delete / archive / clear all


def _fresh(ui, api, unique, subject):
    api.post("/send", {"from": "alice", "to": "dave", "subject": subject, "text": "x"})
    ui.reload(wait_until="networkidle")
    select_mailbox(ui, "dave@tahidromos.test")
    row = ui.locator('[data-testid="message-row"]', has_text=subject).first
    expect(row).to_be_visible()
    return row


def test_a_row_can_be_deleted_from_the_list(ui, api, unique):
    subject = f"row delete {unique}"
    row = _fresh(ui, api, unique, subject)
    row.hover()
    row.locator('[data-testid="row-delete"]').click()
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Deleted")
    expect(ui.locator('[data-testid="message-row"]', has_text=subject)).to_have_count(0)
    # clicking the icon must not have opened the message
    expect(ui.locator('[data-testid="message-headline"]', has_text=subject)).to_have_count(0)
    subjects = [m["subject"] for m in api.get("/messages/dave").json()["messages"]]
    assert subject not in subjects


def test_archive_then_restore_from_the_archive_folder(ui, api, unique):
    subject = f"row archive {unique}"
    row = _fresh(ui, api, unique, subject)
    row.locator('[data-testid="row-archive"]').click()
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Archived")
    expect(ui.locator('[data-testid="message-row"]', has_text=subject)).to_have_count(0)

    ui.click('[data-testid="folder-archive"]')
    archived = ui.locator('[data-testid="message-row"]', has_text=subject)
    expect(archived).to_have_count(1)
    archived.click()                                       # it opens and renders from the Archive
    expect(ui.locator('[data-testid="message-headline"]')).to_have_text(subject)

    ui.click('[data-testid="reader-restore"]')
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Moved to Inbox")
    ui.click('[data-testid="folder-inbox"]')
    expect(ui.locator('[data-testid="message-row"]', has_text=subject)).to_have_count(1)


def test_the_open_message_can_be_deleted_from_the_reader(ui, api, unique):
    subject = f"reader delete {unique}"
    _fresh(ui, api, unique, subject)
    open_message(ui, subject)
    ui.click('[data-testid="reader-delete"]')
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Deleted")
    expect(ui.locator('[data-testid="message-row"]', has_text=subject)).to_have_count(0)
    expect(ui.locator('[data-testid="message-headline"]')).to_have_count(0)


def test_clear_all_asks_twice_and_calls_the_api(ui):
    """The second click is intercepted: really clearing would wipe the shared test server."""
    calls = []

    def fake_clear(route):
        calls.append(route.request.method)
        route.fulfill(status=200, content_type="application/json", body='{"deleted": 7}')

    ui.route("**/messages", fake_clear)
    button = ui.locator('[data-testid="clear-all"]')
    button.click()
    expect(button).to_have_text("Clear all?")
    assert calls == []                                     # one click arms, nothing is deleted
    button.click()
    expect(ui.locator('[data-testid="toast"]')).to_contain_text("Cleared 7 messages")
    assert calls == ["DELETE"]
    expect(button).not_to_have_text("Clear all?")


def test_an_armed_clear_all_disarms_on_its_own(ui):
    button = ui.locator('[data-testid="clear-all"]')
    button.click()
    expect(button).to_have_text("Clear all?")
    expect(button).not_to_have_text("Clear all?", timeout=6000)


# ---------------------------------------------------------------- the URL is the view


def test_the_url_follows_what_you_look_at(ui):
    select_mailbox(ui, "alice@tahidromos.test")
    assert "user=alice%40tahidromos.test" in ui.url and "app=" in ui.url
    open_message(ui, "receipt")
    assert "uid=" in ui.url and "view=html" in ui.url
    ui.click('[data-testid="view-raw"]')
    assert "view=raw" in ui.url
    ui.click('[data-testid="folder-archive"]')
    assert "folder=Archive" in ui.url and "uid=" not in ui.url


def test_a_pasted_link_reopens_the_same_message_and_view(ui, page, server):
    select_mailbox(ui, "alice@tahidromos.test")
    open_message(ui, "receipt")
    uid = ui.locator('[data-testid="reader-body"]').get_attribute("data-uid")
    headline = ui.locator('[data-testid="message-headline"]').inner_text()
    ui.click('[data-testid="view-text"]')
    link = ui.url

    fresh = page.context.new_page()
    fresh.goto(link, wait_until="networkidle")
    expect(fresh.locator('[data-testid="message-headline"]')).to_have_text(headline)
    expect(fresh.locator('[data-testid="reader-body"]')).to_have_attribute("data-uid", uid)
    expect(fresh.locator('[data-testid="view-text"]')).to_have_class(re.compile(r"\bon\b"))
    expect(fresh.locator('[data-testid="list-subtitle"]')).to_have_text("alice@tahidromos.test")
    fresh.close()


def test_a_link_to_an_archived_message_opens_it_in_the_archive(ui, api, unique, page):
    subject = f"link archive {unique}"
    api.post("/send", {"from": "alice", "to": "dave", "subject": subject, "text": "x"})
    found = api.post("/wait", {"user": "dave", "subject_contains": subject, "timeout": 30}).json()
    moved = api.post(f"/messages/dave@tahidromos.test/{found['uid']}/move", {"to": "Archive"}).json()

    fresh = page.context.new_page()
    fresh.goto(f"{ui.url.split('?')[0]}?user=dave%40tahidromos.test&folder=Archive&uid={moved['uid']}",
               wait_until="networkidle")
    expect(fresh.locator('[data-testid="message-headline"]')).to_have_text(subject)
    expect(fresh.locator('[data-testid="folder-archive"]')).to_have_class(re.compile(r"\bon\b"))
    fresh.close()


def test_an_app_link_opens_its_first_mailbox(ui, page):
    fresh = page.context.new_page()
    fresh.goto(f"{ui.url.split('?')[0]}?app=tahidromos", wait_until="networkidle")
    expect(fresh.locator('[data-testid="list-subtitle"]')).to_contain_text("@tahidromos.test")
    fresh.close()
