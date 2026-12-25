"""Optional browser smoke check (pip install playwright; playwright install chromium)."""
import os
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,executable_path=os.getenv("CHROME_PATH") or None,args=["--no-sandbox"])
    page=browser.new_page(viewport={"width":1440,"height":900})
    errors=[]
    page.on("pageerror",lambda err:errors.append(str(err)))
    page.goto(os.getenv("BASE_URL","http://127.0.0.1:8000"))
    page.get_by_text("MCP online").wait_for()
    page.screenshot(path=os.getenv("SCREENSHOT_PATH","/tmp/twiggy-ui.png"))
    page.get_by_role("button",name="Spicy & quick").click()
    page.get_by_role("button",name="Yes, confirm").wait_for(timeout=15000)
    assert "₹0" not in page.locator("#total").inner_text()
    page.get_by_role("button",name="Yes, confirm").click()
    page.get_by_text("Order placed!",exact=False).wait_for(timeout=15000)
    page.get_by_role("button",name="My orders").click()
    page.locator(".order-card").first.wait_for()
    assert not errors,errors
    print("Browser smoke passed: load, chat, cart, confirm, order history.")
    page.set_viewport_size({"width":390,"height":844})
    page.screenshot(path="/tmp/twiggy-mobile.png")
    browser.close()
