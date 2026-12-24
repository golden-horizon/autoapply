import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from scripts.careerpilot_workday import install

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


class Workday(unittest.TestCase):
    def test_minimal_export(self):
        p = SimpleNamespace(country="Australia", first_name="Test", last_name="User",
                            email="test@example.com", phone_full="+61400000000",
                            state="NSW", address_line1="", city="Sydney", zip_code="", bio="PRIVATE")
        with tempfile.TemporaryDirectory() as d, patch("builtins.input", side_effect=["","","","","SAVE"]), patch("os.startfile",create=True):
            install(p, Path(d))
            self.assertNotIn("PRIVATE", (Path(d)/"profile.json").read_text())
            self.assertTrue((Path(d)/"manifest.json").exists())

    @unittest.skipUnless(sync_playwright, "Playwright optional")
    def test_form(self):
        with sync_playwright() as pw:
            exe = pw.chromium.executable_path
            if not Path(exe).exists():
                self.skipTest("Install Chromium to run browser fixture")
            browser = pw.chromium.launch(executable_path=exe)
            page = browser.new_page()
            html = """<h1>My Information</h1><div>test@example.com</div>
            <select aria-label="Country"><option>Australia</option></select>
            <input data-automation-id="legalNameSection_firstName">
            <input aria-label="Family Name">
            <input aria-label="Address Line 1" value="Existing">
            <input aria-label="Suburb/Locality"><input aria-label="Postal Code">
            <button type="button" aria-label="State or Territory" aria-haspopup="listbox"
             onclick="document.querySelector('li').hidden=false">Select One</button>
            <li hidden role="option" onclick="document.querySelector('button').innerText=this.innerText;this.hidden=true">New South Wales</li>
            <select aria-label="Phone Device Type"><option>Select One</option><option>Mobile</option></select>
            <select aria-label="Country Phone Code"><option>-</option><option>Australia (+61)</option></select>
            <input type="tel" aria-label="Phone Number"><input type=password>
            <button onclick="document.title='submitted'">Save and Continue</button>"""
            page.route("**/*", lambda r:r.fulfill(content_type="text/html", body=html))
            p = dict(email="test@example.com", first="Test", last="User", street="New",
                     suburb="Sydney", postcode="2000", state="New South Wales",phone="+61400000000")
            code = (Path(__file__).resolve().parents[1]/"workday/fill.js").read_text()
            def fill():
                return page.evaluate("p=>{"+code+"\nreturn fillWorkday(location.href,p)}",p)
            page.goto("https://fake.myworkdayjobs.com.invalid/")
            self.assertIn("Open",fill())
            page.goto("https://example.wd3.myworkdayjobs.com/")
            p["email"]="other@example.com"
            self.assertIn("Account",fill())
            self.assertEqual(page.locator("input").first.input_value(),"")
            p["email"]="test@example.com"
            self.assertIn("Filled 8",fill())
            self.assertEqual(page.locator("input[type=tel]").input_value(),"400000000")
            self.assertEqual(page.get_by_label("Address Line 1").input_value(),"Existing")
            self.assertIn("Filled 0",fill())
            self.assertEqual(page.title(),"")
            self.assertEqual(page.locator("input[type=password]").input_value(),"")
            browser.close()
