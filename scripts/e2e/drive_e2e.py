"""Browser E2E smoke for /drive and the farmer booking gate (Chrome headless via CDP).

Usage: python scripts/e2e/drive_e2e.py <repo_root> <output_dir>   (needs Google Chrome, websockets, httpx)
Starts a throwaway backend (temp SQLite DB, local private storage), drives the real pages at
360px, and writes screenshots to <output_dir>. Never touches production."""
import asyncio, base64, datetime as dt, io, json, os, shutil, socket, subprocess, sys, tempfile, time, uuid
from pathlib import Path

import websockets
import httpx

REPO = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
SECRET = "e2e-" + uuid.uuid4().hex + uuid.uuid4().hex
work = Path(tempfile.mkdtemp(prefix="drive-e2e-"))

env = dict(os.environ)
env.update({
    "DATABASE_URL": f"sqlite:///{(work / 'e2e.db').as_posix()}",
    "SERVER_SESSION_SECRET": SECRET, "DRIVER_DOCS_STORAGE": "local", "DRIVER_DOCS_DIR": str(work / "docs"),
    "ENVIRONMENT": "development", "ALLOWED_ORIGINS": BASE, "SUPABASE_JWKS_URL": "https://example.invalid/jwks",
})
for k in ("VERCEL", "VERCEL_ENV", "SUPABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY", "ADMIN_MFA_REQUIRED"):
    env.pop(k, None)

sys.path.insert(0, str(REPO / "backend"))
import jwt  # noqa: E402
from PIL import Image  # noqa: E402


def tok(sub, phone=None, aal2=False):
    c = {"sub": sub, "aud": "authenticated", "iss": "agro-ai-local", "exp": int(time.time()) + 3600, "email": f"{sub}@example.com"}
    if phone: c["phone"] = phone
    if aal2: c["aal"] = "aal2"
    return jwt.encode(c, SECRET, algorithm="HS256")


def make_files():
    files = {}
    for name, color in [("photo", (40, 120, 60)), ("doc", (230, 230, 230))]:
        p = work / f"{name}.png"; Image.new("RGB", (120, 90), color).save(p); files[name] = str(p)
    return files


FUTURE = (dt.date.today() + dt.timedelta(days=400)).isoformat()


