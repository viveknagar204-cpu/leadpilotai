"""Full browser journey across every phase. Run via e2e/run.sh."""
from playwright.sync_api import sync_playwright, expect

BASE = "http://localhost:3000"
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1360, "height": 900}, accept_downloads=True)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
    nav = lambda name: pg.get_by_role("link", name=name, exact=True).click()

    # ---- Phase 1: account + import
    pg.goto(f"{BASE}/login")
    pg.get_by_role("button", name="New here? Create a workspace").click()
    pg.get_by_label("Organization name").fill("Northwind Software"); pg.get_by_label("Your name").fill("Asha Verma")
    pg.get_by_label("Work email").fill("asha@northwind-soft.com"); pg.get_by_label("Password").fill("a-long-passphrase-1")
    pg.get_by_role("button", name="Create workspace").click()
    expect(pg.get_by_role("heading", name="No leads yet")).to_be_visible()

    # ---- Phase 2: connect Google Places, run discovery
    nav("Integrations")
    card = pg.locator("section", has=pg.get_by_role("heading", name="Google Places API"))
    expect(card.get_by_text("Not connected")).to_be_visible()
    card.get_by_label("API key").fill("AIza-e2e-key-12345")
    card.get_by_role("button", name="Save").click()
    expect(card.get_by_text("Configured")).to_be_visible()
    card.get_by_role("button", name="Test connection").click()
    expect(card.get_by_text("Connected", exact=True)).to_be_visible()

    nav("Discovery")
    pg.get_by_label("Campaign name").fill("Indore dental"); pg.get_by_label("Cities").fill("Indore"); pg.get_by_label("Industries").fill("dental clinic")
    pg.get_by_role("button", name="Create campaign").click()
    pg.get_by_role("button", name="Run now").click()
    expect(pg.get_by_text("Completed")).to_be_visible()
    pg.screenshot(path="/tmp/f1_discovery.png")

    nav("Find leads")
    expect(pg.get_by_role("link", name="E2E Fixture Dental Care")).to_be_visible()
    expect(pg.locator("tbody tr").first.get_by_text("Business verified")).to_be_visible()   # earned from provider status
    pg.get_by_role("link", name="E2E Fixture Dental Care").click()

    # ---- Phase 3: analysis (site does not resolve -> honest 'unreachable', never 'verified')
    pg.get_by_role("tab", name="Intelligence").click()
    expect(pg.get_by_text("has not been analysed yet")).to_be_visible()
    pg.get_by_role("button", name="Analyse this lead").click()
    expect(pg.get_by_role("heading", name="Lead score")).to_be_visible()
    expect(pg.get_by_role("heading", name="Website development")).to_be_visible()
    expect(pg.get_by_text("could not be reached").first).to_be_visible()
    pg.screenshot(path="/tmp/f2_intelligence.png", full_page=True)
    pg.get_by_role("tab", name="Details").click()
    expect(pg.get_by_text("Reachability: Unreachable")).to_be_visible()

    # ---- Phase 4: CRM
    pg.get_by_role("tab", name="CRM").click()
    pg.get_by_label("Deal title").fill("Website rebuild"); pg.get_by_label("Value").fill("150000")
    pg.get_by_role("button", name="Add deal").click()
    expect(pg.get_by_text("INR 150,000").first).to_be_visible()
    pg.get_by_placeholder("What happened?").fill("Intro call booked"); pg.get_by_role("button", name="Log activity").click()
    expect(pg.get_by_text("Intro call booked")).to_be_visible()

    # ---- Phase 5/6: compose, then prove sending is blocked until compliance is satisfied
    pg.get_by_role("tab", name="Outreach").click()
    pg.get_by_label("Language").select_option("fr")
    pg.get_by_role("button", name="Generate preview").click()
    expect(pg.get_by_role("textbox", name="Message")).to_contain_text("remarqué")
    pg.get_by_role("button", name="Save as draft").click()
    pg.get_by_role("link", name="Draft saved. Review it under Outreach.").click()
    expect(pg.get_by_text("Draft", exact=True).first).to_be_visible()
    pg.get_by_role("button", name="Approve", exact=True).click()
    pg.get_by_role("button", name="Send 1 approved").click()
    expect(pg.get_by_text("not activated").first).to_be_visible()          # country gate
    pg.screenshot(path="/tmp/f3_blocked.png", full_page=True)

    nav("Compliance"); pg.get_by_role("tab", name="Countries").click()
    ind = pg.locator("section", has=pg.get_by_role("heading", name="India"))
    expect(ind.get_by_text("Not activated")).to_be_visible()
    ind.get_by_label("Reviewed by").fill("R. Counsel"); ind.get_by_label("Review note").fill("Reviewed with outside counsel")
    ind.get_by_label("I confirm these rules have been reviewed for legal suitability.").check()
    ind.get_by_role("button", name="Activate country").click()
    expect(ind.get_by_text("Active, reviewed by R. Counsel")).to_be_visible()

    # emergency stop
    nav("Outreach")
    pg.get_by_role("button", name="Emergency stop").click(); pg.get_by_role("button", name="Stop everything").click()
    expect(pg.get_by_text("Emergency stop is active. Nothing can be sent.")).to_be_visible()
    pg.get_by_role("button", name="Resume outreach").click()
    expect(pg.get_by_role("button", name="Emergency stop")).to_be_visible()

    # ---- analytics + export + pipeline
    nav("Analytics")
    expect(pg.get_by_role("heading", name="Leads by country")).to_be_visible()
    with pg.expect_download() as dl:
        pg.get_by_role("button", name="Export CSV").click()
    assert dl.value.suggested_filename == "leads.csv"
    pg.screenshot(path="/tmp/f4_analytics.png", full_page=True)
    nav("CRM")
    expect(pg.get_by_role("region", name="Analyzed")).to_be_visible()
    nav("AI intelligence"); expect(pg.get_by_role("link", name="E2E Fixture Dental Care")).to_be_visible()
    pg.get_by_role("tab", name="Website audits").click(); expect(pg.get_by_text("Unreachable")).to_be_visible()
    nav("Overview"); expect(pg.get_by_role("heading", name="Verification ledger")).to_be_visible()
    pg.wait_for_timeout(800); pg.screenshot(path="/tmp/f5_overview.png", full_page=True)

    # session survives reload; sign out works
    pg.reload(); expect(pg.get_by_role("heading", name="Overview")).to_be_visible()
    pg.get_by_role("button", name="Sign out").click(); expect(pg).to_have_url(f"{BASE}/login")
    real = [e for e in errors if "favicon" not in e and "401" not in e]  # 401 = expected signed-out session probe
    print("JS ERRORS:", real)
    assert not real
    b.close()
print("FULL E2E OK")
