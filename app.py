"""RateAnalyser - Streamlit app
Run:  streamlit run app.py

Optional configuration (env vars or .streamlit/secrets.toml):
  CUSTOMER_NAME, LDAP_SERVER, LDAP_DOMAIN, DEMO_LOGIN (true/false),
  IFOUNDRY_URL, IFOUNDRY_TOKEN
"""
import html
import io
import os
import xml.etree.ElementTree as ET
from datetime import datetime

import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="RateAnalyser", page_icon="📊", layout="wide", initial_sidebar_state="expanded")


def cfg(key, default=""):
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.getenv(key, default)


CUSTOMER = cfg("CUSTOMER_NAME", "CustomerName")

# --------------------------------------------------------------------------
# Product configuration (add products / plans / factors here)
# factor tuple: (label, xml_tag, master_table, master_column)
# --------------------------------------------------------------------------
PRODUCTS = {
    "Motor": {
        "plans": ["TPL", "Comprehensive"],
        "masters": {
            "Car Details": pd.DataFrame({
                "Body Name": ["Sedan", "SUV", "Hatchback"],
                "Body Code": ["SED", "SUV", "HAT"],
                "Make Name": ["Toyota", "Hyundai", "Kia"],
                "Make Code": ["TOY", "HYU", "KIA"],
                "Model Name": ["Camry", "Tucson", "Rio"],
                "Model Code": ["CAM", "TUC", "RIO"],
            }),
            "User Details": pd.DataFrame({
                "Postal City": ["Riyadh", "Jeddah", "Dammam"],
                "Postal Code": ["11564", "21589", "32241"],
                "Postal Region": ["Central", "Western", "Eastern"],
            }),
        },
        "factors": [
            ("Body Name", "BodyName", "Car Details", "Body Name"),
            ("Postal City", "PostalCity", "User Details", "Postal City"),
            ("Make Name", "MakeName", "Car Details", "Make Name"),
            ("Postal Code", "PostalCode", "User Details", "Postal Code"),
            ("Model Name", "ModelName", "Car Details", "Model Name"),
            ("Postal Region", "PostalRegion", "User Details", "Postal Region"),
        ],
    },
    "Home": {
        "plans": ["Silver", "Gold"],
        "masters": {
            "Property Details": pd.DataFrame({
                "Property Type": ["Villa", "Apartment"],
                "Property Code": ["VIL", "APT"],
                "Construction": ["Concrete", "Steel"],
                "Construction Code": ["CON", "STL"],
            }),
            "User Details": pd.DataFrame({
                "Postal City": ["Riyadh", "Jeddah"],
                "Postal Code": ["11564", "21589"],
                "Postal Region": ["Central", "Western"],
            }),
        },
        "factors": [
            ("Property Type", "PropertyType", "Property Details", "Property Type"),
            ("Postal City", "PostalCity", "User Details", "Postal City"),
            ("Construction", "Construction", "Property Details", "Construction"),
            ("Postal Code", "PostalCode", "User Details", "Postal Code"),
            ("Postal Region", "PostalRegion", "User Details", "Postal Region"),
        ],
    },
}

STEPS = ["Plan", "Master data", "Factors", "Result"]

# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------
ss = st.session_state
for k, v in {
    "user": None, "page": "home", "product": None, "plan": None,
    "masters": {}, "validated": False, "factors": {}, "result": None,
    "mode": "Local demo rating", "url": cfg("IFOUNDRY_URL"),
    "token": cfg("IFOUNDRY_TOKEN"), "timeout": 30, "verify_ssl": True,
    "content_type": "application/xml", "ver": {},
}.items():
    ss.setdefault(k, v)


def go(page):
    ss.page = page
    st.rerun()


def reset_analysis():
    ss.update(product=None, plan=None, masters={}, base={}, ver={},
              validated=False, factors={}, result=None)


