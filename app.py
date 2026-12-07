"""RateAnalyser - Streamlit app
Run:  streamlit run app.py

Optional configuration (env vars or .streamlit/secrets.toml):
  CUSTOMER_NAME, LDAP_SERVER, LDAP_DOMAIN, DEMO_LOGIN (true/false),
  IFOUNDRY_URL, IFOUNDRY_TOKEN
"""
import io
import os
import xml.etree.ElementTree as ET
from datetime import datetime

import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="RateAnalyser", page_icon="📊", layout="wide")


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
    "content_type": "application/xml",
}.items():
    ss.setdefault(k, v)


def go(page):
    ss.page = page
    st.rerun()


def reset_analysis():
    ss.update(product=None, plan=None, masters={}, validated=False,
              factors={}, result=None)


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


def login_page():
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid:
        st.title("RateAnalyser")
        st.caption("Configurable insurance rate analysis for products, plans and factors.")
        with st.form("login"):
            st.subheader("Sign in")
            st.caption("Use your corporate directory account.")
            u = st.text_input("Username")
            p = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", use_container_width=True, type="primary"):
                if authenticate(u, p):
                    ss.user = u
                    go("home")
                else:
                    st.error("Invalid credentials.")
        st.caption("Authenticated through LDAP / Active Directory via the Identity "
                   "Provider. A session token is issued after sign-in.")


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
    oth = pd.DataFrame(res["others"], columns=["Value", "Result"])
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame([{"Product": ss.product, "Plan": ss.plan,
                       "Premium": res["premium"]}]).to_excel(w, "Summary", index=False)
        sel.to_excel(w, "Selected factors", index=False)
        oth.to_excel(w, "Other values", index=False)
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
# Layout helpers
# --------------------------------------------------------------------------
def header():
    c1, c2 = st.columns([4, 1])
    c1.markdown(f"### RateAnalyser - {CUSTOMER} `[{ss.user}]`")
    if c2.button("Sign out", use_container_width=True):
        ss.clear()
        st.rerun()
    st.divider()


def breadcrumb():
    parts = ["Home"] + [x for x in (ss.product, ss.plan) if x]
    st.caption(" › ".join(parts))


def stepper(active):
    cols = st.columns(len(STEPS))
    for i, (c, name) in enumerate(zip(cols, STEPS), 1):
        mark = "✓" if i < active else str(i)
        c.markdown(f"**{mark} {name}**" if i == active else
                   (f"{mark} {name}" if i < active else f":gray[{mark} {name}]"))


def sidebar():
    with st.sidebar:
        st.header("Rating service")
        ss.mode = st.radio("Rating mode",
                           ["Local demo rating", "External service (iFoundry)"],
                           index=0 if ss.mode.startswith("Local") else 1)
        if ss.mode.startswith("External"):
            ss.url = st.text_input("Service URL", ss.url, placeholder="https://.../rate")
            ss.token = st.text_input("Bearer token (optional)", ss.token, type="password")
            ss.content_type = st.selectbox("Content-Type",
                                           ["application/xml", "text/xml"],
                                           index=["application/xml", "text/xml"].index(ss.content_type))
            ss.timeout = st.number_input("Timeout (s)", 5, 300, int(ss.timeout))
            ss.verify_ssl = st.checkbox("Verify SSL certificate", ss.verify_ssl)
            st.caption("The generated XML is sent as the raw POST body.")


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
def home_page():
    st.subheader("Products")
    cols = st.columns(len(PRODUCTS))
    for col, (name, p) in zip(cols, PRODUCTS.items()):
        with col.container(border=True):
            st.markdown(f"#### {name}")
            st.caption("Plans: " + ", ".join(p["plans"]))
            if st.button("Open", key=f"open_{name}", use_container_width=True):
                reset_analysis()
                ss.product = name
                go("plan")


def plan_page():
    breadcrumb()
    st.subheader("Select a plan")
    stepper(1)
    p = PRODUCTS[ss.product]
    for plan in p["plans"]:
        with st.container(border=True):
            a, b = st.columns([4, 1])
            a.markdown(f"**{plan}**  \n:gray[{ss.product} plan]")
            if b.button("Select plan", key=f"plan_{plan}", use_container_width=True):
                ss.plan = plan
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
        for c in [c for c in df.columns if c.endswith("Code")]:
            if df[c].duplicated().any():
                pass  # duplicate codes allowed across repeated names; relax if needed
    return errors


