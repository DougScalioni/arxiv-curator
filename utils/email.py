"""Weekly digest email via Gmail SMTP."""
from __future__ import annotations
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import date, timedelta


def _get_week_papers() -> list[dict]:
    """Return all unique papers from the past 7 days (Chicago time)."""
    from utils.supabase_client import get_admin_client
    from datetime import datetime
    from zoneinfo import ZoneInfo
    db    = get_admin_client()
    today = datetime.now(ZoneInfo("America/Chicago")).date()
    dates = [(today - timedelta(days=i)).isoformat() for i in range(7)]
    result = db.table("papers").select("papers").in_("date", dates).execute()
    seen: set[str] = set()
    merged: list[dict] = []
    for row in result.data:
        for p in row["papers"]:
            pid = p.get("id", "")
            if pid not in seen:
                seen.add(pid)
                merged.append(p)
    return merged


def _top_by_keywords(papers: list[dict], keywords: list[str], limit: int = 20) -> list[tuple[dict, list[str]]]:
    """Return up to `limit` papers sorted by number of keyword matches (descending)."""
    kw_lower = [kw.lower() for kw in keywords]
    scored = []
    for p in papers:
        text    = ((p.get("title") or "") + " " + (p.get("abstract") or "")).lower()
        matched = [kw for kw in kw_lower if kw in text]
        if matched:
            scored.append((p, matched))
    scored.sort(key=lambda x: -len(x[1]))
    return scored[:limit]


def _by_authors(papers: list[dict], authors: list[str], exclude_ids: set[str]) -> list[tuple[dict, list[str]]]:
    """Return all papers by followed authors, excluding IDs already in the keyword section."""
    author_set = {a.lower() for a in authors}
    result = []
    for p in papers:
        if p.get("id") in exclude_ids:
            continue
        matched = [a for a in (p.get("authors") or []) if a.lower() in author_set]
        if matched:
            result.append((p, matched))
    return result


def _paper_row(i: int, p: dict, detail_html: str) -> str:
    authors    = p.get("authors", [])
    author_str = ", ".join(authors[:5]) + (" et al." if len(authors) > 5 else "")
    url        = p.get("url", "#")
    pdf        = p.get("pdf_url", "")
    pdf_link   = f'<a href="{pdf}" style="font-size:11px;color:#1777bc;margin-left:8px;">PDF</a>' if pdf else ""
    return f"""
    <tr>
      <td style="padding:12px 0;border-bottom:1px solid #eee;vertical-align:top;">
        <div style="font-size:14px;font-weight:bold;margin-bottom:4px;">
          <span style="color:#bbb;margin-right:6px;">{i}.</span>
          <a href="{url}" style="color:#b31b1b;text-decoration:none;">{p.get("title","")}</a>
        </div>
        <div style="font-size:12px;color:#555;margin-bottom:3px;">{author_str}</div>
        <div style="font-size:11px;color:#888;margin-bottom:4px;">
          {p.get("primary_category","")} &middot; {(p.get("published") or "")[:10]}
        </div>
        <div style="font-size:11px;color:#d47500;">{detail_html}{pdf_link}</div>
      </td>
    </tr>"""


def _section(title: str, rows_html: str) -> str:
    return f"""
    <tr><td style="padding:14px 0 4px;">
      <div style="font-size:11px;font-weight:bold;color:#888;text-transform:uppercase;
                  letter-spacing:0.06em;border-bottom:1px solid #eee;padding-bottom:4px;">{title}</div>
    </td></tr>
    {rows_html}"""