# --------------------------------------------------------------------------
# Auth (LDAP / AD)
# --------------------------------------------------------------------------
def authenticate(username, password):
    server, domain = cfg("LDAP_SERVER"), cfg("LDAP_DOMAIN")
    if server:
        try:
            from ldap3 import Server, Connection, NTLM
            conn = Connection(Server(server), user=f"{domain}\\{username}",
                              password=password, authentication=NTLM)
            return bool(conn.bind())
        except Exception as e:
            st.error(f"Directory error: {e}")
            return False
    # No LDAP configured -> demo mode (any non-empty credentials)
    return cfg("DEMO_LOGIN", "true").lower() == "true" and bool(username and password)


BASE_CSS = """
<style>
html, body, [class*="stApp"] { font-family: 'Inter', 'Segoe UI', system-ui, sans-serif; }
.stApp { background: #f4f6fa; }
[data-testid="stHeader"] { background: #0c2a5c; height: 56px; }
[data-testid="stToolbar"], [data-testid="stDecoration"], footer { display: none !important; }
[data-testid="stHeader"]::before {
  content: "RateAnalyser - __CUSTOMER__"; color: #fff; font-weight: 700; font-size: 15px;
  position: absolute; left: 56px; top: 18px; }
[data-testid="stHeader"]::after {
  content: "__USER_LABEL__"; color: #fff; font-size: 12px; position: absolute; right: 24px; top: 17px;
  padding: 3px 10px 3px 10px; border-radius: 14px; background: rgba(255,255,255,.12); }
[data-testid="stHeader"] button, [data-testid="stHeader"] svg { color: #fff !important; }
.block-container { padding: 84px 40px 40px 40px; max-width: 1180px; margin-left: 0; }
h1, h2, h3, h4 { color: #0c2a5c !important; letter-spacing: -.01em; }
.crumb { font-size: 12px; color: #4b5668; margin-bottom: 0; }
.ptitle { font-size: 30px; font-weight: 800; color: #0c2a5c; margin: 0 0 14px 0; line-height: 1.15; }
.card-title { font-size: 16px; font-weight: 700; color: #0c2a5c; margin: 0 0 4px 0; }
.card-sub { font-size: 12.5px; color: #4b5668; margin-bottom: 10px; }
[class*="st-key-card"] { background: #fff; border: 1px solid #dde2ea; border-radius: 10px; padding: 18px 20px; }
/* buttons */
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
  background: #0b63e0; border: 1px solid #0b63e0; color: #fff; font-weight: 600; border-radius: 6px; }
[data-testid="stBaseButton-primary"]:hover { background: #0a54bd; border-color: #0a54bd; color: #fff; }
[data-testid="stBaseButton-secondary"], [data-testid="stPopover"] button, [data-testid="stDownloadButton"] button {
  background: #fff; border: 1px solid #0b63e0; color: #0b63e0; font-weight: 600; border-radius: 6px; }
[data-testid="stBaseButton-secondary"]:hover, [data-testid="stDownloadButton"] button:hover {
  background: #eef4ff; border-color: #0b63e0; color: #0b63e0; }
/* stepper */
.stepper { display: flex; align-items: center; gap: 8px; margin: 4px 0 18px 0; font-size: 13px; color: #4b5668; }
.stepper .c { width: 22px; height: 22px; border-radius: 50%; display: inline-flex; align-items: center;
  justify-content: center; font-size: 11px; font-weight: 700; border: 1.5px solid #b8c1d1; color: #6b7587; background:#fff; }
.stepper .done .c, .stepper .active .c { background: #0b63e0; border-color: #0b63e0; color: #fff; }
.stepper .active { color: #0b63e0; font-weight: 700; }
.stepper .s { display: inline-flex; align-items: center; gap: 6px; }
.stepper .ln { width: 36px; height: 2px; background: #cfd6e3; }
/* tables */
table.ra { width: 100%; border-collapse: collapse; font-size: 13px; }
table.ra th { background: #e8eef9; color: #0c2a5c; text-align: left; padding: 8px 10px; font-weight: 700; }
table.ra td { padding: 8px 10px; border-bottom: 1px solid #edf0f5; color: #1c2536; }
.premium-label { font-size: 12.5px; color: #4b5668; }
.premium { font-size: 40px; font-weight: 800; color: #0c2a5c; line-height: 1.1; }
.badge-ok { color: #12794a; background: #e3f6ec; border-radius: 6px; padding: 7px 12px; font-weight: 600; font-size: 13px; display: inline-block; }
[data-testid="stForm"] { background: #fff; border: 1px solid #dde2ea; border-radius: 10px; padding: 22px; }
[data-testid="stCode"] pre { font-size: 12px; }
</style>
"""

