"""Release acceptance from the compiled React UI through HTTPS, FastAPI and PostgreSQL."""
from hashlib import sha256
import json

from openpyxl import load_workbook
from PIL import Image, ImageDraw, ImageFont

from browser_support import chromium, stack, wait_for

OWNER_ID = "RELEASE-OWNER"
OTHER_ID = "RELEASE-OTHER"
OWNER_NAME = "Release Assessor One"
OTHER_NAME = "Release Assessor Two"
PROJECT = "Release ZED Audit"
CLIENT = "Release Workshop"
FIRST_ZED = "ZED-10231"
SECOND_ZED = "ZED-10232"


def screenshot_files(folder):
    original = folder / "surveillance.png"
    copy = folder / "same-screenshot-renamed.png"
    crop = folder / "same-ids-cropped.png"
    image = Image.new("RGB", (1100, 275), "white")
    draw = ImageDraw.Draw(image)
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(name, 35)
            break
        except OSError:
            continue
    else:
        font = ImageFont.load_default(size=35)
    for y, cells in [
        (20, ("ZED ID", "Location", "Surveillance Date", "Status")),
        (95, (FIRST_ZED, "Aurangabad", "24/11/2026", "Full")),
        (170, (SECOND_ZED, "Pune", "25/11/2026", "NC")),
    ]:
        for x, cell in zip((30, 265, 515, 890), cells):
            draw.text((x, y), cell, fill="black", font=font)
    image.save(original)
    copy.write_bytes(original.read_bytes())
    image.crop((18, 7, 1080, 245)).save(crop)
    return original, copy, crop


def fill_fields(browser, fields, prefix=""):
    for name, value in fields.items():
        browser.fill(f"{prefix}[name={name}]", value)


def logout(browser):
    browser.button("Logout")
    browser.button("Log out", "[role=dialog]")
    browser.expect("location.pathname === '/login'", "logged-out redirect")
    assert status(browser, "/api/v1/auth/me") == 401


def status(browser, path):
    return browser.js(f"fetch({json.dumps(path)}, {{cache:'no-store'}}).then(r => r.status)")


def digest(browser, path):
    return browser.js(f"""(async () => {{
        const reply = await fetch({json.dumps(path)}, {{cache:'no-store'}});
        if (!reply.ok) throw new Error('HTTP ' + reply.status);
        const hash = await crypto.subtle.digest('SHA-256', await reply.arrayBuffer());
        return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('');
    }})()""")


def create_assessor(browser, login_id, name, password):
    browser.button("Create assessor")
    fill_fields(browser, {"full_name": name, "assessor_id": login_id, "phone": "+919000000091",
                          "email": login_id.lower() + "@example.com", "password": password}, "[role=dialog] ")
    browser.button("Create account", "[role=dialog]")
    browser.visible(login_id, "tbody")


def record_status(browser, zed_id, value):
    selector = f'select[aria-label="Status for {zed_id}"]'
    browser.fill(selector, value)
    browser.expect(f"""document.querySelector({json.dumps(selector)})?.value === {json.dumps(value)}
                       && !document.querySelector({json.dumps(selector)}).disabled""", f"{zed_id} status {value}")


def record_payment(browser, amount, reference, expected_balance, expected_status):
    browser.button("Payment")
    fill_fields(browser, {"amount": amount, "payment_method": "upi", "reference": reference}, "[role=dialog] ")
    browser.button("Record payment", "[role=dialog]")
    browser.visible("Payment recorded.")
    browser.visible(expected_balance, '[data-label="Outstanding"]')
    browser.expect(f"""document.querySelector('tbody [data-label="Status"]')?.innerText.trim() ===
                        {json.dumps(expected_status)}""", expected_status)


def downloaded(directory, glob):
    return wait_for(lambda: next(directory.glob(glob), None), f"downloaded {glob}")