def _build_html(kw_papers: list[tuple[dict, list[str]]],
                author_papers: list[tuple[dict, list[str]]],
                keywords: list[str]) -> str:
    week_start = (date.today() - timedelta(days=6)).strftime("%b %d")
    week_end   = date.today().strftime("%b %d, %Y")
    kw_list    = ", ".join(keywords) if keywords else ""

    sections = []
    if author_papers:
        rows = "".join(_paper_row(i, p, "by: " + ", ".join(m))
                       for i, (p, m) in enumerate(author_papers, 1))
        sections.append(_section(f"Papers by followed authors ({len(author_papers)})", rows))

    if kw_papers:
        offset = len(author_papers)
        rows   = "".join(_paper_row(offset + i, p, "keywords: " + ", ".join(m))
                         for i, (p, m) in enumerate(kw_papers, 1))
        sections.append(_section(f"Top {len(kw_papers)} keyword matches", rows))

    kw_line = (f'<div style="font-size:12px;color:#888;margin-top:4px;">'
               f'Keywords: <span style="color:#555;">{kw_list}</span></div>') if kw_list else ""

    return f"""<!DOCTYPE html>
<html>
<body style="font-family:Helvetica,Arial,sans-serif;background:#f5f5f5;margin:0;padding:20px;">
<table style="max-width:640px;margin:0 auto;background:#fff;border:1px solid #ddd;border-collapse:collapse;">
  <tr><td style="background:#b31b1b;padding:16px 24px;">
    <div style="color:#fff;font-size:18px;font-weight:bold;">the arXiv thing
      <span style="font-weight:normal;opacity:0.8;font-size:14px;"> // weekly digest</span>
    </div>
    <div style="color:rgba(255,255,255,0.7);font-size:12px;margin-top:4px;">{week_start} – {week_end}</div>
  </td></tr>
  <tr><td style="padding:16px 24px 0;">
    {kw_line}
  </td></tr>
  <tr><td style="padding:0 24px 24px;">
    <table style="width:100%;border-collapse:collapse;">{"".join(sections)}</table>
  </td></tr>
  <tr><td style="padding:12px 24px;border-top:1px solid #eee;font-size:11px;color:#bbb;text-align:center;">
    <a href="https://arxiv-curator.fly.dev" style="color:#bbb;">open app</a> &middot;
    <a href="https://arxiv-curator.fly.dev/settings" style="color:#bbb;">email settings</a>
  </td></tr>
</table>
</body>
</html>"""


def send_weekly_digest(force: bool = False) -> None:
    """Send the weekly digest to all users whose preferences match today's day of week.

    force=True bypasses the day-of-week check (used for manual test triggers).
    """
    from utils.supabase_client import get_admin_client
    from datetime import datetime
    from zoneinfo import ZoneInfo

    gmail_user     = os.environ.get("GMAIL_USER")
    gmail_password = os.environ.get("GMAIL_APP_PASSWORD")
    if not gmail_user or not gmail_password:
        print("Weekly digest skipped: GMAIL_USER or GMAIL_APP_PASSWORD not configured")
        return

    today_dow = datetime.now(ZoneInfo("America/Chicago")).weekday()  # 0=Mon … 6=Sun
    db     = get_admin_client()
    papers = _get_week_papers()
    if not papers:
        print("Weekly digest: no papers this week")
        return

    subject = f"arXiv digest — week of {(date.today() - timedelta(days=6)).strftime('%b %d')}"
    users   = db.auth.admin.list_users()
    sent    = 0

    # Open a single SMTP connection and reuse it for all recipients to avoid
    # reconnecting for every user.
    with smtplib.SMTP("smtp.gmail.com", 587) as server:
        server.starttls()
        server.login(gmail_user, gmail_password)

        for user in users:
            email   = getattr(user, "email", None)
            user_id = getattr(user, "id", None)
            if not email or not user_id:
                continue

            pref_result = db.table("email_prefs").select("*").eq("user_id", user_id).execute()
            prefs       = pref_result.data[0] if pref_result.data else {}

            kw_enabled   = prefs.get("kw_enabled",   True)   # default True for users with no saved prefs
            auth_enabled = prefs.get("auth_enabled",  False)
            kw_days      = prefs.get("kw_days",       [4])    # default: Friday
            auth_days    = prefs.get("auth_days",     [])
            kw_limit     = max(1, int(prefs.get("kw_limit", 20)))

            send_kw   = kw_enabled   and (force or today_dow in kw_days)
            send_auth = auth_enabled and (force or today_dow in auth_days)
            if not send_kw and not send_auth:
                continue

            kw_papers: list[tuple[dict, list[str]]] = []
            keywords:  list[str]                    = []
            if send_kw:
                kw_data  = db.table("keywords").select("keyword").eq("user_id", user_id).execute()
                keywords = [r["keyword"] for r in kw_data.data]
                if keywords:
                    kw_papers = _top_by_keywords(papers, keywords, kw_limit)

            author_papers: list[tuple[dict, list[str]]] = []
            if send_auth:
                auth_data = db.table("followed_authors").select("author_name").eq("user_id", user_id).execute()
                authors   = [r["author_name"] for r in auth_data.data]
                if authors:
                    exclude       = {p.get("id") for p, _ in kw_papers}
                    author_papers = _by_authors(papers, authors, exclude)

            if not kw_papers and not author_papers:
                continue

            html = _build_html(kw_papers, author_papers, keywords)
            msg  = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"]    = gmail_user
            msg["To"]      = email
            msg.attach(MIMEText(html, "html"))

            try:
                server.sendmail(gmail_user, email, msg.as_string())
                sent += 1
                print(f"  Digest sent to {email} (kw:{len(kw_papers)} auth:{len(author_papers)})")
            except Exception as e:
                print(f"  Failed to send to {email}: {e}")

    print(f"Weekly digest done: {sent} emails sent")