LOGIN_CSS = """
<style>
[data-testid="stHeader"] { background: transparent; }
[data-testid="stHeader"]::before, [data-testid="stHeader"]::after { content: none; }
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] { display: none; }
.block-container { max-width: 100%; padding-top: 22vh; }
.login-left { position: fixed; left: 0; top: 0; width: 50vw; height: 100vh; background: #0c2a5c;
  display: flex; flex-direction: column; justify-content: center; padding: 0 64px; z-index: 0; }
.login-left h1 { color: #fff !important; font-size: 40px; font-weight: 800; margin: 0 0 12px 0; }
.login-left p { color: #dbe5f7; font-size: 15px; max-width: 360px; line-height: 1.5; margin: 0; }
.login-note { font-size: 11.5px; color: #4b5668; margin-top: 12px; }
</style>
"""


def inject_css():
    if ss.user:
        label = f"[{ss.user}]".replace('"', "")
        st.markdown(BASE_CSS.replace("__CUSTOMER__", CUSTOMER.replace('"', ""))
                    .replace("__USER_LABEL__", "\\\\1F464  " + label), unsafe_allow_html=True)
    else:
        st.markdown(BASE_CSS.replace("__CUSTOMER__", "").replace("__USER_LABEL__", ""),
                    unsafe_allow_html=True)
        st.markdown(LOGIN_CSS, unsafe_allow_html=True)


# --------------------------------------------------------------------------
# XML + rating
# --------------------------------------------------------------------------
def build_xml(product, plan, factors):
    root = ET.Element("RatingRequest")
    ET.SubElement(root, "Product").text = product
    ET.SubElement(root, "Plan").text = plan
    for label, tag, *_ in PRODUCTS[product]["factors"]:
        ET.SubElement(root, tag).text = str(factors.get(label) or "")
    ET.indent(root)
    return ET.tostring(root, encoding="unicode")


def mock_rate(product, plan, f):
    base = {"TPL": 1000, "Comprehensive": 2500, "Silver": 800, "Gold": 1500}.get(plan, 1000)
    body = {"Sedan": 1.0, "SUV": 1.25, "Hatchback": 0.9, "Villa": 1.3, "Apartment": 1.0}
    region = {"Central": 1.1, "Western": 1.05, "Eastern": 1.0}
    b = body.get(f.get("Body Name") or f.get("Property Type"), 1.0)
    r = region.get(f.get("Postal Region"), 1.0)
    net = round(base * b * r, 2)
    vat = round(net * 0.15, 2)
    return {
        "premium": round(net + vat, 2),
        "others": [("Base rate", base), ("Body/Property loading", b),
                   ("Region loading", r), ("Net premium", net), ("VAT 15%", vat)],
        "raw": "(local demo rating - no external call)",
    }


def call_service(xml_str):
    headers = {"Content-Type": ss.content_type, "Accept": "application/xml"}
    if ss.token:
        headers["Authorization"] = f"Bearer {ss.token}"
    resp = requests.post(ss.url, data=xml_str.encode("utf-8"), headers=headers,
                         timeout=ss.timeout, verify=ss.verify_ssl)
    resp.raise_for_status()
    raw = resp.text
    premium, others = None, []
    try:
        root = ET.fromstring(raw)
        for el in root.iter():
            if len(el) == 0 and (el.text or "").strip():
                tag = el.tag.split("}")[-1]
                if premium is None and tag.lower() in ("premium", "totalpremium", "finalpremium"):
                    premium = el.text.strip()
                else:
                    others.append((tag, el.text.strip()))
    except ET.ParseError:
        others.append(("Response (non-XML)", raw[:500]))
    return {"premium": premium if premium is not None else "n/a", "others": others, "raw": raw}


