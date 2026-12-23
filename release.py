"""The 'New release' spot on /gallery ({{latest_release}} in a page).

"The new release" is the newest clip in Notion's Content Workflow database whose
Release Date has arrived (New York date, the site's main audience) and that has at
least one store link. The site rebuilds every day (see .github/workflows/build.yml),
so the spot moves on by itself on release day.

Where it reads from:
  - Notion, when the NOTION_TOKEN secret is set on this repository (an internal
    integration that the Content Workflow database is shared with). Title comes from
    the page's "ManyVids Title" heading (else the Title property), the teaser from
    the first sentences under its "Description" heading.
  - Otherwise, or if Notion can't be reached, src/data/releases.json.
Uses only the standard library, so the build needs nothing new installed.
"""
import datetime as dt
import html
import json
import os
import re
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

DATABASE_ID = "369a3117ef6e803ab8d5d4846ce7be09"
NOTION = "https://api.notion.com/v1"
STORES = [("C4S Link", "Clips4Sale"), ("ManyVids Link", "ManyVids"),
          ("IWC Link", "IWantClips"), ("Clips.com Link", "Clips.com")]
TEASER_MAX = 230


def today_ny():
    return dt.datetime.now(ZoneInfo("America/New_York")).date()


def clean_url(u):
    u = (u or "").strip()
    return u if re.match(r"https://[^\s\"'<>]+$", u) else ""


def teaser(text):
    """First sentence(s) of a description, up to about TEASER_MAX characters."""
    text = " ".join((text or "").split())
    sentences = re.findall(r"[^.!?]+[.!?]+[\"'”’]?", text) or [text]
    out = ""
    for s in sentences:
        s = s.strip()
        if out and len(out) + 1 + len(s) > TEASER_MAX:
            break
        out = (out + " " + s).strip()
    if len(out) > TEASER_MAX + 40:  # one very long first sentence
        out = out[:TEASER_MAX].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return out


# ---------- Notion ----------

