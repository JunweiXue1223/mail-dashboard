"""Mail Dashboard - run with:  streamlit run app.py"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from mail import db
from mail.config import load_categories

st.set_page_config(page_title="Mail Dashboard", page_icon="📬", layout="wide")

CATEGORIES = load_categories()
NAMES = {c["key"]: c["name"] for c in CATEGORIES}
LOW_CONFIDENCE = 0.6


@st.cache_resource
def get_conn():
    return db.connect()


conn = get_conn()

# ---------------- sidebar ----------------
with st.sidebar:
    st.title("📬 Mail Dashboard")
    page = st.radio("Page", ["Dashboard", "Ask your inbox"], label_visibility="collapsed")

    with st.expander("Sync from Gmail"):
        days = st.number_input("Last N days", 1, 3650, 30)
        max_n = st.number_input("Max emails", 10, 5000, 200, step=50)
        if st.button("Sync & classify", type="primary", width="stretch"):
            from mail.sync import classify_pending, fetch

            bar = st.progress(0.0, "Fetching...")
            try:
                new = fetch(conn, int(days), int(max_n),
                            lambda n, t, s: bar.progress(n / t, f"Fetching {n}/{t}"))
                stats = classify_pending(conn, lambda n, t, s: bar.progress(n / t, f"Classifying {n}/{t}"))
                st.success(f"{new} new · {stats}")
            except Exception as exc:
                st.error(str(exc))

# ---------------- dashboard ----------------
def dashboard():
    counts = db.category_counts(conn)
    if not counts:
        st.info("No emails yet. Open **Sync from Gmail** in the sidebar (or run `python -m mail.sync`).")
        return

    cols = st.columns(len(CATEGORIES))
    for col, c in zip(cols, CATEGORIES):
        col.metric(c["name"], counts.get(c["key"], 0))

    f1, f2, f3, f4 = st.columns([2, 2, 2, 1])
    cats = f1.multiselect("Category", list(NAMES), format_func=NAMES.get)
    dr = f2.date_input("Date range", (date.today() - timedelta(days=90), date.today()))
    sender = f3.text_input("Sender contains")
    only_low = f4.toggle("Needs review", help=f"Confidence below {LOW_CONFIDENCE}")
    keyword = st.text_input("Search subject / body / summary", placeholder="e.g. interview, lease, invoice")

    d_from, d_to = (dr[0], dr[1]) if isinstance(dr, tuple) and len(dr) == 2 else (None, None)
    rows = db.search(conn, category=cats or None, sender=sender or None, keyword=keyword or None,
                     date_from=d_from.isoformat() if d_from else None,
                     date_to=d_to.isoformat() if d_to else None, limit=2000)
    if only_low:
        rows = [r for r in rows if (r["confidence"] or 0) < LOW_CONFIDENCE]

    if not rows:
        st.warning("No emails match these filters.")
        return

    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"]).dt.tz_convert(None).dt.strftime("%Y-%m-%d %H:%M")
    df["category"] = df["category"].map(lambda k: NAMES.get(k, k))
    df["details"] = df["details"].map(lambda d: ", ".join(f"{k}: {v}" for k, v in d.items()))
    df["⚠"] = df["confidence"].map(lambda c: "⚠" if (c or 0) < LOW_CONFIDENCE else "")

    st.caption(f"{len(df)} emails")
    event = st.dataframe(
        df[["⚠", "date", "category", "sender", "subject", "summary", "details", "confidence"]],
        hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        column_config={"confidence": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f")},
    )

    sel = event.selection.rows if event and event.selection else []
    if sel:
        email_detail(rows[sel[0]]["id"])


def email_detail(email_id: str):
    e = db.get_email(conn, email_id)
    st.divider()
    st.subheader(e["subject"])
    st.caption(f"{e['sender']} <{e['sender_email']}> · {e['date'][:16].replace('T', ' ')}")
    st.write(f"**Summary:** {e.get('summary') or '-'}")
    if e.get("details"):
        st.json(e["details"])

    with st.expander("Body (cleaned, numbers masked)"):
        st.text(e.get("body_text") or e.get("snippet") or "")

    c1, c2 = st.columns([3, 1])
    keys = list(NAMES)
    new_cat = c1.selectbox("Correct the category", keys, index=keys.index(e["category"]),
                           format_func=NAMES.get, key=f"fix_{email_id}")
    if c2.button("Save", key=f"save_{email_id}") and new_cat != e["category"]:
        db.save_classification(conn, email_id, new_cat, 1.0, e.get("summary") or "",
                               e.get("details") or {}, "manual", None)
        st.rerun()


# ---------------- chat ----------------
def chat():
    from mail.agent import ask

    st.header("Ask your inbox")
    st.caption("The agent searches your local mail database with read-only tools.")
    ss = st.session_state
    ss.setdefault("history", [])  # Gemini Content objects (what the model sees)
    ss.setdefault("messages", [])  # (role, text, tool_calls) for display

    if st.button("New conversation"):
        ss.history, ss.messages = [], []

    for role, text, tools in ss.messages:
        with st.chat_message(role):
            if tools:
                with st.expander(f"🔧 {len(tools)} tool calls"):
                    for t in tools:
                        st.code(t)
            st.markdown(text)

    examples = "例如：最近有哪些面试邀请？ / 上个月看过哪些房子？租金多少？"
    if q := st.chat_input(examples):
        with st.chat_message("user"):
            st.markdown(q)
        ss.messages.append(("user", q, []))
        with st.chat_message("assistant"):
            calls: list[str] = []
            with st.status("Thinking...", expanded=True) as status:
                def on_tool(name, args):
                    calls.append(f"{name}({args})")
                    st.write(f"🔧 `{name}` {args}")
                try:
                    answer = ask(conn, ss.history, q, on_tool=on_tool)
                except Exception as exc:
                    answer = f"Error: {exc}"
                status.update(label=f"Done · {len(calls)} tool calls", state="complete", expanded=False)
            st.markdown(answer)
        ss.messages.append(("assistant", answer, calls))


dashboard() if page == "Dashboard" else chat()