# --------------------------------------------------------------------------
# Exports
# --------------------------------------------------------------------------
def export_excel(res):
    buf = io.BytesIO()
    sel = pd.DataFrame(list(ss.factors.items()), columns=["Factor", "Value"])
    oth = pd.DataFrame([(str(a), str(b)) for a, b in res["others"]],
                       columns=["Value", "Result"])
    summary = pd.DataFrame([{"Product": ss.product, "Plan": ss.plan,
                             "Premium": str(res["premium"])}])
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        summary.to_excel(w, sheet_name="Summary", index=False)
        sel.to_excel(w, sheet_name="Selected factors", index=False)
        oth.to_excel(w, sheet_name="Other values", index=False)
    return buf.getvalue()


def export_pdf(res):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    buf = io.BytesIO()
    s = getSampleStyleSheet()

    def tbl(rows):
        t = Table(rows, hAlign="LEFT")
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef7"))]))
        return t

    story = [Paragraph(f"RateAnalyser - {ss.product} / {ss.plan}", s["Title"]),
             Paragraph(datetime.now().strftime("%Y-%m-%d %H:%M"), s["Normal"]),
             Spacer(1, 12), Paragraph(f"Premium: <b>{res['premium']}</b>", s["Heading2"]),
             Paragraph("Selected factors", s["Heading3"]),
             tbl([["Factor", "Value"]] + [[k, v] for k, v in ss.factors.items()]),
             Spacer(1, 12), Paragraph("Other configured values", s["Heading3"]),
             tbl([["Value", "Result"]] + [[str(a), str(b)] for a, b in res["others"]])]
    SimpleDocTemplate(buf, pagesize=A4).build(story)
    return buf.getvalue()


# --------------------------------------------------------------------------
# Styling
# --------------------------------------------------------------------------
CSS = """
<style>
:root{--navy:#0b2a55;--blue:#0b63ce;--line:#e1e6ef;--muted:#6b7a90;--green:#1e9e63}
.stApp{background:#f4f6fa;overflow-x:hidden}
header[data-testid="stHeader"],footer,#MainMenu{display:none!important}
.block-container{max-width:1180px;padding-top:0!important;padding-bottom:3rem}
html,body,[class*="css"]{font-family:"Segoe UI",system-ui,sans-serif}

/* top bar */
div[data-testid="stHorizontalBlock"]:has(.topbar-marker){
  background:var(--navy);margin:14px 0 22px;padding:10px 20px;border-radius:8px;
  align-items:center;flex-wrap:nowrap!important;gap:12px}
div[data-testid="stHorizontalBlock"]:has(.topbar-marker)>div[data-testid="stColumn"]{min-width:0!important}
.topbar-title{color:#fff;font-weight:700;font-size:1.05rem;margin:0}
.userchip{color:#fff;font-size:.9rem;text-align:right;white-space:nowrap}
.userchip .av{display:inline-block;width:26px;height:26px;line-height:26px;border-radius:50%;
  background:rgba(255,255,255,.18);text-align:center;margin-right:8px}
div[data-testid="stHorizontalBlock"]:has(.topbar-marker) button{
  background:transparent;color:#fff;border:1px solid rgba(255,255,255,.5);padding:2px 12px;min-height:0}

/* titles */
.crumb{color:var(--muted);font-size:.8rem;margin:0}
.ptitle{font-size:1.7rem;font-weight:700;color:#14233d;margin:0 0 .6rem}

/* stepper */
.stepper{display:flex;align-items:center;margin:.2rem 0 1.1rem}
.stp{display:flex;align-items:center;gap:8px;font-size:.85rem;color:var(--muted)}
.stp .c{width:24px;height:24px;border-radius:50%;border:1.5px solid #b9c3d3;display:flex;
  align-items:center;justify-content:center;font-size:.75rem;background:#fff;color:var(--muted)}
.stp.done .c{background:var(--green);border-color:var(--green);color:#fff}
.stp.done{color:#14233d}
.stp.act .c{background:var(--blue);border-color:var(--blue);color:#fff}
.stp.act{color:var(--blue);font-weight:700}
.stepper .ln{width:44px;height:2px;background:#cfd6e3;margin:0 10px}

/* cards */
div[data-testid="stVerticalBlockBorderWrapper"]{background:#fff;border:1px solid var(--line)!important;
  border-radius:8px;box-shadow:0 1px 2px rgba(16,32,64,.04)}
.ctitle{font-weight:700;color:#14233d;font-size:1rem;margin:0}
.csub{color:var(--muted);font-size:.85rem;margin:0}

/* buttons */
.stButton>button,.stDownloadButton>button,div[data-testid="stPopover"]>button{
  border-radius:6px;font-weight:600;border:1px solid var(--blue);color:var(--blue);background:#fff}
.stButton>button[kind="primary"],.stDownloadButton>button[kind="primary"],
.stFormSubmitButton>button[kind="primary"]{background:var(--blue);color:#fff;border-color:var(--blue)}
.stButton>button:disabled{opacity:.45}
div[data-testid="stHorizontalBlock"]:has(.topbar-marker) button:hover{background:rgba(255,255,255,.15);color:#fff}

/* badge / premium / xml */
.badge{display:inline-block;background:#e3f6ec;color:#177a4c;font-size:.78rem;font-weight:600;
  padding:3px 10px;border-radius:12px}
.plabel{color:var(--muted);font-size:.85rem;margin:0}
.pvalue{font-size:2.6rem;font-weight:700;color:var(--blue);margin:0;line-height:1.2}
div[data-testid="stCode"] pre{font-size:.8rem}

/* login */
div[data-testid="stColumn"]:has(.login-left){background:var(--navy);min-height:100vh;padding:0 0 0 64px!important;
  display:flex;flex-direction:column;justify-content:center}
.login-left h1{color:#fff;font-size:2.4rem;margin:0 0 .6rem}
.login-left p{color:#c9d6ee;max-width:280px;line-height:1.5}
</style>
"""