def _notion(method, path, body=None):
    req = urllib.request.Request(
        f"{NOTION}{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {os.environ['NOTION_TOKEN'].strip()}",
                 "Notion-Version": "2022-06-28", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def _plain(rich):
    return "".join(x.get("plain_text", "") for x in rich or [])


def _prop(p):
    if not p:
        return ""
    t = p.get("type")
    if t == "url":
        return p.get("url") or ""
    if t in ("title", "rich_text"):
        return _plain(p.get(t))
    return ""


def _sections(page_id):
    """{heading text (lowercase): text of the paragraphs under it}"""
    out, current, cursor = {}, None, None
    while True:
        q = "?page_size=100" + (f"&start_cursor={cursor}" if cursor else "")
        r = _notion("GET", f"/blocks/{page_id}/children{q}")
        for b in r.get("results", []):
            t = b.get("type", "")
            data = b.get(t, {})
            if t.startswith("heading_"):
                current = _plain(data.get("rich_text")).strip().lower()
                out.setdefault(current, "")
            elif current and t == "paragraph":
                txt = _plain(data.get("rich_text")).strip()
                if txt:
                    out[current] = (out[current] + " " + txt).strip()
        if not r.get("has_more"):
            return out
        cursor = r.get("next_cursor")


def from_notion(today):
    body = {"filter": {"property": "Release Date", "date": {"on_or_before": today.isoformat()}},
            "sorts": [{"property": "Release Date", "direction": "descending"}], "page_size": 25}
    for page in _notion("POST", f"/databases/{DATABASE_ID}/query", body).get("results", []):
        props = page["properties"]
        links = {label: clean_url(_prop(props.get(key))) for key, label in STORES}
        links = {k: v for k, v in links.items() if v}
        if not links:
            continue
        sec = _sections(page["id"])
        return {"date": (props.get("Release Date", {}).get("date") or {}).get("start", "")[:10],
                "title": sec.get("manyvids title") or _prop(props.get("Title")),
                "teaser": teaser(sec.get("description", "")),
                "links": links}
    return None


# ---------- backup list ----------

def from_file(path, today):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    due = [r for r in data.get("releases", [])
           if r.get("date", "") <= today.isoformat() and any(clean_url(u) for u in r.get("links", {}).values())]
    return max(due, key=lambda r: r["date"]) if due else None


def latest(data_file, today=None):
    today = today or today_ny()
    if os.environ.get("NOTION_TOKEN", "").strip():
        try:
            rel = from_notion(today)
            print(f"New release spot: from Notion: {rel['title'] if rel else 'none due'}")
            if rel:
                return rel
        except Exception as e:  # never break the site build over this spot
            print(f"New release spot: Notion failed ({e}); using {Path(data_file).name}")
    rel = from_file(data_file, today)
    print(f"New release spot: from {Path(data_file).name}: {rel['title'] if rel else 'none due'}")
    return rel


def render(rel):
    """HTML for the spot, or '' when there's nothing to show."""
    if not rel:
        return ""
    e = lambda s: html.escape(str(s), quote=True)
    d = dt.date.fromisoformat(rel["date"])
    when = f"{d.strftime('%B')} {d.day}, {d.year}"
    order = [label for _, label in STORES]
    links = [(k, clean_url(v)) for k, v in sorted(rel["links"].items(),
             key=lambda kv: order.index(kv[0]) if kv[0] in order else 99) if clean_url(v)]
    btns = "".join(f'<a class="btn {"btn-red" if i == 0 else "btn-ghost"}" href="{e(u)}" rel="noopener">'
                   f'{"Watch it on " if i == 0 else ""}{e(k)}</a>' for i, (k, u) in enumerate(links))
    blurb = f'<p class="muted">{e(rel["teaser"])}</p>' if rel.get("teaser") else ""
    return ('<section class="section" id="new-release" aria-labelledby="new-release-title">'
            '<div class="wrap"><article class="card release">'
            '<p class="eyebrow">New release <span class="release-date">Out '
            f'<time datetime="{e(rel["date"])}">{e(when)}</time></span></p>'
            f'<h2 id="new-release-title">{e(rel["title"])}</h2>{blurb}'
            f'<div class="btn-row">{btns}</div></article></div></section>')


# ---------- top sellers ({{top_clips}}) ----------

def render_top_clips(data_file, image_fn):
    """Grid of clips from src/data/top-clips.json: cover, title, length, buy buttons."""
    clips = json.loads(Path(data_file).read_text(encoding="utf-8")).get("clips", [])
    e = lambda s: html.escape(str(s), quote=True)
    cards = []
    for c in clips:
        links = [(k, clean_url(v)) for k, v in c.get("links", {}).items() if clean_url(v)]
        if not links:
            continue
        main_name, main_url = links[0]
        also = "".join(f' <a href="{e(u)}" rel="noopener">{e(k)}</a>' for k, u in links[1:])
        also = f'<p class="clip-also small muted">Also on{also}</p>' if also else ""
        mins = c.get("length", "")
        meta = f'<p class="clip-meta small muted">{e(mins)}</p>' if mins else ""
        cards.append(
            f'<article class="clip-card"><a class="clip-thumb" href="{e(main_url)}" rel="noopener">'
            f'{image_fn(c.get("cover", ""), "Cover for " + c["title"])}</a>'
            f'<div class="clip-body"><h3>{e(c["title"])}</h3>{meta}'
            f'<div class="btn-row"><a class="btn btn-red btn-sm" href="{e(main_url)}" rel="noopener">Buy on {e(main_name)}</a></div>'
            f'{also}</div></article>')
    if not cards:
        return ""
    return ('<section class="section" id="top-clips" aria-labelledby="top-clips-title"><div class="wrap stack-lg">'
            '<div class="stack"><p class="eyebrow">Top sellers</p><h2 id="top-clips-title">My most wanted clips</h2>'
            '<p class="muted">The clips my pets buy the most. Pick one and do as you&rsquo;re told.</p></div>'
            f'<div class="clip-grid">{"".join(cards)}</div></div></section>')
