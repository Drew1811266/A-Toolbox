"""Check a CLI-generated Task library in an offline Chromium browser."""

import argparse
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

LOCALES = ("en", "zh-Hans", "es", "fr", "ja", "ko")


def card(page, name):
    return page.locator(f'.task[data-operation="{name}"]')


def select_language(page, code):
    control = page.locator("#language")
    if not control.is_visible():
        page.locator("#settings summary").click()
    control.select_option(code)
    page.keyboard.press("Escape")
    expect(page.locator("#settings summary")).to_be_focused()


def check_width(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for control in page.locator(".filters select").all():
        assert control.evaluate("""el => {
            const style = getComputedStyle(el);
            const ctx = document.createElement('canvas').getContext('2d');
            ctx.font = style.font;
            const widest = Math.max(...Array.from(el.options, o => ctx.measureText(o.text).width));
            return widest <= el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) + 2;
        }"""), (page.locator("html").get_attribute("lang"), control.get_attribute("id"))


def check_accessibility(page):
    search = page.locator("#task-search")
    search.focus()
    contrast = page.evaluate("""() => {
        const style = selector => getComputedStyle(document.querySelector(selector));
        const onWhite = color => {
            const rgb = color.match(/[0-9.]+/g).slice(0, 3).map(s => {
                const c = Number(s) / 255;
                return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
            });
            return 1.05 / (.05 + .2126 * rgb[0] + .7152 * rgb[1] + .0722 * rgb[2]);
        };
        return [style("h1").color, style("#result-count").color, style("#file-type").borderTopColor,
                style("#task-search").outlineColor].map(onWhite);
    }""")
    assert min(contrast[:2]) >= 4.5 and min(contrast[2:]) >= 3, contrast
    assert search.evaluate("el => getComputedStyle(el).outlineStyle !== 'none'")
    page.emulate_media(forced_colors="active", reduced_motion="reduce")
    expect(page.locator("#task-inspector .status").first).to_be_visible()
    assert page.locator("#task-inspector .status").first.inner_text().strip()
    assert search.evaluate("el => parseFloat(getComputedStyle(el).outlineWidth) >= 2")
    page.emulate_media(forced_colors="none", reduced_motion="no-preference")
    print(
        "Contrast on white (heading, muted text, control border, focus):",
        *(round(r, 2) for r in contrast),
    )


def check_layout(browser, url, captures):
    context = browser.new_context(
        offline=True, viewport={"width": 1440, "height": 1024}
    )
    errors, requests = [], []
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "console", lambda msg: errors.append(msg.text) if msg.type == "error" else None
    )
    page.on(
        "request",
        lambda req: (
            requests.append(req.url)
            if req.url.startswith(("http:", "https:"))
            else None
        ),
    )
    page.goto(url)
    inspector = page.locator("#task-inspector")
    search = page.locator("#task-search")
    image = card(page, "image_remove_background")
    pdf = card(page, "document_extract")
    total = page.locator(".task").count()
    expect(page.locator("html")).to_have_attribute("lang", "en")
    page.select_option("#file-type", "image")
    image.locator("summary").click()
    expect(inspector.locator(".identity code").first).to_have_text(
        "image_remove_background"
    )
    tiles = inspector.locator("figure img")
    assert tiles.count() == 2
    for tile in tiles.all():
        assert tile.evaluate(
            "async img => { await img.decode(); return img.naturalWidth === 640 && img.naturalHeight === 512; }"
        )
    first, second = [tile.bounding_box() for tile in tiles.all()]
    assert first["y"] == second["y"] and abs(first["width"] - second["width"]) < 1
    assert inspector.locator(".parameters dt").first.bounding_box()["y"] < 1024
    if captures:
        page.screenshot(path=captures / "task-library-desktop.png")
    check_accessibility(page)
    page.select_option("#file-type", "all")
    search.fill("catalog.pdf")
    expect(page.locator(".task:visible")).to_have_count(2)
    expect(search).to_be_focused()
    expect(inspector.locator(".identity code").first).to_have_text("asset_inspect")
    pdf.locator("summary").focus()
    page.keyboard.press("Enter")
    expect(inspector.locator("h2")).to_be_focused()
    expect(inspector.locator(".cited-lines p")).to_have_text(
        ["Yellow suitcase 72.50", "Green suitcase 65.00"]
    )
    search.fill("no-such-task")
    expect(inspector).to_be_hidden()
    expect(inspector.locator(".task-details")).to_have_count(0)
    page.locator("#reset").click()
    expect(page.locator(".task:visible")).to_have_count(total)
    expect(search).to_be_focused()

    page.set_viewport_size({"width": 390, "height": 844})
    page.reload()
    expect(page.locator(".task[open]")).to_have_count(0)
    search.fill("catalog.pdf")
    summary = pdf.locator("summary")
    summary.focus()
    page.keyboard.press("Space")
    expect(pdf.locator(".cited-lines p")).to_have_count(2)
    if not pdf.locator(
        ".remedy:visible, [data-search-mode] .route-hint:visible"
    ).count():
        expect(pdf.locator(".identity code").first).to_be_in_viewport()
    if captures:
        summary.evaluate("el => el.blur()")
        page.screenshot(path=captures / "task-library-phone.png")
    page.select_option("#file-type", "document")
    page.select_option("#availability", pdf.get_attribute("data-state"))
    for width in (320, 390, 768, 896, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        for locale in LOCALES:
            select_language(page, locale)
            expect(summary).to_have_attribute("aria-expanded", "true")
            expect(search).to_have_value("catalog.pdf")
            expect(page.locator("#file-type")).to_have_value("document")
            expect(page.locator("#availability")).to_have_value(
                pdf.get_attribute("data-state")
            )
            detail = page.locator("#" + summary.get_attribute("aria-controls"))
            expect(detail.locator(".identity code").first).to_have_text(
                "document_extract"
            )
            expect(detail.locator(".cited-lines p").first).to_have_text(
                "Yellow suitcase 72.50"
            )
            check_width(page)
    page.set_viewport_size({"width": 390, "height": 844})
    summary.focus()
    page.keyboard.press("Enter")
    expect(summary).to_be_focused()
    expect(pdf.locator(".task-details")).to_be_hidden()
    summary.click()
    search.fill("unmatched-name")
    search.fill("catalog.pdf")
    expect(page.locator(".task[open]")).to_have_count(0)
    assert not requests and not errors, (requests, errors)
    context.close()

    static = browser.new_context(offline=True, java_script_enabled=False)
    page = static.new_page()
    page.goto(url)
    expect(page.locator(".task:visible")).to_have_count(total)
    expect(page.locator(".toolbar")).to_be_hidden()
    card(page, "document_extract").locator("summary").press("Enter")
    expect(
        card(page, "document_extract").locator(".cited-lines p").first
    ).to_be_visible()
    card(page, "image_remove_background").locator("summary").click()
    expect(card(page, "image_remove_background").locator("img").last).to_be_visible()
    static.close()
    print(
        f"{total} tasks, 5 widths, 6 languages, keyboard, offline and JavaScript-disabled checks passed."
    )


def check_browser_zoom(chromium, executable, url):
    with tempfile.TemporaryDirectory() as profile:
        context = chromium.launch_persistent_context(
            profile,
            executable_path=executable,
            no_viewport=True,
            args=["--window-size=1440,1024"],
        )
        try:
            context.set_offline(True)
            page = context.pages[0]
            page.goto(url)
            width, scale = page.evaluate("[innerWidth, devicePixelRatio]")
            settings = context.new_page()
            settings.goto("chrome://settings/appearance")
            settings.evaluate(
                "() => new Promise(done => chrome.settingsPrivate.setDefaultZoom(2, done))"
            )
            page.reload()
            zoomed, zoomed_scale = page.evaluate("[innerWidth, devicePixelRatio]")
            assert abs(zoomed * 2 - width) <= 2 and zoomed_scale == scale * 2
            page.fill("#task-search", "catalog.pdf")
            card(page, "document_extract").locator("summary").press("Enter")
            expect(
                card(page, "document_extract").locator(".cited-lines")
            ).to_be_visible()
            select_language(page, "fr")
            check_width(page)
            print(f"200% browser zoom passed ({width} to {zoomed} CSS pixels).")
        finally:
            context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--browser", type=Path, required=True)
    parser.add_argument("--captures", type=Path)
    args = parser.parse_args()
    if args.captures:
        args.captures.mkdir(parents=True, exist_ok=True)
    url = args.catalog.resolve(strict=True).as_uri()
    with sync_playwright() as play:
        app = play.chromium.launch(executable_path=args.browser)
        try:
            check_layout(app, url, args.captures)
        finally:
            app.close()
        check_browser_zoom(play.chromium, args.browser, url)