def page_title(title, crumb=True):
    if crumb:
        parts = ["Home"] + [x for x in (ss.product, ss.plan) if x]
        st.markdown(f'<p class="crumb">{" › ".join(parts)}</p>', unsafe_allow_html=True)
    st.markdown(f'<p class="ptitle">{title}</p>', unsafe_allow_html=True)


def stepper(active):
    out = []
    for i, name in enumerate(STEPS, 1):
        cls = "done" if i < active else ("act" if i == active else "")
        mark = "✓" if i < active else str(i)
        out.append(f'<div class="stp {cls}"><span class="c">{mark}</span>{name}</div>')
        if i < len(STEPS):
            out.append('<div class="ln"></div>')
    st.markdown(f'<div class="stepper">{"".join(out)}</div>', unsafe_allow_html=True)


def topbar():
    a, b, c = st.columns([6, 2.2, 1])
    a.markdown(f'<span class="topbar-marker"></span><p class="topbar-title">'
               f'RateAnalyser - {CUSTOMER}</p>', unsafe_allow_html=True)
    b.markdown(f'<div class="userchip"><span class="av">👤</span>[{ss.user}]</div>',
               unsafe_allow_html=True)
    if c.button("Sign out", width="stretch"):
        ss.clear()
        st.rerun()


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
def login_page():
    st.markdown("<style>.block-container{max-width:100%!important;padding:0!important}</style>",
                unsafe_allow_html=True)
    left, right = st.columns([1, 2], gap="small")
    with left:
        st.markdown('<div class="login-left"><h1>RateAnalyser</h1>'
                    '<p>Configurable insurance rate analysis for products, plans and factors.</p></div>',
                    unsafe_allow_html=True)
    with right:
        st.markdown("<div style='height:18vh'></div>", unsafe_allow_html=True)
        _, mid, _ = st.columns([1, 1.6, 1])
        with mid:
            with st.container(border=True):
                with st.form("login", border=False):
                    st.markdown('<p class="ctitle" style="font-size:1.3rem">Sign in</p>'
                                '<p class="csub">Use your corporate directory account.</p>',
                                unsafe_allow_html=True)
                    u = st.text_input("Username", placeholder="Username")
                    p = st.text_input("Password", type="password", placeholder="Password")
                    if st.form_submit_button("Sign in", width="stretch", type="primary"):
                        if authenticate(u, p):
                            ss.user = u
                            go("home")
                        else:
                            st.error("Invalid credentials.")
                    st.caption("Authenticated through LDAP / Active Directory via the Identity "
                               "Provider. A session token is issued after sign-in.")


