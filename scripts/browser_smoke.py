"""Exercise the static storefront in Chromium without placing a real order."""

import argparse
from playwright.sync_api import sync_playwright


def check(base):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(reduced_motion="reduce")
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(10000)
        page.goto(base.rstrip("/") + "/")
        page.locator(".add").first.wait_for()
        page.evaluate("document.fonts.ready")
        for width in (320, 390, 800, 1280):
            page.set_viewport_size({"width": width, "height": 844})
            for theme in ("festive-berry", "bakery-warm", "botanical-green", "craft-pastel"):
                page.evaluate("(t) => document.body.dataset.theme = t", theme)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            print("PASS layout, four themes:", width)
        page.set_viewport_size({"width": 375, "height": 812})
        page.locator(".audio").click()
        page.wait_for_selector(".playing")
        page.locator(".audio").click()
        page.locator(".datebtn").click()
        assert page.locator("[data-day='2']").is_disabled()
        page.locator("[data-day='1']").click()
        page.locator(".photo").first.click()
        page.locator("dialog .add").click()
        page.locator("#dock button").click()
        assert page.locator(".line div").first.bounding_box()["width"] > 90
        page.locator("[data-action=checkout]").click()
        page.fill("[name=name]", "Sample")
        page.fill("[name=phone]", "9000000000")
        page.fill("textarea", "Example address")
        page.locator("#order button").click()
        page.wait_for_selector(".paybox")
        assert "₹325" in page.locator("main").inner_text()
        print("PASS audio, dates, product, bag, delivery form, 50% advance")
        page.locator("[data-action=history]").click()
        page.locator("dialog a").first.click()
        page.wait_for_selector(".progress")
        assert "Sample!" in page.locator(".saying").inner_text()
        assert "₹325" in page.locator(".breakdown").inner_text()
        page.route(
            "**/store/smoke",
            lambda route: route.fulfill(
                json=dict(
                    name="Shop",
                    products=[],
                    dates=[],
                    rules={"advancePercent": 50},
                    theme="craft-pastel",
                    avatarId="knitter",
                    shopEmoji="🧶",
                    callNumber="919000000000",
                )
            ),
        )
        page.locator("[data-action=lang]").click()
        assert page.locator("html").get_attribute("lang") == "hi"
        for value, expected in (("javascript:alert(1)", 0), ("https://example.org/track", 1)):
            page.route(
                "**/store/smoke/orders/*",
                lambda route: route.fulfill(
                    json={
                        "status": "OUT_FOR_DELIVERY",
                        "progress": [{"status": "PAID"}],
                        "tracking": {"type": "link", "value": value},
                    }
                ),
            )
            page.goto(base.rstrip("/") + "/status.html?slug=smoke&id=" + "a" * 32)
            page.wait_for_selector(".progress")
            assert page.locator("a.strong").count() == expected
            assert page.locator('a[href="tel:+919000000000"]').count() == 1
            if not expected:
                assert value in page.locator("main").inner_text()
            page.unroute("**/store/smoke/orders/*")
        for path in ("/s/smoke", "/store.html?slug=smoke"):
            page.goto(base.rstrip("/") + path)
            page.wait_for_selector(".hero h1")
            assert page.locator(".hero h1").inner_text() == "Shop"
            assert page.url == base.rstrip("/") + "/s/smoke"
        print("PASS direct and legacy storefront links")
        assert not errors, errors
        print("PASS language and safe tracking")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("url", nargs="?", default="http://127.0.0.1:8456")
    check(parser.parse_args().url)
