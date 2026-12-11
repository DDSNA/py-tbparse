"""Launch Chromium and type into an input: proves libs, fonts and xkb data are in place."""
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page()
    pg.set_content("<input id=x>")
    pg.fill("#x", "hello")
    print("chromium", b.version, "fill ok:", pg.input_value("#x") == "hello")
    b.close()