def home_page():
    page_title("Products", crumb=False)
    cols = st.columns(3)
    for i, (name, p) in enumerate(PRODUCTS.items()):
        with cols[i % 3].container(border=True):
            st.markdown(f'<p class="ctitle">{name}</p><p class="csub">Plans: '
                        f'{", ".join(p["plans"])}</p>', unsafe_allow_html=True)
            if st.button("Open", key=f"open_{name}", type="primary"):
                reset_analysis()
                ss.product = name
                go("plan")


def plan_page():
    page_title("Select a plan")
    stepper(1)
    p = PRODUCTS[ss.product]
    cols = st.columns(3)
    for i, plan in enumerate(p["plans"]):
        with cols[i % 3].container(border=True):
            st.markdown(f'<p class="ctitle">{plan}</p><p class="csub">{ss.product} plan</p>',
                        unsafe_allow_html=True)
            if st.button("Select plan", key=f"plan_{plan}", type="primary"):
                ss.plan = plan
                ss.base = {k: v.copy() for k, v in p["masters"].items()}
                ss.ver = {k: 0 for k in p["masters"]}
                ss.masters = {k: v.copy() for k, v in p["masters"].items()}
                ss.validated = False
                go("master")
    if st.button("Back to products"):
        reset_analysis()
        go("home")


def validate_masters():
    errors = []
    for name, df in ss.masters.items():
        df = df.dropna(how="all")
        if df.empty:
            errors.append(f"{name}: no rows.")
            continue
        if df.isnull().any().any() or (df.astype(str).apply(lambda s: s.str.strip()) == "").any().any():
            errors.append(f"{name}: contains empty cells.")
    return errors


def master_page():
    page_title("Master data")
    stepper(2)
    for name in list(ss.base):
        with st.container(border=True):
            t, b1, b2 = st.columns([5, 1, 1])
            t.markdown(f'<p class="ctitle">{name} Master</p>', unsafe_allow_html=True)
            if b1.button("Add row", key=f"add_{name}", width="stretch"):
                cur = ss.masters[name]
                blank = pd.DataFrame([{c: "" for c in cur.columns}])
                ss.base[name] = pd.concat([cur, blank], ignore_index=True)
                ss.ver[name] += 1
                ss.validated = False
                st.rerun()
            with b2.popover("Import", width="stretch"):
                up = st.file_uploader("CSV or Excel", type=["csv", "xlsx"], key=f"imp_{name}")
                if up is not None and ss.get(f"done_{name}") != (up.name, up.size):
                    df = pd.read_csv(up) if up.name.endswith(".csv") else pd.read_excel(up)
                    ss.base[name] = df.astype(str)
                    ss[f"done_{name}"] = (up.name, up.size)
                    ss.ver[name] += 1
                    ss.validated = False
                    st.rerun()
            edited = st.data_editor(ss.base[name], num_rows="dynamic", hide_index=True,
                                    width="stretch", key=f"ed_{name}_{ss.ver[name]}")
            if not edited.reset_index(drop=True).equals(ss.masters[name].reset_index(drop=True)):
                ss.validated = False
            ss.masters[name] = edited

    a, b, c = st.columns([1.3, 1, 5])
    if a.button("Validate master data", width="stretch"):
        errs = validate_masters()
        if errs:
            for e in errs:
                st.error(e)
            ss.validated = False
        else:
            ss.validated = True
    if ss.validated:
        b.markdown('<span class="badge">Validated</span>', unsafe_allow_html=True)
    d, e = st.columns([6, 1.2])
    if d.button("Back"):
        go("plan")
    if e.button("Start Analyse", type="primary", disabled=not ss.validated, width="stretch"):
        ss.factors = {}
        go("factors")


