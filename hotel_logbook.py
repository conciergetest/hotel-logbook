# Hotel Logbook — New Log más compacto

# Solo cambió **New Log**: fecha y hora automáticas, menos campos y el último operador se conserva en la pestaña después de guardar. Para aplicar el cambio, descarga el archivo **`hotel_logbook.py`** adjunto y reemplázalo en GitHub. No copies las marcas del bloque de código. No hay que cambiar Supabase ni Streamlit Secrets.

# ```python
import hashlib
import hmac
import json
import logging
import os
from base64 import b64encode, urlsafe_b64decode
from collections import deque
from datetime import datetime
from pathlib import Path
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from supabase import ClientOptions, create_client

APP_DIR = Path(__file__).resolve().parent
DEFAULT_ZONE = "America/Costa_Rica"
CSV_COLUMNS = ("id", "date", "time", "room", "operator", "request_type", "notes", "status", "created_at")
REQUEST_COLUMNS = ",".join(CSV_COLUMNS)
STATUS_OPTIONS = ("Open", "In Progress", "Completed", "Cancelled")
ADMIN_SESSION_SECONDS = 30 * 60
PAGE_SIZE = 500
LOG = logging.getLogger("hotel_logbook")

st.set_page_config(page_title="Hotel Logbook", page_icon="📞", layout="wide")

def setting(name, default=""):
    try:
        value = st.secrets.get(name, os.environ.get(name, default))
        return value if isinstance(value, str) else default
    except FileNotFoundError:
        return os.environ.get(name, default)


def public_key(key):
    return key.startswith("sb_publishable_") or jwt_role(key) == "anon"


def admin_key(key):
    return key.startswith("sb_secret_") or jwt_role(key) == "service_role"


