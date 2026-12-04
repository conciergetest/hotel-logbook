from base64 import urlsafe_b64decode
import json
import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import streamlit as st
from supabase import create_client

st.set_page_config(page_title="Hotel Logbook", page_icon="📞", layout="centered")

APP_DIR = Path(__file__).resolve().parent
LOG = logging.getLogger("hotel_logbook")

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@1,600&display=swap');
.stApp [data-testid="stMainBlockContainer"] { padding-top: 3rem; padding-bottom: 2rem; }
[data-testid="stSidebar"] .stButton button,
[data-testid="stSidebar"] .stElementContainer { min-width: 0; }
.st-key-request_card {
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
  .st-key-request_card { padding: 1rem; }
  .st-key-request_card [data-testid="stColumn"] {
    flex: 1 1 100%; width: 100%; min-width: 0;
  }
  .st-key-request_card [data-testid="stHorizontalBlock"] { flex-wrap: wrap; }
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


@st.cache_data(ttl=60, show_spinner=False)
def get_catalog(url, key):
    db = create_client(url, key)
    data = db.rpc("hotel_logbook_public_catalog").execute().data
    if not isinstance(data, dict) or not all(isinstance(data.get(field), list) for field in ("operators", "request_types")):
        raise RuntimeError("Invalid catalog response")
    return data


def new_request(url, key):
    st.title("New Request")
    st.caption("Log a new guest request.")
    if st.session_state.pop("request_saved", False):
        st.success("Request saved.")
    with st.container(key="request_card"):
        st.subheader("Request Details")
        st.caption("Date and time are recorded automatically on save.")
        try:
            catalog = get_catalog(url, key)
        except Exception as exc:
            log_error("Catalog load", exc)
            st.error("Could not load operators and request types. Please try again.")
            if st.button("Retry catalogs"):
                st.rerun()
            return
        operators, request_types = catalog["operators"], catalog["request_types"]
        if not operators or not request_types:
            st.info("Contact your supervisor to set up operators and request types.")
            return
        version = st.session_state.get("form_version", 0)
        with st.form(f"request_form_{version}", border=False):
            room_col, operator_col = st.columns(2)
            room = room_col.text_input("Room #", placeholder="e.g. 538", max_chars=40)
            operator = operator_col.selectbox("Operator", operators, index=None, placeholder="Choose your name")
            req_type = st.selectbox("Request Type", request_types, index=None, placeholder="Choose a request type")
            notes = st.text_area("Notes (optional)", placeholder="Additional details…", height=105, max_chars=1000)
            st.caption("Do not include guest names, payment details or other sensitive information.")
            submitted = st.form_submit_button("Save Request", type="primary", width="stretch")
        if submitted:
            if not room.strip() or operator is None or req_type is None:
                st.error("Enter the room number and choose an operator and a request type.")
                return
            try:
                db = create_client(url, key)
                body = {"p_room": room.strip(), "p_operator": operator, "p_request_type": req_type,
                        "p_notes": notes.strip()}
                if db.rpc("hotel_logbook_public_submit", body).execute().data is not True:
                    raise RuntimeError("Insert was not confirmed")
            except Exception as exc:
                log_error("Request save", exc)
                st.error("Could not confirm the save. Check with your supervisor before sending it again.")
            else:
                st.session_state.form_version = version + 1
                st.session_state.request_saved = True
                st.rerun()


def main():
    st.markdown(CSS, unsafe_allow_html=True)
    url = setting("SUPABASE_URL")
    key = setting("SUPABASE_PUBLISHABLE_KEY") or setting("SUPABASE_KEY")
    zone = setting("TIMEZONE", "America/Costa_Rica")
    if not isinstance(url, str) or not url or not isinstance(key, str) or not public_key(key):
        st.error("Configure SUPABASE_URL and a publishable or legacy anon key. Do not use a service-role key.")
        return
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        st.error("Set TIMEZONE to a valid IANA timezone, such as America/Costa_Rica.")
        return
    st.caption("HOTEL LOGBOOK / CONCIERGE OPERATIONS")
    live_clock(zone)
    new_request(url, key)
    logo = APP_DIR / "LogoWayne.png"
    if logo.is_file():
        st.image(str(logo), width=96)
    st.markdown('<div class="brand-footer"><div class="brand-name">Made by Fred Wayne</div>'
                '<div class="brand-dept">Concierge Department</div></div>', unsafe_allow_html=True)


if __name__ == "__main__":
    main()