def test_release_browser_workflow(stack, tmp_path):
    original, renamed, cropped = screenshot_files(tmp_path)
    with chromium(stack, tmp_path) as browser:
        print("01-03 Email sign-in, assessor creation and self-service signup")
        browser.viewport(1366, 860)
        browser.login("release-admin@example.com", stack.password, "/admin/dashboard")
        cookies = browser.send("Network.getCookies", urls=[stack.origin])["cookies"]
        session = next(cookie for cookie in cookies if cookie["name"] == "__Host-pp_session")
        assert session["secure"] and session["httpOnly"] and session["sameSite"] == "Strict"
        browser.go("/assessors")
        for login_id, name in ((OWNER_ID, OWNER_NAME), (OTHER_ID, OTHER_NAME)):
            create_assessor(browser, login_id, name, stack.password)
        logout(browser)
        signup_email = "release-signup@example.com"
        browser.go("/register")
        fill_fields(browser, {"full_name": "Release Signup", "email": signup_email, "password": stack.password})
        browser.button("Sign up")
        browser.visible("Account created.")
        browser.expect(f"document.querySelector('[name=email]')?.value === '{signup_email}'", "prefilled signup email")
        browser.fill("[name=password]", stack.password)
        browser.button("Sign in")
        browser.expect("location.pathname === '/assessor/dashboard'", "immediate sign-in after signup")
        logout(browser)
        browser.login(OWNER_ID.lower() + "@example.com", stack.password, "/assessor/dashboard")
        browser.visible(OWNER_ID)

        print("04-09 Real screenshot OCR, review, duplicate file and ID blocks, NC and Full")
        browser.viewport(390, 844, mobile=True)
        browser.go("/zed-surveillance/upload")
        browser.upload(original)
        browser.expect("document.querySelectorAll('.ocr-table tbody tr').length === 2", "two OCR rows", timeout=60)
        assert browser.js("[...document.querySelectorAll('input[aria-label^=\"ZED ID for row\"]')].map(i=>i.value)") == [
            FIRST_ZED, SECOND_ZED,
        ]
        browser.expect("document.querySelector('.ocr-confirm button').disabled", "confirmation required")
        browser.fill('[aria-label="Location for row 1"]', "Aurangabad verified")
        browser.fill('[aria-label="Result for row 1"]', "full")
        browser.fill('[aria-label="Result for row 2"]', "nc")
        browser.click('.ocr-confirm input[type="checkbox"]')
        browser.button("Confirm & save")
        browser.visible("2 verified records saved.")
        browser.viewport(390, 844, mobile=True)
        browser.upload(renamed)
        browser.visible("An identical screenshot has already been uploaded", '[aria-label="same-screenshot-renamed.png"]')
        browser.upload(cropped)
        browser.visible("No new ZED IDs are ready to save", '[aria-label="same-ids-cropped.png"]')
        assert browser.js("document.querySelectorAll('[aria-label=\"same-ids-cropped.png\"] .ocr-duplicate-row').length") == 2
        assert browser.js("document.querySelector('[aria-label=\"same-ids-cropped.png\"] .ocr-confirm button').disabled")

        print("11 Screenshot viewing and record changes")
        browser.go("/assessor/screenshots")
        browser.expect("document.querySelector('.assessor-thumb img')?.naturalWidth > 0", "private screenshot thumbnail")
        original_path = browser.js("document.querySelector('.assessor-thumb').getAttribute('href')")
        original_hash = sha256(original.read_bytes()).hexdigest()
        assert digest(browser, original_path) == original_hash
        browser.go("/zed-surveillance")
        browser.visible(FIRST_ZED, "tbody")
        browser.visible("Aurangabad verified", "tbody")
        record_status(browser, FIRST_ZED, "nc")
        record_status(browser, FIRST_ZED, "full")
        record_path = browser.js(f"[...document.querySelectorAll('tbody a')].find(a => a.textContent === '{FIRST_ZED}').getAttribute('href')")

        print("17-18 Other assessor isolation, private routes, mobile navigation")
        logout(browser)
        browser.login(OTHER_ID.lower() + "@example.com", stack.password, "/assessor/dashboard")
        assert status(browser, original_path) == 404
        assert status(browser, "/api/v1" + record_path.replace("/zed-surveillance/", "/surveillance/")) == 404
        assert status(browser, "/api/v1/assessors") == 403
        assert status(browser, "/api/v1/invoices") == 403
        browser.send("Page.navigate", url=stack.origin + "/assessors")
        browser.expect("location.pathname === '/assessor/dashboard'", "protected route redirect")
        browser.click('[aria-label="Open navigation"]')
        browser.expect("document.querySelector('.sidebar').classList.contains('sidebar-open')", "mobile navigation")
        browser.click('[aria-label="Close navigation"]')
        browser.viewport(768, 920)
        browser.viewport(1366, 860)
        logout(browser)
        browser.login("release-admin@example.com", stack.password, "/admin/dashboard")

        print("10 and 12 Search by assessor, work history, project creation and assignment")
        browser.go("/assessors")
        browser.fill('[name="assessor-search"]', OWNER_ID)
        browser.button("Search")
        browser.expect(f"document.querySelector('tbody')?.innerText.includes('{OWNER_ID}') && "
                       f"!document.querySelector('tbody').innerText.includes('{OTHER_ID}')", "filtered assessor list")
        browser.expect(f"[...document.querySelectorAll('tbody a')].some(a=>a.textContent==='{OWNER_NAME}')", "assessor link")
        profile = browser.js("document.querySelector('tbody a').getAttribute('href')")
        assessor_uuid = profile.split("/")[-1]
        browser.click("tbody a")
        browser.visible("Surveillance history")
        for label in (FIRST_ZED, SECOND_ZED, "Aurangabad verified"):
            browser.visible(label)
        browser.go("/audit-projects/new")
        fill_fields(browser, {"name": PROJECT, "client_name": CLIENT, "project_type": "ZED Surveillance", "project_code": "REL-ZED"})
        browser.click(f'[name="assessor_ids"][value="{assessor_uuid}"]')
        browser.button("Create project")
        browser.expect("/^\\/audit-projects\\/[a-f0-9-]{36}$/.test(location.pathname)", "project created")
        project = browser.js("location.pathname")
        browser.visible(OWNER_NAME, "tbody")

        print("13-14 Payable, partial payment, balance and final payment")
        browser.click('a[href^="/payments?project="]')
        browser.button("Set payable")
        browser.fill('[name="total_amount"]', "1500")
        browser.button("Set total payable", "[role=dialog]")
        browser.visible("Payable updated.")
        record_payment(browser, "500", "REL-PAID-1", "1,000.00", "Partially Paid")
        record_payment(browser, "1000", "REL-PAID-2", "0.00", "Paid")
        browser.button("History")
        browser.visible("REL-PAID-1", "[role=dialog]")
        browser.visible("REL-PAID-2", "[role=dialog]")
        browser.click('[aria-label="Close dialog"]')

        print("15 PDF preview, invoice issuance and real PDF download")
        browser.go("/bills/new")
        browser.fill('input[autocomplete="organization"]', CLIENT)
        browser.fill('.invoice-entry input[type="number"]', "1500")
        browser.expect("!!document.querySelector('iframe[title=\"Invoice PDF preview\"]')", "PDF preview")
        browser.button("Generate invoice")
        browser.expect("/^\\/bills\\/[a-f0-9-]{36}$/.test(location.pathname)", "issued invoice")
        invoice = browser.js("location.pathname")
        browser.expect("!!document.querySelector('a[href$=\"?download=true\"]')", "PDF download link")
        pdf_route = browser.js("document.querySelector('a[href$=\"?download=true\"]').getAttribute('href')")
        browser.click('a[href$="?download=true"]')
        content = downloaded(tmp_path, "*.pdf").read_bytes()
        assert content.startswith(b"%PDF-") and b"%%EOF" in content[-80:]
        pdf_hash = sha256(content).hexdigest()

        print("16 An assessor-filtered Excel export downloaded through the browser")
        browser.go("/reports")
        browser.expect("!!document.querySelector('.reports-form select option[value=\"individual-assessor\"]')", "report types")
        browser.fill(".reports-form label:first-child select", "individual-assessor")
        browser.expect(f"!!document.querySelector('.reports-form select option[value=\"{assessor_uuid}\"]')", "report assessor option")
        browser.fill(".reports-form select:has(option[value='" + assessor_uuid + "'])", assessor_uuid)
        browser.button("Download Excel")
        workbook = load_workbook(downloaded(tmp_path, "*.xlsx"), read_only=True)
        try:
            values = {str(cell) for sheet in workbook for row in sheet.values for cell in row if cell is not None}
            assert {FIRST_ZED, SECOND_ZED, OWNER_ID, "Aurangabad verified"} <= values
            assert OTHER_ID not in values
        finally:
            workbook.close()

        print("19 Restart FastAPI without resetting the database")
        stack.restart()
        assert status(browser, "/api/v1/auth/me") == 200
        browser.go(profile)
        browser.visible(FIRST_ZED)
        browser.visible(SECOND_ZED)
        assert digest(browser, original_path) == original_hash
        browser.go(project)
        browser.visible(PROJECT)
        browser.click('a[href^="/payments?project="]')
        browser.visible("Paid", '[data-label="Status"]')
        browser.go(invoice)
        browser.visible(CLIENT)
        assert digest(browser, pdf_route) == pdf_hash