def service_settings():
    with st.expander("Rating service settings", expanded=ss.mode.startswith("External")):
        ss.mode = st.radio("Rating mode", ["Local demo rating", "External service (iFoundry)"],
                           index=0 if ss.mode.startswith("Local") else 1, horizontal=True)
        if ss.mode.startswith("External"):
            c1, c2 = st.columns(2)
            ss.url = c1.text_input("Service URL", ss.url, placeholder="https://.../rate")
            ss.token = c2.text_input("Bearer token (optional)", ss.token, type="password")
            c3, c4, c5 = st.columns(3)
            types = ["application/xml", "text/xml"]
            ss.content_type = c3.selectbox("Content-Type", types, index=types.index(ss.content_type))
            ss.timeout = c4.number_input("Timeout (s)", 5, 300, int(ss.timeout))
            ss.verify_ssl = c5.checkbox("Verify SSL certificate", ss.verify_ssl)
            st.caption("The generated XML is sent as the raw POST body.")


def factors_page():
    page_title("Factor selection")
    stepper(3)
    spec = PRODUCTS[ss.product]["factors"]
    left, right = st.columns([1.5, 1])
    with left.container(border=True):
        grid = st.columns(2)
        for i, (label, _tag, table, col) in enumerate(spec):
            options = sorted({str(x) for x in ss.masters[table][col].dropna() if str(x).strip()})
            with grid[i % 2]:
                ss.factors[label] = st.selectbox(label, options, index=None,
                                                 placeholder=f"Search or select {label}",
                                                 key=f"f_{label}")
    xml_str = build_xml(ss.product, ss.plan, {k: ss.get(f"f_{k}") for k in ss.factors})
    with right.container(border=True):
        st.markdown('<p class="ctitle">Request preview (XML)</p>', unsafe_allow_html=True)
        st.code(xml_str, language="xml")
        target = "external rating service" if ss.mode.startswith("External") else "local demo rater"
        st.caption(f"Sent to the {target} with HTTP POST.")

    service_settings()
    missing = [k for k, v in ss.factors.items() if not v]
    a, b = st.columns([6, 1.2])
    if a.button("Back"):
        go("master")
    if b.button("Analyse", type="primary", disabled=bool(missing), width="stretch"):
        try:
            if ss.mode.startswith("External"):
                if not ss.url:
                    st.error("Enter the service URL in Rating service settings.")
                    return
                with st.spinner("Calling rating service..."):
                    ss.result = call_service(xml_str)
            else:
                ss.result = mock_rate(ss.product, ss.plan, ss.factors)
            ss.result["xml"] = xml_str
            go("result")
        except requests.RequestException as e:
            st.error(f"Rating service call failed: {e}")
    if missing:
        st.caption("Select all factors to enable Analyse.")


def result_page():
    page_title("Analysis result")
    stepper(4)
    res = ss.result
    l, r = st.columns([1, 1.6])
    with l.container(border=True):
        st.markdown('<p class="ctitle">Selected factors</p>', unsafe_allow_html=True)
        st.dataframe(pd.DataFrame(list(ss.factors.items()), columns=["Factor", "Value"]),
                     hide_index=True, width="stretch")
    with r:
        with st.container(border=True):
            st.markdown(f'<p class="plabel">Premium</p><p class="pvalue">{res["premium"]}</p>',
                        unsafe_allow_html=True)
        with st.container(border=True):
            st.markdown('<p class="ctitle">Other configured values</p>', unsafe_allow_html=True)
            st.dataframe(pd.DataFrame([(str(a), str(b)) for a, b in res["others"]],
                                      columns=["Value", "Result"]),
                         hide_index=True, width="stretch")
    with st.expander("Request XML / raw response"):
        st.code(res["xml"], language="xml")
        st.code(res["raw"], language="xml")

    a, b, c, _ = st.columns([1.2, 1.2, 1.2, 4])
    a.download_button("Export Excel", export_excel(res), "rate_result.xlsx",
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                      type="primary", width="stretch")
    try:
        b.download_button("Export PDF", export_pdf(res), "rate_result.pdf", "application/pdf",
                          type="primary", width="stretch")
    except Exception as e:
        b.error(f"PDF unavailable: {e}")
    if c.button("New analysis", width="stretch"):
        reset_analysis()
        go("home")


# --------------------------------------------------------------------------
st.markdown(CSS, unsafe_allow_html=True)
if not ss.user:
    login_page()
else:
    topbar()
    {"home": home_page, "plan": plan_page, "master": master_page,
     "factors": factors_page, "result": result_page}[ss.page]()
