# Hotel Logbook — app.py

```python
from base64 import urlsafe_b64decode
from datetime import datetime
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd
import streamlit as st
from supabase import Client, ClientOptions, create_client

st.set_page_config(page_title="Hotel Logbook", page_icon="📞", layout="wide")

APP_DIR = Path(__file__).resolve().parent
STATUS_OPTIONS = ("Open", "In Progress", "Completed", "Cancelled")
CSV_COLUMNS = ("id", "date", "time", "room", "operator", "request_type", "notes", "status", "created_at")
REQUEST_COLUMNS = ",".join(CSV_COLUMNS)
CATALOGS = {"operators": ("Operators", "operator"), "request_types": ("Request Types", "request type")}
PAGE_SIZE = 500
LOG = logging.getLogger("hotel_logbook")

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@1,600&display=swap');
.stApp [data-testid="stMainBlockContainer"] { padding-top: 3rem; padding-bottom: 2rem; }
[data-testid="stSidebar"] .stButton button,
[data-testid="stSidebar"] .stElementContainer { min-width: 0; }
.st-key-request_card, .st-key-filter_card {
  background: #151c24; border: 1px solid #1e2a38; border-radius: 14px;
  padding: 1.35rem 1.5rem; gap: .85rem;
}
.stApp [data-testid="stTextInputRootElement"]:focus-within,
.stApp [data-testid="stTextAreaRootElement"]:focus-within,
.stApp [data-testid="stSelectbox"] [role="group"]:focus-within {
  border-color: #00d4d4 !important; box-shadow: 0 0 0 1px rgba(0,212,212,.4);
}
.stApp button[kind="secondary"]:not(:disabled):hover {
  background: #202b3b; border-color: #00d4d485; color: #f1f7fc;
}
.stApp button:focus-visible { outline: 2px solid #00d4d4; outline-offset: 2px; }
.stApp [data-testid="stMetricValue"] { color: #00d4d4; }
.stApp [data-testid="stCaptionContainer"] { color: #a4b4c4; }
.stApp .brand-footer { margin: 2.5rem 0 .5rem; text-align: center; color: #00d4d4; }
.stApp .brand-name { font: italic 600 1.55rem 'Playfair Display', Georgia, serif; }
.stApp .brand-dept { font-size: .74rem; letter-spacing: .22em; text-transform: uppercase; margin-top: .35rem; }
@media (max-width: 640px) {
  .stApp [data-testid="stMainBlockContainer"] { padding-top: 3.3rem; padding-left: 1rem; padding-right: 1rem; }
  .st-key-request_card, .st-key-filter_card { padding: 1rem; }
  .st-key-request_card [data-testid="stColumn"], .st-key-filter_card [data-testid="stColumn"] {
    flex: 1 1 100%; width: 100%; min-width: 0;
  }
  .st-key-request_card [data-testid="stHorizontalBlock"], .st-key-filter_card [data-testid="stHorizontalBlock"] { flex-wrap: wrap; }
}
</style>
"""


def setting(name, default=""):
    try:
        return st.secrets.get(name, os.environ.get(name, default))
    except FileNotFoundError:
        return os.environ.get(name, default)


def public_key(key):
    if key.startswith("sb_publishable_"):
        return True
    # Decode only to reject non-anon keys, never to establish identity or access.
    try:
        _, payload, _ = key.split(".")
        claims = json.loads(urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return isinstance(claims, dict) and claims.get("role") == "anon"
    except (TypeError, ValueError):
        return False


def now_local(zone):
    return datetime.now(ZoneInfo(zone))


def live_clock(zone):
    # ZoneInfo has already validated this setting; JSON keeps it a JS string literal.
    html = """
    <div style="text-align:right;font-family:system-ui,Arial,sans-serif;color:#00d4d4">
      <div id="clock" style="font-size:clamp(1.45rem,5vw,2.3rem);font-weight:800;
        font-variant-numeric:tabular-nums;text-shadow:0 0 14px #00d4d485"></div>
      <div id="date" style="font-size:.92rem;font-weight:600"></div>
    </div>
    <script>
    const timeZone = __ZONE__;
    const time = new Intl.DateTimeFormat('en-US', {timeZone,hour:'numeric',minute:'2-digit',second:'2-digit',hour12:true});
    const date = new Intl.DateTimeFormat('en-US', {timeZone,dateStyle:'full'});
    const tick = () => {
      const now = new Date();
      document.getElementById('clock').textContent = time.format(now);
      document.getElementById('date').textContent = date.format(now);
    };
    tick(); setInterval(tick, 1000);
    </script>
    """
    st.iframe(html.replace("__ZONE__", json.dumps(zone).replace("<", "\\u003c")),
              height=80, tab_index=-1, alt="Live local clock")


def log_error(action, exc):
    # Don't put credentials, notes or raw API responses in the UI or server logs.
    LOG.warning("%s failed (%s)", action, type(exc).__name__)


def notify(message):
    st.session_state.notice = message
    st.rerun()


def sign_out(db):
    try:
        db.auth.sign_out({"scope": "local"})
    except Exception as exc:
        log_error("Sign out", exc)
    st.session_state.clear()


def require_session(url, key):
    db = st.session_state.get("db")
    if db is None:
        st.title("Hotel Logbook")
        st.caption("Concierge staff access")
        with st.container(key="request_card"):
            with st.form("sign_in", clear_on_submit=True):
                email = st.text_input("Email", autocomplete="username")
                password = st.text_input("Password", type="password", autocomplete="current-password")
                submitted = st.form_submit_button("Sign in", type="primary", width="stretch")
            if submitted:
                try:
                    client = create_client(url, key, options=ClientOptions(auto_refresh_token=False))
                    authenticated = client.auth.sign_in_with_password({"email": email.strip(), "password": password})
                    if not authenticated.session:
                        raise RuntimeError("Missing session")
                except Exception as exc:
                    log_error("Sign in", exc)
                    st.error("Could not sign in. Check your credentials and try again.")
                else:
                    st.session_state.db = client
                    st.rerun()
        st.stop()

    try:
        session = db.auth.get_session()
    except Exception as exc:
        log_error("Session", exc)
        session = None
    if not session:
        sign_out(db)
        st.rerun()

    # Don't cache the role. Supabase also enforces it on each data operation.
    try:
        role = db.rpc("hotel_logbook_role").execute().data
    except Exception as exc:
        log_error("Role check", exc)
        st.error("Could not verify your access. Try again or contact an administrator.")
        if st.button("Sign out", key="blocked_sign_out"):
            sign_out(db)
            st.rerun()
        st.stop()
    if role not in ("staff", "admin"):
        st.error("This account is not authorized to use Hotel Logbook.")
        if st.button("Sign out", key="blocked_sign_out"):
            sign_out(db)
            st.rerun()
        st.stop()
    scope = sha256(session.access_token.encode()).hexdigest()
    return db, role, scope


@st.cache_data(ttl=60, max_entries=256, show_spinner=False)
def cached_catalog(table, access_scope, _db: Client):
    # A separate cache key per auth token. Errors are raised, not cached as empty catalogs.
    names, after = [], None
    while True:
        query = _db.table(table).select("name").order("name").not_.is_("name", "null").limit(PAGE_SIZE)
        if after is not None:
            query = query.gt("name", after)
        rows = query.execute().data
        if not isinstance(rows, list):
            raise RuntimeError("Unexpected catalog response")
        if not rows:
            return tuple(dict.fromkeys(names))
        if rows[-1]["name"] == after:
            raise RuntimeError("Catalog pagination cursor did not advance")
        after = rows[-1]["name"]
        names.extend(row["name"] for row in rows if row["name"])


def load_catalog(table, scope, db):
    try:
        return list(cached_catalog(table, scope, db))
    except Exception as exc:
        log_error("Catalog load", exc)
        st.error(f"Could not load {CATALOGS[table][0].lower()}. Try again before continuing.")
        return None


def get_requests(db):
    # A cursor (not fixed-size offsets) also works with a server cap below PAGE_SIZE.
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
        st.error("Could not load requests. History, statistics and exports may be unavailable. Try again.")
        if st.button("Retry", key="retry_requests"):
            st.rerun()
        return None


def sidebar(role, db):
    with st.sidebar:
        st.markdown("### Hotel Logbook")
        st.caption("Concierge Operations")
        st.divider()
        pages = ["New Log", "View Logs", "Stats"] + (["Admin"] if role == "admin" else [])
        if st.session_state.get("page") not in pages:
            st.session_state.page = pages[0]
        for page in pages:
            if st.button(page, key=f"nav_{page}", width="stretch",
                         type="primary" if st.session_state.page == page else "secondary"):
                st.session_state.page = page
                st.rerun()
        st.caption(f"Signed in · {'Admin' if role == 'admin' else 'Staff'}")
        if st.button("Sign out", width="stretch"):
            sign_out(db)
            st.rerun()
        st.divider()
        st.markdown("**Made by Fred Wayne**  \nConcierge")
        logo = APP_DIR / "LogoWayne.png"
        if logo.is_file():
            st.image(str(logo), width="stretch")
    return st.session_state.page


def new_request(db, scope, zone):
    st.title("New Request")
    st.caption("Log a new guest request.")
    with st.container(key="request_card"):
        st.subheader("Request Details")
        st.caption("Date and time are recorded automatically on save.")
        operators = load_catalog("operators", scope, db)
        types = load_catalog("request_types", scope, db)
        if operators is None or types is None:
            if st.button("Retry catalogs"):
                st.rerun()
            return
        if not operators or not types:
            st.info("Ask an administrator to add at least one operator and one request type.")
            return
        version = st.session_state.get("form_version", 0)
        with st.form(f"request_form_{version}", border=False):
            left, right = st.columns(2)
            room = left.text_input("Room #", placeholder="e.g. 538")
            operator = right.selectbox("Operator", operators)
            req_type = st.selectbox("Request Type", types)
            notes = st.text_area("Notes (optional)", placeholder="Additional details…", height=105)
            submitted = st.form_submit_button("Save Request", type="primary", width="stretch")
        if submitted:
            if not room.strip():
                st.error("Please enter a room number.")
                return
            stamp = now_local(zone)
            payload = {"date": stamp.strftime("%m/%d/%Y"), "time": stamp.strftime("%I:%M %p"),
                       "room": room.strip(), "operator": operator, "request_type": req_type,
                       "notes": notes.strip() or "—", "status": "Open"}
            try:
                if not db.table("requests").insert(payload).execute().data:
                    raise RuntimeError("Insert was not confirmed")
            except Exception as exc:
                log_error("Request save", exc)
                st.error("Could not confirm the save. Check View Logs before retrying.")
            else:
                st.session_state.form_version = version + 1
                notify("Request saved.")


def matches(row, req_type, operator, status, room, notes):
    return (all(chosen is None or row.get(field) == chosen for field, chosen in (
            ("request_type", req_type), ("operator", operator), ("status", status)))
            and room.strip().casefold() in str(row.get("room") or "").casefold()
            and notes.strip().casefold() in str(row.get("notes") or "").casefold())


def show_table(rows, columns):
    df = pd.DataFrame(rows, columns=columns)
    df.columns = ["ID" if column == "id" else column.replace("_", " ").title() for column in columns]
    st.dataframe(df, width="stretch", hide_index=True)


def view_logs(db, role):
    st.title("View Logs")
    st.caption("Review and update guest requests.")
    rows = load_requests(db)
    if rows is None:
        return
    if not rows:
        st.info("No requests logged yet.")
        return

    def history_values(field):
        return sorted({row[field] for row in rows if row.get(field)}, key=str.casefold)

    def any_label(value):
        return "All" if value is None else value

    with st.container(key="filter_card"):
        first, second, third = st.columns(3)
        req_type = first.selectbox("Type", [None, *history_values("request_type")], format_func=any_label)
        operator = second.selectbox("Operator", [None, *history_values("operator")], format_func=any_label)
        statuses = list(dict.fromkeys([*STATUS_OPTIONS, *history_values("status")]))
        status = third.selectbox("Status", [None, *statuses], format_func=any_label)
        left, right = st.columns(2)
        room = left.text_input("Search Room #", placeholder="e.g. 538")
        notes = right.text_input("Search Notes", placeholder="Search by keyword")
    filtered = [row for row in rows if matches(row, req_type, operator, status, room, notes)]
    if not filtered:
        st.info("No requests match your filters.")
        return
    show_table(filtered, CSV_COLUMNS[:-1])
    st.caption(f"Showing {len(filtered):,} of {len(rows):,} requests.")
    st.subheader("Request Actions")
    request_id = st.selectbox("Request ID", [row["id"] for row in filtered], index=None, placeholder="Choose a request")
    new_status = st.selectbox("New status", STATUS_OPTIONS)
    if st.button("Update status", disabled=request_id is None):
        try:
            if not db.table("requests").update({"status": new_status}).eq("id", request_id).execute().data:
                raise RuntimeError("Update was not confirmed")
        except Exception as exc:
            log_error("Status update", exc)
            st.error("Could not update this request. It may no longer be available.")
        else:
            notify("Status updated.")
    if role == "admin" and request_id is not None:
        with st.expander("Delete this request"):
            confirmed = st.checkbox(f"I understand request #{request_id} will be permanently deleted.",
                                    key=f"confirm_delete_{request_id}")
            if st.button("Delete request", key=f"delete_{request_id}", disabled=not confirmed):
                try:
                    if db.rpc("hotel_logbook_delete_request", {"request_id": request_id}).execute().data is not True:
                        raise RuntimeError("Delete was not confirmed")
                except Exception as exc:
                    log_error("Request delete", exc)
                    st.error("Could not delete this request. It may no longer be available.")
                else:
                    st.session_state.pop(f"confirm_delete_{request_id}", None)
                    notify("Request deleted.")


def stats_page(db, scope, zone):
    st.title("Statistics")
    st.caption("Overview of guest request activity.")
    rows = load_requests(db)
    if rows is None:
        return
    operators = load_catalog("operators", scope, db)
    types = load_catalog("request_types", scope, db)
    local_date = now_local(zone)
    today = {local_date.strftime("%m/%d/%Y"), local_date.date().isoformat()}
    total, daily, people, categories = st.columns(4)
    total.metric("Total Requests", len(rows))
    daily.metric("Today's Requests", sum(row.get("date") in today for row in rows))
    people.metric("Active Operators", len(operators) if operators is not None else "—")
    categories.metric("Request Types", len(types) if types is not None else "—")
    if not rows:
        st.info("No requests logged yet.")
        return
    df = pd.DataFrame(rows)
    for col, field, label in zip(st.columns(2), ("request_type", "operator"), ("Requests by Type", "Requests by Operator")):
        with col:
            st.subheader(label)
            st.bar_chart(df[field].fillna("Unknown").value_counts(), color="#00d4d4")
    st.subheader("Recent Activity")
    show_table(rows[:10], ("date", "time", "room", "operator", "request_type"))


def manage_catalog(db, scope, table):
    title, singular = CATALOGS[table]
    st.subheader(f"Manage {title}")
    names = load_catalog(table, scope, db)
    if names is None:
        if st.button("Retry catalog", key=f"retry_{table}"):
            st.rerun()
        return
    selected = st.selectbox(f"Existing {singular}", names, index=None, key=f"existing_{table}")
    version = st.session_state.get(f"catalog_version_{table}", 0)
    with st.form(f"add_{table}_{version}"):
        new_name = st.text_input(f"New {singular}")
        add = st.form_submit_button("Add", type="primary")
    remove = st.button("Remove selected", disabled=selected is None or len(names) <= 1, key=f"remove_{table}")
    if len(names) == 1:
        st.caption(f"Keep at least one {singular} available for new requests.")
    if not add and not remove:
        return
    if add and (not new_name.strip() or new_name.strip().casefold() in {name.casefold() for name in names}):
        st.warning("Enter a new, unique name.")
        return
    try:
        query = db.table(table).insert({"name": new_name.strip()}) if add else db.table(table).delete().eq("name", selected)
        if not query.execute().data:
            raise RuntimeError("Catalog change was not confirmed")
    except Exception as exc:
        log_error("Catalog change", exc)
        st.error("Could not save the catalog change.")
    else:
        cached_catalog.clear()
        st.session_state[f"catalog_version_{table}"] = version + 1
        notify("Catalog updated.")


def csv_cell(value):
    # Prevent spreadsheet formula evaluation when notes or names are opened in Excel.
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value


def admin_page(db, scope, zone):
    st.title("Admin")
    st.caption("Manage catalogs and export requests.")
    section = st.radio("Admin section", ["Operators", "Request Types", "Data"], horizontal=True)
    if section != "Data":
        manage_catalog(db, scope, "operators" if section == "Operators" else "request_types")
        return
    rows = load_requests(db)
    if rows is None:
        return
    st.metric("Total Requests", len(rows))
    if rows:
        safe_rows = [{col: csv_cell(row.get(col)) for col in CSV_COLUMNS} for row in rows]
        csv = pd.DataFrame(safe_rows, columns=CSV_COLUMNS).to_csv(index=False).encode("utf-8-sig")
        st.download_button("Export CSV", data=csv, mime="text/csv", type="primary",
                           file_name=f"hotel_logbook_{now_local(zone):%Y%m%d}.csv", on_click="ignore")
    else:
        st.info("No requests logged yet.")


def main():
    st.markdown(CSS, unsafe_allow_html=True)
    url = setting("SUPABASE_URL")
    key = setting("SUPABASE_PUBLISHABLE_KEY") or setting("SUPABASE_KEY")
    zone = setting("TIMEZONE", "America/Costa_Rica")
    if not isinstance(url, str) or not url or not isinstance(key, str) or not public_key(key):
        st.error("Configure SUPABASE_URL and a publishable or legacy anon key. Do not use a service-role key.")
        return
    try:
        now_local(zone)
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        st.error("Set TIMEZONE to a valid IANA timezone, such as America/Costa_Rica.")
        return
    db, role, scope = require_session(url, key)
    page = sidebar(role, db)
    live_clock(zone)
    if message := st.session_state.pop("notice", None):
        st.toast(message)
    if page == "New Log":
        new_request(db, scope, zone)
    elif page == "View Logs":
        view_logs(db, role)
    elif page == "Stats":
        stats_page(db, scope, zone)
    elif page == "Admin" and role == "admin":
        admin_page(db, scope, zone)
    st.markdown('<div class="brand-footer"><div class="brand-name">Made by Fred Wayne</div>'
                '<div class="brand-dept">Concierge Department</div></div>', unsafe_allow_html=True)


if __name__ == "__main__":
    main()
```