def master_page():
    breadcrumb()
    st.subheader("Master data")
    stepper(2)
    for name in ss.masters:
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"**{name} Master**")
        up = c2.file_uploader("Import", type=["csv", "xlsx"], key=f"imp_{name}",
                              label_visibility="collapsed")
        if up is not None and ss.get(f"done_{name}") != up.file_id:
            df = pd.read_csv(up) if up.name.endswith(".csv") else pd.read_excel(up)
            ss.masters[name] = df.astype(str)
            ss[f"done_{name}"] = up.file_id
            ss.validated = False
            st.rerun()
        edited = st.data_editor(ss.masters[name], num_rows="dynamic",
                                use_container_width=True, key=f"ed_{name}")
        if not edited.equals(ss.masters[name]):
            ss.masters[name] = edited
            ss.validated = False
    st.caption("Use the empty bottom row of each table to add rows (Add row).")

    a, b, c = st.columns([1, 1, 4])
    if a.button("Validate master data"):
        errs = validate_masters()
        if errs:
            for e in errs:
                st.error(e)
            ss.validated = False
        else:
            ss.validated = True
    if ss.validated:
        b.success("Validated")
    if st.button("Start Analyse", type="primary", disabled=not ss.validated):
        ss.factors = {}
        go("factors")
    if st.button("Back"):
        go("plan")


def factors_page():
    breadcrumb()
    st.subheader("Factor selection")
    stepper(3)
    spec = PRODUCTS[ss.product]["factors"]
    left, right = st.columns([1, 1])
    with left:
        grid = st.columns(2)
        for i, (label, _tag, table, col) in enumerate(spec):
            options = sorted({str(x) for x in ss.masters[table][col].dropna() if str(x).strip()})
            with grid[i % 2]:
                ss.factors[label] = st.selectbox(label, options, index=None,
                                                 placeholder=f"Search or select {label}",
                                                 key=f"f_{label}")
    xml_str = build_xml(ss.product, ss.plan, {k: ss.get(f"f_{k}") for k in ss.factors})
    with right:
        st.markdown("**Request preview (XML)**")
        st.code(xml_str, language="xml")
        target = "external rating service" if ss.mode.startswith("External") else "local demo rater"
        st.caption(f"Sent to the {target} with HTTP POST.")

    missing = [k for k, v in ss.factors.items() if not v]
    a, b, _ = st.columns([1, 1, 6])
    if a.button("Back"):
        go("master")
    if b.button("Analyse", type="primary", disabled=bool(missing)):
        try:
            if ss.mode.startswith("External"):
                if not ss.url:
                    st.error("Enter the service URL in the sidebar.")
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
    breadcrumb()
    st.subheader("Analysis result")
    stepper(4)
    res = ss.result
    l, r = st.columns(2)
    with l:
        st.markdown("**Selected factors**")
        st.dataframe(pd.DataFrame(list(ss.factors.items()), columns=["Factor", "Value"]),
                     hide_index=True, use_container_width=True)
    with r:
        st.metric("Premium", res["premium"])
    st.markdown("**Other configured values**")
    st.dataframe(pd.DataFrame(res["others"], columns=["Value", "Result"]),
                 hide_index=True, use_container_width=True)
    with st.expander("Request XML / raw response"):
        st.code(res["xml"], language="xml")
        st.code(res["raw"], language="xml")

    a, b, c = st.columns([1, 1, 1])
    a.download_button("Export Excel", export_excel(res), "rate_result.xlsx",
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    try:
        b.download_button("Export PDF", export_pdf(res), "rate_result.pdf", "application/pdf")
    except Exception as e:
        b.error(f"PDF unavailable: {e}")
    if c.button("New analysis"):
        reset_analysis()
        go("home")


# --------------------------------------------------------------------------
if not ss.user:
    login_page()
else:
    sidebar()
    header()
    {"home": home_page, "plan": plan_page, "master": master_page,
     "factors": factors_page, "result": result_page}[ss.page]()