class CDP:
    def __init__(self, ws):
        self.ws, self.n, self.pending, self.events = ws, 0, {}, []

    async def reader(self):
        async for raw in self.ws:
            m = json.loads(raw)
            if "id" in m and m["id"] in self.pending:
                self.pending.pop(m["id"]).set_result(m)
            else:
                self.events.append(m)

    async def send(self, method, **params):
        self.n += 1
        fut = asyncio.get_event_loop().create_future()
        self.pending[self.n] = fut
        await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        m = await asyncio.wait_for(fut, 30)
        if "error" in m:
            raise RuntimeError(f"{method}: {m['error']}")
        return m.get("result", {})

    async def js(self, expr):
        r = await self.send("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if r.get("exceptionDetails"):
            raise RuntimeError("JS error: " + json.dumps(r["exceptionDetails"])[:400])
        return r.get("result", {}).get("value")

    async def wait(self, expr, timeout=15, what=""):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if await self.js(expr):
                    return
            except RuntimeError:
                pass
            await asyncio.sleep(0.2)
        raise TimeoutError(f"timed out waiting for: {what or expr}")

    async def shot(self, name):
        r = await self.send("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        (OUT / f"{name}.png").write_bytes(base64.b64decode(r["data"]))

    async def set_file(self, selector, path):
        doc = await self.send("DOM.getDocument", depth=-1)
        q = await self.send("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector=selector)
        assert q["nodeId"], f"no node for {selector}"
        await self.send("DOM.setFileInputFiles", files=[path], nodeId=q["nodeId"])


async def fill(c, values):
    for sel, v in values.items():
        await c.js(f"(()=>{{const e=document.querySelector({json.dumps(sel)}); e.value={json.dumps(v)}; e.dispatchEvent(new Event('input',{{bubbles:true}})); e.dispatchEvent(new Event('change',{{bubbles:true}})); return true}})()")


async def click(c, sel):
    await c.js(f"(()=>{{const e=document.querySelector({json.dumps(sel)}); if(!e) throw new Error('missing '+{json.dumps(sel)}); e.click(); return true}})()")


async def upload(c, input_id, path):
    before = await c.js(f"(document.querySelector('label[for=\"{input_id}\"]')||{{}}).textContent||''")
    await c.set_file(f"#{input_id}", path)
    await c.wait(f"(()=>{{const l=document.querySelector('label[for=\"{input_id}\"]'); return l && l.textContent.trim()==='Replace'}})()",
                 20, f"upload of {input_id} (was {before!r})")


async def main():
    files = make_files()
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"],
                           cwd=str(REPO / "backend"), env=env, stdout=open(work / "server.log", "w"), stderr=subprocess.STDOUT)
    chrome_dir = work / "chrome"
    chrome = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9333", f"--user-data-dir={chrome_dir}",
                               "--no-first-run", "--disable-extensions", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = []
    try:
        for _ in range(120):
            try:
                if httpx.get(BASE + "/api/health", timeout=1).status_code == 200: break
            except Exception: pass
            time.sleep(0.5)
        else:
            raise SystemExit("server did not start:\n" + (work / "server.log").read_text()[-2000:])
        for _ in range(60):
            try:
                tabs = httpx.get("http://127.0.0.1:9333/json", timeout=1).json(); break
            except Exception: time.sleep(0.3)
        page = [t for t in tabs if t.get("type") == "page"][0]

        # staff: one super admin (so dev bootstrap can't promote anyone) + one reviewer
        admin_uid = "e2e-admin-" + uuid.uuid4().hex[:6]
        httpx.get(BASE + "/api/auth/me", headers={"Authorization": "Bearer " + tok(admin_uid, aal2=True)})
        httpx.get(BASE + "/api/admin/drivers", headers={"Authorization": "Bearer " + tok(admin_uid, aal2=True)})  # dev bootstrap → super admin
        AH = {"Authorization": "Bearer " + tok(admin_uid, aal2=True)}

        driver_uid = "farmer_" + uuid.uuid4().hex[:8]
        driver_tok = tok(driver_uid, phone="9876512345")

        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=50_000_000) as ws:
            c = CDP(ws); reader = asyncio.create_task(c.reader())
            await c.send("Page.enable"); await c.send("Runtime.enable"); await c.send("DOM.enable"); await c.send("Network.enable")
            await c.send("Emulation.setDeviceMetricsOverride", width=360, height=780, deviceScaleFactor=2, mobile=True)

            # 1. landing (signed out)
            await c.send("Page.navigate", url=BASE + "/drive")
            await c.wait("document.querySelector('h1') && document.querySelector('h1').textContent.includes('Drive with Agro AI')", what="landing")
            overflow = await c.js("document.documentElement.scrollWidth > window.innerWidth")
            results.append(("landing renders at 360px without horizontal scroll", not overflow))
            await c.shot("01_landing_360")

            # 2. signed-in → wizard
            await c.js(f"localStorage.setItem('agro_access_token', {json.dumps(driver_tok)}); true")
            await c.send("Page.navigate", url=BASE + "/drive#/apply")
            await c.wait("!!document.getElementById('full_name')", what="wizard step 1")
            await fill(c, {"#full_name": "Ravi Kumar", "#dob": "1990-05-04", "#address_line": "12 Main Road",
                           "#village": "Hosahalli", "#district": "Mandya", "#pincode": "571401", "#experience": "8"})
            await c.js("document.querySelector('input[name=lang][value=Kannada]').checked=true; true")
            await upload(c, "up_profile_photo_x_x", files["photo"])
            await c.shot("02_step1_360")
            # uploading re-renders the form: re-fill anything not yet saved before Next
            await fill(c, {"#full_name": "Ravi Kumar", "#dob": "1990-05-04", "#address_line": "12 Main Road",
                           "#village": "Hosahalli", "#district": "Mandya", "#pincode": "571401", "#experience": "8"})
            await c.js("document.querySelector('input[name=lang][value=Kannada]').checked=true; true")
            await click(c, "#wzNext")
            await c.wait("!!document.getElementById('lic_no')", what="step 2")

            await fill(c, {"#lic_no": "KA11 20100012345", "#lic_exp": FUTURE})
            await c.js("document.querySelector('input[name=lic_class][value=LMV]').checked=true; true")
            await click(c, "#wzNext")  # save licence first so it survives upload re-render
            await c.wait("!!document.getElementById('vf_type')", what="step 3")
            await click(c, "#wzBack")
            await c.wait("!!document.getElementById('lic_no')", what="back to step 2")
            await upload(c, "up_driving_licence_x_front", files["doc"])
            await upload(c, "up_driving_licence_x_back", files["doc"])
            await click(c, "#wzNext")
            await c.wait("!!document.getElementById('vf_type')", what="step 3 again")

            await fill(c, {"#vf_type": "pickup", "#vf_reg": "ka-11-ab-1234", "#vf_mm": "Mahindra Bolero Pickup", "#vf_year": "2021",
                           "#vf_cap": "1500", "#vf_body": "open", "#vf_ins": FUTURE, "#vf_fit": FUTURE, "#vf_per": FUTURE})
            await click(c, "#saveVehicle")
            await c.wait("document.body.textContent.includes('KA11AB1234')", what="vehicle saved")
            vid = await c.js("document.querySelector('[data-edit-vehicle]').getAttribute('data-edit-vehicle')")
            for t_, side in [("rc", "x"), ("insurance", "x"), ("fitness", "x"), ("permit", "x"), ("vehicle_photo", "front"), ("vehicle_photo", "side")]:
                await upload(c, f"up_{t_}_{vid}_{side}", files["photo"] if t_ == "vehicle_photo" else files["doc"])
            await c.shot("03_vehicle_360")
            await click(c, "#wzNext")
            await c.wait("!!document.getElementById('a_dist_0')", what="step 4")
            map_soon = await c.js("!!document.querySelector('.coming-soon')")
            results.append(("map slot shows 'coming soon' (no fake map)", map_soon))
            await fill(c, {"#a_dist_0": "Mandya", "#a_pins_0": "571401, 571402"})
            await c.js("document.querySelector('input[name=goods][value=vegetables]').checked=true; true")
            await click(c, "#wzNext")
            await c.wait("!!document.getElementById('upi')", what="step 5")
            await fill(c, {"#aadhaar_last4": "4321", "#upi": "ravi.k@okaxis"})
            await click(c, "#wzNext")
            await c.wait("!!document.getElementById('submitApp')", what="step 6")
            enabled = await c.js("!document.getElementById('submitApp').disabled")
            results.append(("review step: everything complete, submit enabled", enabled))
            await c.shot("04_review_360")
            for k in ("declaration", "terms", "privacy", "background"):
                await c.js(f"document.getElementById('c_{k}').checked=true; true")
            await click(c, "#submitApp")
            await c.wait("location.hash==='#/status' && document.body.textContent.includes('Submitted')", 20, "status after submit")
            await c.shot("05_status_submitted_360")
            results.append(("status page shows Submitted", True))

            # 3. admin reviews & approves via the real admin API
            me = httpx.get(BASE + "/api/drivers/me", headers={"Authorization": "Bearer " + driver_tok}).json()
            pid = me["profile"]["id"]
            assert httpx.post(f"{BASE}/api/admin/drivers/{pid}/decision", headers=AH, json={"decision": "start_review"}).status_code == 200
            detail = httpx.get(f"{BASE}/api/admin/drivers/{pid}", headers=AH).json()
            for d in detail["documents"]:
                assert httpx.post(f"{BASE}/api/admin/drivers/documents/{d['id']}/review", headers=AH, json={"decision": "approve"}).status_code == 200
            for v in detail["vehicles"]:
                assert httpx.post(f"{BASE}/api/admin/drivers/vehicles/{v['id']}/review", headers=AH, json={"decision": "approve"}).status_code == 200
            check = {k["key"]: True for k in detail["admin"]["approval_checklist"]}
            r = httpx.post(f"{BASE}/api/admin/drivers/{pid}/decision", headers=AH, json={"decision": "approve", "checklist": check})
            results.append(("admin approves via API", r.status_code == 200 and r.json()["status"] == "approved"))

            await c.send("Page.navigate", url=BASE + "/drive#/status")
            await c.send("Page.reload")
            await c.wait("document.body.textContent.includes('You are verified')", 15, "approved status")
            await c.shot("06_status_approved_360")
            results.append(("driver sees Approved + verified note", True))

            # 4. farmer website: logistics shows install gate + waitlist
            farmer_tok = tok("farmer_" + uuid.uuid4().hex[:8], phone="9876598765")
            farmer_id = jwt.decode(farmer_tok, options={"verify_signature": False})["sub"]
            await c.js(f"localStorage.setItem('agro_access_token', {json.dumps(farmer_tok)}); localStorage.setItem('kisanToken', {json.dumps(farmer_tok)}); localStorage.setItem('kisanAuth','true'); localStorage.setItem('kisanUser', JSON.stringify({{id:{json.dumps(farmer_id)}, name:'Test Farmer', phone:'9876598765'}})); localStorage.setItem('agroAiSession', JSON.stringify({{signedIn:true, isGuest:false, role:'farmer', method:'phone', phone:'9876598765', google:null, token:{json.dumps(farmer_tok)}, userId:{json.dumps(farmer_id)}, name:'Test Farmer'}})); localStorage.setItem('agroAiProfile', JSON.stringify({{name:'Test Farmer', phone:'9876598765', district:'Mandya', state:'Karnataka', village:'Hosahalli', crops:['Ragi'], language:'en'}})); true")
            await c.send("Page.navigate", url=BASE + "/")
            await c.wait("typeof window.go==='function' && !!window.AgroFeatureAccess", 25, "home page app")
            try:
                await c.wait("[...document.querySelectorAll('.view')].some(v=>getComputedStyle(v).display!=='none')", 25, "home app finished starting")
            except TimeoutError:
                await c.shot("07a_home_not_ready")
                state = await c.js("({body: document.body.className, splash: (document.getElementById('splashScreen')||{}).style ? document.getElementById('splashScreen').style.display : null, shown: [...document.querySelectorAll('body *')].filter(e=>e.id && getComputedStyle(e).display!=='none' && e.getBoundingClientRect().height>200).slice(0,8).map(e=>e.id)})")
                print("HOME STATE", state)
                bad=[(e["params"]["response"]["status"], e["params"]["response"]["url"][-90:]) for e in c.events if e.get("method")=="Network.responseReceived" and e["params"]["response"]["status"]>=400]
                print("HTTP>=400:", bad[-15:])
                raise
            await c.js("window.go('logistics'); true")
            await c.wait("document.getElementById('appOnlyBody') && document.getElementById('appOnlyBody').textContent.includes('Booking transport is available in the Agro AI app')", 10, "gate")
            vis = await c.js("""(()=>{const b=document.getElementById('appOnlyBody'); const sec=b.closest('section');
              const r=b.getBoundingClientRect(); const views=[...document.querySelectorAll('.view')].filter(v=>getComputedStyle(v).display!=='none').map(v=>v.dataset.view);
              const auth=[...document.querySelectorAll('.auth-view')].filter(v=>getComputedStyle(v).display!=='none').map(v=>v.id||v.className);
              return {secDisplay:getComputedStyle(sec).display, w:r.width, h:r.height, top:r.top, visibleViews:views, visibleAuth:auth, hash:location.hash};})()""")
            print("GATE DIAG", vis)
            await c.js("document.getElementById('appOnlyBody').scrollIntoView({block:'start'}); true")
            results.append(("gate is actually visible (has size)", bool(vis and vis.get('h', 0) > 50 and vis.get('secDisplay') != 'none')))
            no_store_btn = await c.js("!document.querySelector('#appOnlyBody a[href*=\"play.google.com\"]')")
            results.append(("web gate shown; no Play link while URL unset", no_store_btn))
            await click(c, "#logisticsNotifyBtn")
            await c.wait("document.getElementById('logisticsNotifyMsg').textContent.length>0", 10, "notify result")
            msg = await c.js("document.getElementById('logisticsNotifyMsg').textContent")
            results.append((f"notify-me writes to waitlist ({msg!r})", "notify" in msg.lower() or "list" in msg.lower()))
            await c.shot("07_farmer_gate_360")

            errs = [e for e in c.events if e.get("method") == "Runtime.exceptionThrown"]
            drive_errs = [e for e in errs if "/js/driver/" in json.dumps(e) or "feature-access" in json.dumps(e)]
            results.append((f"no uncaught JS errors from driver/gate scripts ({len(drive_errs)})", not drive_errs))
            if errs:
                (OUT / "page_errors.json").write_text(json.dumps(errs, indent=1)[:20000])
            reader.cancel()

        wl = httpx.get(BASE + "/api/admin/drivers/waitlist.csv", headers=AH)
        results.append(("waitlist CSV contains the farmer", "+919876598765" in wl.text))
    finally:
        chrome.terminate(); srv.terminate()
        try: chrome.wait(10); srv.wait(10)
        except Exception: pass
        log = (work / "server.log").read_text(errors="ignore")
        (OUT / "server_tail.log").write_text(log[-6000:])
        shutil.rmtree(work, ignore_errors=True)
    ok = all(r for _, r in results)
    for name, r in results:
        print(("PASS " if r else "FAIL ") + name)
    print("ALL PASS" if ok else "SOME FAILED")
    sys.exit(0 if ok else 1)


asyncio.run(main())