def jwt_role(key):
    # Key type sanity check only; Supabase validates the key on every request.
    try:
        _, payload, _ = key.split(".")
        claims = json.loads(urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return claims.get("role") if isinstance(claims, dict) else None
    except (ValueError, TypeError):
        return None


def validated_zone():
    value = setting("TIMEZONE", DEFAULT_ZONE)
    try:
        ZoneInfo(value)
        return value
    except (ValueError, ZoneInfoNotFoundError):
        return DEFAULT_ZONE


TIMEZONE = validated_zone()


def get_local_now():
    return datetime.now(ZoneInfo(TIMEZONE))


def live_clock(timezone: str):
    html = """
    <div style="text-align:right; font-family:'Segoe UI', Arial, sans-serif; margin:0.2rem 0 0.6rem 0;">
      <div id="clk-time" style="color:#00d4d4; font-weight:800; font-size:2.3rem;
           text-shadow:0 0 14px rgba(0,212,212,0.55); line-height:1.15;">--:--:-- --</div>
      <div id="clk-date" style="color:#00d4d4; font-weight:600; font-size:0.95rem;
           text-shadow:0 0 8px rgba(0,212,212,0.35);">...</div>
    </div>
    <script>
      const tz = __TZ__;
      const timeFmt = new Intl.DateTimeFormat('en-US', {
        hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true, timeZone: tz
      });
      const dateFmt = new Intl.DateTimeFormat('en-US', {
        weekday: 'long', year: 'numeric', month: 'long', day: 'numeric', timeZone: tz
      });
      function tick() {
        const now = new Date();
        document.getElementById('clk-time').textContent = timeFmt.format(now);
        document.getElementById('clk-date').textContent = dateFmt.format(now);
      }
      tick();
      setInterval(tick, 1000);
    </script>
    """.replace("__TZ__", json.dumps(timezone).replace("<", "\\u003c"))
    components.html(html, height=100, scrolling=False)

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@1,600&display=swap');

.stApp { background-color: #0b0f14; color: #e8ecf1; color-scheme: dark; }
[data-testid="stWidgetLabel"] p, [data-testid="stCaptionContainer"] { color: #b9c6d5; }

/* ===== Marca central: Hecho por Fred Wayne ===== */
.brand-footer { text-align: center; margin-top: 3rem; }
.brand-name {
    font-family: 'Playfair Display', 'Georgia', serif;
    font-style: italic;
    font-weight: 600;
    font-size: 1.7rem;
    color: #00d4d4;
    text-shadow: 0 0 16px rgba(0,212,212,0.55);
}
.brand-dept {
    font-family: 'Segoe UI', Arial, sans-serif;
    font-size: 0.8rem;
    font-weight: 600;
    letter-spacing: 0.3em;
    text-transform: uppercase;
    color: #00d4d4;
    opacity: 0.9;
    margin-top: 0.35rem;
    text-shadow: 0 0 8px rgba(0,212,212,0.35);
}

/* ===== APROVECHAR EL ESPACIO SUPERIOR ===== */
/* Oculta el header transparente de Streamlit (crea un hueco arriba) */
[data-testid="stHeader"] {
    height: 0px !important;
    min-height: 0px !important;
    display: none !important;
}
/* Reduce el margen superior del bloque principal (sube "New Request") */
.block-container {
    padding-top: 0.4rem !important;
    padding-bottom: 1rem !important;
    margin-top: 0 !important;
}
/* Reduce el relleno superior del sidebar (sube "Hotel Logbook") */
[data-testid="stSidebar"] > div:first-child {
    padding-top: 0.3rem !important;
}
[data-testid="stSidebar"] {
    padding-top: 0.3rem !important;
}

/* Inputs */
[data-testid="stTextInput"] input,
[data-testid="stTextArea"] textarea,
[data-testid="stNumberInput"] input,
[data-testid="stDateInput"] input,
[data-testid="stTimeInput"] input,
[data-testid="stSelectbox"] > div > div > div {
    background-color: #1a2330 !important;
    border: 1px solid #1e2a38 !important;
    border-radius: 8px !important;
    color: #e8ecf1 !important;
}
[data-testid="stTextInput"] input::placeholder,
[data-testid="stTextArea"] textarea::placeholder { color: #5a6b7d !important; }

/* Botones */
.stButton > button[kind="primary"],
[data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"] {
    background: #00d4d4 !important; color: #000000 !important;
    border: none !important; border-radius: 8px !important;
    font-weight: 600 !important; width: 100% !important;
}
.stButton > button[kind="secondary"] {
    background: #1a2330 !important; color: #e8ecf1 !important;
    border: 1px solid #1e2a38 !important; border-radius: 8px !important;
}

/* Tabla */
[data-testid="stDataFrame"] th { background: #111820 !important; color: #e8ecf1 !important; }
[data-testid="stDataFrame"] td { color: #8b9aae !important; }
[data-testid="stMetricValue"] { color: #00d4d4 !important; }

/* Ocultar menú */
#MainMenu {visibility: hidden;}
footer {visibility: hidden;}
</style>
""", unsafe_allow_html=True)

def log_error(action, exc):
    # Raw API responses may contain secrets, notes or internal database details.
    LOG.warning("%s failed (%s)", action, type(exc).__name__)


def public_config():
    url, key = setting("SUPABASE_URL"), setting("SUPABASE_KEY")
    if not url or not public_key(key):
        raise RuntimeError("Missing public Supabase configuration")
    return url, key


def connect(url, key):
    return create_client(url, key, options=ClientOptions(
        auto_refresh_token=False, persist_session=False, postgrest_client_timeout=12
    ))


@st.cache_data(ttl=60, show_spinner=False)
def get_catalog(url, key):
    result = connect(url, key).rpc("hotel_logbook_public_catalog").execute().data
    if not isinstance(result, dict) or not all(
        isinstance(result.get(field), list) and all(isinstance(x, str) for x in result[field])
        for field in ("operators", "request_types")
    ):
        raise RuntimeError("Invalid catalog response")
    return result


def nav_to(page):
    st.session_state.page = page


def lock_admin():
    st.session_state.pop("admin_session", None)
    st.session_state.pop("private_notice", None)
    nav_to("new_log")


def new_request(catalog):
    if st.session_state.pop("just_saved", False):
        st.success("✅ Request saved. Ready for the next entry.")
    if catalog is None:
        st.error("Could not load operators and request types. Please try again or contact your supervisor.")
        if st.button("Retry catalogs"):
            get_catalog.clear()
            st.rerun()
        return
    if not catalog["operators"] or not catalog["request_types"]:
        st.info("Contact your supervisor to set up operators and request types.")
        return

    operators = catalog["operators"]
    remembered_operator = st.session_state.get("new_log_last_operator")
    operator_index = operators.index(remembered_operator) if remembered_operator in operators else None
    if operator_index is None:
        st.session_state.pop("new_log_last_operator", None)

    st.markdown("""<h3 style="margin:0.2rem 0 0.6rem 0;font-size:1.05rem;font-weight:700;color:#e8ecf1;">Request Details</h3>""",
                unsafe_allow_html=True)
    version = st.session_state.get("form_version", 0)
    with st.form(f"request_{version}", border=False):
        c1, c2 = st.columns(2)
        room = c1.text_input("Room #", placeholder="e.g. 538", max_chars=40)
        operator = c2.selectbox("Operator", operators, index=operator_index, placeholder="Choose your name")
        req_type = st.selectbox("Request Type", catalog["request_types"], index=None, placeholder="Choose a request type")
        notes = st.text_area("Notes (optional)", placeholder="Additional details...", height=100, max_chars=1000)
        st.caption("Do not include guest names, payment details or other sensitive information.")
        submitted = st.form_submit_button("Save Request", type="primary", use_container_width=True)
    st.caption("Date and time are recorded automatically when you save.")
    if not submitted:
        return
    if not room.strip() or operator not in catalog["operators"] or req_type not in catalog["request_types"]:
        st.error("Enter the room number and choose an operator and a request type.")
        return
    try:
        body = {"p_room": room.strip(), "p_operator": operator, "p_request_type": req_type, "p_notes": notes.strip()}
        if connect(*public_config()).rpc("hotel_logbook_public_submit", body).execute().data is not True:
            raise RuntimeError("Unconfirmed insert")
    except Exception as exc:
        log_error("Request save", exc)
        st.error("Could not confirm the save. Check with your supervisor before sending it again.")
    else:
        st.session_state.new_log_last_operator = operator
        st.session_state.form_version = version + 1
        st.session_state.just_saved = True
        st.rerun()


@st.cache_resource
def login_budget():
    # Process-wide limit, including fresh browser sessions. No passwords or IPs retained.
    return Lock(), deque()


def take_login_attempt():
    lock, attempts = login_budget()
    with lock:
        now = monotonic()
        while attempts and now - attempts[0] >= 60:
            attempts.popleft()
        if len(attempts) >= 20:
            return False
        attempts.append(now)
        return True


def password_version(password):
    return hashlib.sha256(password.encode("utf-8")).digest()


def is_unlocked(password):
    session = st.session_state.get("admin_session")
    if not session:
        return False
    expires, version = session
    if 16 <= len(password) <= 256 and monotonic() < expires and hmac.compare_digest(version, password_version(password)):
        return True
    st.session_state.pop("admin_session", None)
    st.session_state.pop("private_notice", None)
    return False


def require_admin(unlocked, password):
    if unlocked:
        return True
    if len(password) < 16 or len(password) > 256:
        st.error("Admin access is not configured. Ask your supervisor to check Streamlit Secrets.")
        return False
    st.caption("Enter the administrator password to open View Logs, Stats and Admin.")
    with st.form("admin_unlock", clear_on_submit=True, border=False):
        supplied = st.text_input("Administrator password", type="password", max_chars=256)
        submitted = st.form_submit_button("Unlock", type="primary")
    if submitted:
        if not take_login_attempt():
            st.warning("Too many attempts. Wait a moment and try again.")
        elif hmac.compare_digest(supplied.encode("utf-8"), password.encode("utf-8")):
            st.session_state.admin_session = (monotonic() + ADMIN_SESSION_SECONDS, password_version(password))
            st.rerun()
        else:
            st.error("Incorrect administrator password.")
    return False


def private_client():
    # Defense in depth: no privileged connection is created in the public route.
    if st.session_state.page not in ("view_logs", "stats", "admin") or not is_unlocked(setting("ADMIN_PASSWORD")):
        return None
    url = setting("SUPABASE_URL")
    key = setting("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not admin_key(key):
        st.error("Admin database access is not configured. Check SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in Streamlit Secrets.")
        return None
    try:
        return connect(url, key)
    except Exception as exc:
        log_error("Admin database connection", exc)
        st.error("Could not connect to the admin database. Check Streamlit Secrets.")
        return None


def get_requests(db):
    rows, before = [], None
    while True:
        query = db.table("requests").select(REQUEST_COLUMNS).order("id", desc=True).limit(PAGE_SIZE)
        if before is not None:
            query = query.lt("id", before)
        page = query.execute().data
        if not isinstance(page, list):
            raise RuntimeError("Unexpected request response")
        if not page:
            return sorted(rows, key=lambda row: row.get("created_at") or "", reverse=True)
        next_before = page[-1]["id"]
        if before is not None and next_before >= before:
            raise RuntimeError("Request pagination cursor did not advance")
        rows.extend(page)
        before = next_before


def load_requests(db):
    try:
        return get_requests(db)
    except Exception as exc:
        log_error("Request load", exc)
        st.error("Could not load requests. Check the admin database key and permissions, then try again.")
        if st.button("Retry", key="retry_requests"):
            st.rerun()
        return None


def notify(message):
    st.session_state.private_notice = message
    st.rerun()


def show_notice():
    message = st.session_state.pop("private_notice", None)
    if message:
        st.success(message)


def view_requests(db):
    show_notice()
    reqs = load_requests(db)
    if reqs is None:
        return
    if not reqs:
        st.info("No requests logged yet.")
        return
    df = pd.DataFrame(reqs)
    f1, f2, f3 = st.columns(3)
    types = sorted(df["request_type"].dropna().unique())
    operators = sorted(df["operator"].dropna().unique())
    ft = f1.selectbox("Filter by Type", [None] + types, format_func=lambda v: "All" if v is None else v, key="ft1")
    fo = f2.selectbox("Filter by Operator", [None] + operators, format_func=lambda v: "All" if v is None else v, key="fo1")
    fr = f3.text_input("Search Room #", placeholder="e.g. 538", key="fr1")
    if ft is not None:
        df = df[df["request_type"] == ft]
    if fo is not None:
        df = df[df["operator"] == fo]
    if fr.strip():
        df = df[df["room"].astype(str).str.contains(fr.strip(), case=False, na=False, regex=False)]
    if df.empty:
        st.info("No requests match your filters.")
        return
    disp = df[list(CSV_COLUMNS[:-1])].copy()
    disp.columns = [c.replace("_", " ").title() for c in disp.columns]
    st.dataframe(disp, use_container_width=True, hide_index=True)
    st.caption(f"Showing {len(disp)} request(s)")
    st.markdown("<h4 style='color:#e8ecf1;margin-top:1.2rem;'>Actions</h4>", unsafe_allow_html=True)
    a1, a2, a3 = st.columns([1, 1, 3])
    req_id = a1.number_input("Request ID", min_value=1, step=1, key="request_id")
    confirm_delete = a2.checkbox(f"Confirm delete #{int(req_id)}", key=f"confirm_{int(req_id)}")
    delete = a2.button("🗑️ Delete", disabled=not confirm_delete)
    status = a3.selectbox("Update Status", STATUS_OPTIONS)
    update = a3.button("🔄 Update")
    if not (delete or update):
        return
    if req_id not in df["id"].values:
        st.error("That ID is not in the filtered list.")
        return
    try:
        table = db.table("requests")
        query = table.delete() if delete else table.update({"status": status})
        if not query.eq("id", int(req_id)).execute().data:
            st.warning("No change was confirmed. Refresh the list and check the request ID.")
            return
    except Exception as exc:
        log_error("Request change", exc)
        st.error("Could not confirm the change. Refresh the list before trying again.")
    else:
        notify("Request deleted." if delete else f"Updated to {status}.")


def manage_catalog(db, table, title, singular):
    st.markdown(f"<h4 style='color:#e8ecf1;'>Manage {title}</h4>", unsafe_allow_html=True)
    try:
        names, last = [], None
        while True:
            query = db.table(table).select("name").order("name").limit(PAGE_SIZE)
            if last is not None:
                query = query.gt("name", last)
            page = query.execute().data
            if not isinstance(page, list):
                raise RuntimeError("Unexpected catalog response")
            if not page:
                break
            if page[-1]["name"] == last:
                raise RuntimeError("Catalog pagination cursor did not advance")
            last = page[-1]["name"]
            names.extend(row["name"] for row in page if row["name"])
        names = list(dict.fromkeys(names))
    except Exception as exc:
        log_error("Admin catalog load", exc)
        st.error(f"Could not load {title.lower()}.")
        return
    remove = None
    for i, name in enumerate(names, 1):
        c1, c2 = st.columns([4, 1])
        name_key = hashlib.sha256(name.encode("utf-8")).hexdigest()
        c1.text_input(f"{singular} {i}", value=name, key=f"{table}_show_{name_key}", disabled=True)
        if c2.button("🗑️", key=f"{table}_remove_{name_key}", disabled=len(names) <= 1, help=f"Remove {name} from the catalog; history stays unchanged"):
            remove = name
    with st.form(f"add_{table}", clear_on_submit=True, border=False):
        name = st.text_input(f"Add New {singular}", max_chars=100)
        add = st.form_submit_button(f"➕ Add {singular}", type="primary", use_container_width=True)
    if remove is None and not add:
        return
    name = name.strip()
    if remove is None and (not name or name in names):
        st.warning("Enter a new name that is not already in the catalog.")
        return
    try:
        query = db.table(table).delete().eq("name", remove) if remove is not None else db.table(table).insert({"name": name})
        if not query.execute().data:
            raise RuntimeError("Unconfirmed catalog change")
    except Exception as exc:
        log_error("Catalog change", exc)
        st.error("Could not confirm the catalog change.")
    else:
        get_catalog.clear()
        notify("Catalog updated.")


def csv_cell(value):
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value


def admin_page(db):
    show_notice()
    tab1, tab2, tab3 = st.tabs(["👤 Operators", "🏷️ Request Types", "💾 Data"])
    with tab1:
        manage_catalog(db, "operators", "Operators", "Operator")
    with tab2:
        manage_catalog(db, "request_types", "Request Types", "Type")
    with tab3:
        st.markdown("<h4 style='color:#e8ecf1;'>Data Management</h4>", unsafe_allow_html=True)
        if st.button("Prepare CSV", type="primary"):
            reqs = load_requests(db)
            if reqs is None:
                return
            if not reqs:
                st.info("No requests logged yet.")
                return
            rows = [{col: csv_cell(row.get(col)) for col in CSV_COLUMNS} for row in reqs]
            csv = pd.DataFrame(rows, columns=CSV_COLUMNS).to_csv(index=False).encode("utf-8-sig")
            st.caption(f"Total requests: {len(reqs)}")
            if len(csv) > 2_000_000:
                st.warning("This export is too large for an in-app download. Export from the private Supabase dashboard instead.")
                return
            # Inline in the unlocked session only; no shared Streamlit media URL.
            payload = b64encode(csv).decode("ascii")
            filename = f"hotel_logbook_{get_local_now():%Y%m%d}.csv"
            components.html(
                f'<a style="font:600 15px sans-serif;color:#00d4d4" download="{filename}" '
                f'href="data:text/csv;base64,{payload}">Download CSV</a>', height=35
            )


def get_stats(data):
    df = pd.DataFrame(data)
    if df.empty:
        return {"total":0,"today":0,"by_type":pd.DataFrame(),"by_operator":pd.DataFrame()}
    today = get_local_now().strftime("%m/%d/%Y")
    total = len(df)
    today_iso = get_local_now().strftime("%Y-%m-%d")
    today_c = int(df["date"].isin([today, today_iso]).sum())
    bt = df["request_type"].value_counts().reset_index()
    bt.columns = ["Request Type","Count"]
    bo = df["operator"].value_counts().reset_index()
    bo.columns = ["Operator","Count"]
    return {"total":total,"today":today_c,"by_type":bt,"by_operator":bo}

def show_stats(reqs, catalog):
    stats = get_stats(reqs)

    m1, m2, m3, m4 = st.columns(4)
    with m1: st.metric("Total Requests", stats["total"])
    with m2: st.metric("Today's Requests", stats["today"])
    with m3: st.metric("Active Operators", len(catalog["operators"]) if catalog is not None else "—")
    with m4: st.metric("Request Types", len(catalog["request_types"]) if catalog is not None else "—")

    st.markdown("<hr style='border-color:#1e2a38; margin:1.2rem 0;'>", unsafe_allow_html=True)

    if stats["total"] > 0:
        g1, g2 = st.columns(2)
        with g1:
            st.markdown("<h4 style='color:#e8ecf1;'>Requests by Type</h4>", unsafe_allow_html=True)
            st.bar_chart(stats["by_type"].set_index("Request Type"), use_container_width=True, color="#00d4d4")
        with g2:
            st.markdown("<h4 style='color:#e8ecf1;'>Requests by Operator</h4>", unsafe_allow_html=True)
            st.bar_chart(stats["by_operator"].set_index("Operator"), use_container_width=True, color="#00d4d4")

        st.markdown("<h4 style='color:#e8ecf1; margin-top:1.2rem;'>Recent Activity</h4>", unsafe_allow_html=True)
        rdf = pd.DataFrame(reqs[:10])
        if not rdf.empty and all(c in rdf.columns for c in ["date","time","room","operator","request_type"]):
            rdf = rdf[["date","time","room","operator","request_type"]]
            rdf.columns = ["Date","Time","Room","Operator","Type"]
            st.dataframe(rdf, use_container_width=True, hide_index=True)
    else:
        st.info("No data available yet.")



st.session_state.setdefault("page", "new_log")
password = setting("ADMIN_PASSWORD")
unlocked = is_unlocked(password)
if unlocked and hasattr(st, "fragment"):
    @st.fragment(run_every=15)
    def admin_expiry_watch():
        if not is_unlocked(setting("ADMIN_PASSWORD")):
            st.rerun()

    admin_expiry_watch()
try:
    catalog = get_catalog(*public_config())
except Exception as exc:
    log_error("Catalog load", exc)
    catalog = None

sidebar_col, main_col = st.columns([0.55, 4])

# ---------- SIDEBAR ----------
with sidebar_col:
    st.markdown("""
    <div style="display:flex; align-items:center; gap:8px; margin-bottom:1rem; margin-top:0.1rem;">
        <div style="width:32px; height:32px; background:#00d4d4; border-radius:8px; display:flex; align-items:center; justify-content:center; font-size:1.1rem;">
            📞
        </div>
        <div>
            <div style="font-size:1rem; font-weight:700; color:#e8ecf1; line-height:1.2;">Hotel Logbook</div>
            <div style="font-size:0.7rem; color:#5a6b7d;">Operators</div>
        </div>
    </div>
    <hr style="border-color:#1e2a38; margin:0.8rem 0;">
    """, unsafe_allow_html=True)

    pages = [
        ("new_log", "➕", "New Log"),
        ("view_logs", "📋", "View Logs"),
        ("stats", "📊", "Stats"),
        ("admin", "⚙️", "Admin"),
    ]

    for pid, icon, label in pages:
        btn_type = "primary" if st.session_state.page == pid else "secondary"
        st.button(f"{icon}  {label}", key=f"nav_{pid}", type=btn_type,
                  use_container_width=True, on_click=nav_to, args=(pid,))

    if unlocked:
        st.button("Lock admin", key="lock_admin", use_container_width=True, on_click=lock_admin)

    if catalog is not None:
        st.markdown("""
        <div style="margin-top:0.8rem; padding:0.35rem; background:rgba(46,213,115,0.1); border:1px solid rgba(46,213,115,0.3); border-radius:6px; text-align:center;">
            <span style="color:#2ed573; font-size:0.7rem; font-weight:600;">🟢 Connected</span>
        </div>
        """, unsafe_allow_html=True)
    else:
        st.markdown("""
        <div style="margin-top:0.8rem; padding:0.35rem; background:rgba(255,71,87,0.1); border:1px solid rgba(255,71,87,0.3); border-radius:6px; text-align:center;">
            <span style="color:#ff4757; font-size:0.7rem; font-weight:600;">🔴 Catalog unavailable</span>
        </div>
        """, unsafe_allow_html=True)

    # Footer + Logo
    st.markdown("""
    <div style="margin-top:2rem;">
        <hr style="border-color:#1e2a38; margin-bottom:0.5rem;">
        <div style="font-size:0.65rem; text-align:center; line-height:1.5;">
            <span style="color:#00d4d4; font-weight:700;">Made by Fred Wayne</span><br>
            <span style="color:#00d4d4; font-weight:500;">Concierge</span>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # Logo debajo del footer
    try:
        # Logo grande y centrado
        left_spacer, logo_col, right_spacer = st.columns([0.3, 3, 0.3])
        with logo_col:
            st.image(str(APP_DIR / "LogoWayne.png"), use_container_width=True)
    except Exception:
        st.caption("LogoWayne.png not found", help="Place LogoWayne.png in the same folder as this script")


with main_col:
    live_clock(TIMEZONE)

    # ==================== NEW LOG ====================
    if st.session_state.page == "new_log":
        st.markdown("""
        <div style="display:flex; align-items:center; gap:10px; margin-bottom:0.3rem;">
            <div style="width:28px; height:28px; background:#00d4d4; border-radius:50%; display:flex; align-items:center; justify-content:center; color:#000; font-weight:700; font-size:1rem;">+</div>
            <h1 style="margin:0; font-size:1.5rem; color:#e8ecf1;">New Request</h1>
        </div>
        <p style="color:#5a6b7d; margin-bottom:1.2rem; font-size:0.9rem;">Log a new guest request</p>
        """, unsafe_allow_html=True)

        new_request(catalog)

    # ==================== VIEW LOGS ====================
    elif st.session_state.page == "view_logs":
        st.markdown("""
        <div style="display:flex; align-items:center; gap:10px; margin-bottom:0.3rem;">
            <div style="width:28px; height:28px; background:#00d4d4; border-radius:50%; display:flex; align-items:center; justify-content:center; color:#000; font-weight:700; font-size:1rem;">📋</div>
            <h1 style="margin:0; font-size:1.5rem; color:#e8ecf1;">View Logs</h1>
        </div>
        <p style="color:#5a6b7d; margin-bottom:1.2rem; font-size:0.9rem;">Review all logged guest requests</p>
        """, unsafe_allow_html=True)

        if require_admin(unlocked, password):
            db = private_client()
            if db is not None:
                view_requests(db)

    # ==================== STATS ====================
    elif st.session_state.page == "stats":
        st.markdown("""
        <div style="display:flex; align-items:center; gap:10px; margin-bottom:0.3rem;">
            <div style="width:28px; height:28px; background:#00d4d4; border-radius:50%; display:flex; align-items:center; justify-content:center; color:#000; font-weight:700; font-size:1rem;">📊</div>
            <h1 style="margin:0; font-size:1.5rem; color:#e8ecf1;">Statistics</h1>
        </div>
        <p style="color:#5a6b7d; margin-bottom:1.2rem; font-size:0.9rem;">Overview of guest request activity</p>
        """, unsafe_allow_html=True)

        if require_admin(unlocked, password):
            db = private_client()
            if db is not None:
                reqs = load_requests(db)
                if reqs is not None:
                    show_stats(reqs, catalog)

    # ==================== ADMIN ====================
    elif st.session_state.page == "admin":
        st.markdown("""
        <div style="display:flex; align-items:center; gap:10px; margin-bottom:0.3rem;">
            <div style="width:28px; height:28px; background:#00d4d4; border-radius:50%; display:flex; align-items:center; justify-content:center; color:#000; font-weight:700; font-size:1rem;">⚙️</div>
            <h1 style="margin:0; font-size:1.5rem; color:#e8ecf1;">Admin</h1>
        </div>
        <p style="color:#5a6b7d; margin-bottom:1.2rem; font-size:0.9rem;">Manage operators, request types and data</p>
        """, unsafe_allow_html=True)

        if require_admin(unlocked, password):
            db = private_client()
            if db is not None:
                admin_page(db)

    # ===== Marca central (aparece al final del contenido, en el área central de la app) =====
    st.markdown("""
    <div class="brand-footer">
        <div class="brand-name">Hecho por Fred Wayne</div>
        <div class="brand-dept">Concierge Department</div>
    </div>
    """, unsafe_allow_html=True)
#```


