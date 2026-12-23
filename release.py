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
import urllib.error
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

DATABASE_ID = "369a3117ef6e803ab8d5d4846ce7be09"
DATA_SOURCE_ID = "369a3117-ef6e-805c-804a-000b9608bfe8"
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

def _notion(method, path, body=None, version="2022-06-28"):
    req = urllib.request.Request(
        f"{NOTION}{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {os.environ['NOTION_TOKEN'].strip()}",
                 "Notion-Version": version, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("message", "")
        except ValueError:
            msg = ""
        raise RuntimeError(f"Notion {path}: HTTP {e.code} {msg}".strip()) from None


def _query(body):
    """Rows of Content Workflow. Newer Notion databases are queried through their data source."""
    try:
        return _notion("POST", f"/data_sources/{DATA_SOURCE_ID}/query", body, version="2025-09-03")
    except RuntimeError as first:
        try:
            return _notion("POST", f"/databases/{DATABASE_ID}/query", body)
        except RuntimeError as second:
            raise RuntimeError(f"{first}; {second}") from None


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


UPCOMING_DAYS = 45


def from_notion(today, n):
    """Released clips (Release Date arrived, a store link) newest first, then clips coming
    in the next UPCOMING_DAYS soonest first, n in all."""
    until = today + dt.timedelta(days=UPCOMING_DAYS)
    body = {"filter": {"property": "Release Date", "date": {"on_or_before": until.isoformat()}},
            "sorts": [{"property": "Release Date", "direction": "descending"}], "page_size": 60}
    released, upcoming = [], []
    for page in _query(body).get("results", []):
        props = page["properties"]
        date = (props.get("Release Date", {}).get("date") or {}).get("start", "")[:10]
        links = {label: clean_url(_prop(props.get(key))) for key, label in STORES}
        links = {k: v for k, v in links.items() if v}
        soon = date > today.isoformat()
        if not soon and not links:
            continue
        (upcoming if soon else released).append((page, props, date, links))
    out = []
    for page, props, date, links in released + sorted(upcoming, key=lambda x: x[2]):
        sec = _sections(page["id"])
        key = page["id"].replace("-", "")
        out.append({"date": date, "upcoming": date > today.isoformat(),
                    "title": sec.get("manyvids title") or _prop(props.get("Title")),
                    "teaser": teaser(sec.get("description", "")),
                    "links": links, "key": key,
                    "trailer_src": _prop(props.get("Trailer Link")),
                    "cover_src": _prop(props.get("Title Card Link"))})
        if len(out) >= n:
            break
    return out


# ---------- backup list ----------

def from_file(path, today, n):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    t, until = today.isoformat(), (today + dt.timedelta(days=UPCOMING_DAYS)).isoformat()
    rows = data.get("releases", [])
    due = [r for r in rows if r.get("date", "") <= t and any(clean_url(u) for u in r.get("links", {}).values())]
    soon = [dict(r, upcoming=True) for r in rows if t < r.get("date", "") <= until]
    return (sorted(due, key=lambda r: r["date"], reverse=True) + sorted(soon, key=lambda r: r["date"]))[:n]


def recent(data_file, today=None, n=11):
    """Newest released clips first (the first one is the New release spot)."""
    today = today or today_ny()
    if os.environ.get("NOTION_TOKEN", "").strip():
        try:
            rels = from_notion(today, n)
            print(f"Releases: from Notion: {len(rels)}")
            if rels:
                # use a cover kept in src/images (named in the data file) until the web host has one
                saved = {(r.get("date"), r.get("title")): r.get("cover") for r in
                         json.loads(Path(data_file).read_text(encoding="utf-8")).get("releases", [])}
                for r in rels:
                    r.setdefault("cover", saved.get((r["date"], r["title"])) or "")
                return rels
        except Exception as e:  # never break the site build over this
            print(f"Releases: Notion failed ({e}); using {Path(data_file).name}")
    rels = from_file(data_file, today, n)
    print(f"Releases: from {Path(data_file).name}: {len(rels)}")
    return rels


def latest(data_file, today=None):
    rels = [r for r in recent(data_file, today) if not r.get("upcoming")]
    return rels[0] if rels else None


STORE_ORDER = ["Clips4Sale", "Clips.com", "ManyVids", "IWantClips"]
E = lambda x: html.escape(str(x), quote=True)


def _links(rel):
    links = [(k, clean_url(v)) for k, v in rel.get("links", {}).items() if clean_url(v)]
    return sorted(links, key=lambda kv: STORE_ORDER.index(kv[0]) if kv[0] in STORE_ORDER else 99)


def _when(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def _buttons(rel, small=False):
    """A button for every store that has a link in Notion: Clips4Sale (red) first, then
    Clips.com, ManyVids and IWantClips. A store gets its button on the first daily
    rebuild after its link is added."""
    sm = " btn-sm" if small else ""
    btns = "".join(f'<a class="btn {"btn-red" if i == 0 else "btn-ghost"}{sm}" href="{E(u)}" rel="noopener">Buy on {E(k)}</a>'
                   for i, (k, u) in enumerate(_links(rel)))
    return f'<div class="btn-row">{btns}</div>'


def _manifest():
    """What tools/release_media.py has put on the web host this run: {"covers": [...], "trailers": [...]}."""
    f = Path(__file__).resolve().parent / "media-manifest.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


MEDIA = _manifest()


def _thumb(rel, find_image_fn, image_fn):
    """Title card, and the clip's own trailer, from the web host when release_media.py made them,
    otherwise from src/images and the data file."""
    key = rel.get("key", "")
    cover = rel.get("cover", "")
    first = _links(rel)[0][1] if _links(rel) else "#"
    alt = "Cover for " + rel["title"]
    if key and key in MEDIA.get("covers", []):
        poster = f"/media/covers/{key}.jpg"
        fallback = E(f'<span class="clip-nocover"><span>{E(rel["title"])}</span></span>')
        inner = (f'<img src="{E(poster)}" alt="{E(alt)}" loading="lazy" decoding="async" '
                 f'onerror="this.outerHTML=this.dataset.fallback" data-fallback="{fallback}">')
    elif cover and find_image_fn(cover):
        poster = find_image_fn(cover)
        inner = image_fn(cover, alt)
    else:
        poster = ""
        inner = f'<span class="clip-nocover"><span>{E(rel["title"])}</span></span>'
    trailer = rel.get("trailer") or ""
    if key and key in MEDIA.get("trailers", []):
        trailer = f"/media/trailers/{key}.mp4"
    if rel.get("upcoming") or first == "#":
        return (f'<span class="clip-thumb" tabindex="0" data-trailer="{E(trailer)}" data-poster="{E(poster or "")}">'
                f'{inner}<span class="clip-play" aria-hidden="true"></span></span>')
    return (f'<a class="clip-thumb" href="{E(first)}" rel="noopener" data-trailer="{E(trailer)}" data-poster="{E(poster or "")}">'
            f'{inner}<span class="clip-play" aria-hidden="true"></span></a>')


def render(rel, find_image_fn=lambda n: None, image_fn=None):
    """HTML for the New release spot, or '' when there's nothing to show."""
    if not rel:
        return ""
    blurb = f'<p class="muted">{E(rel["teaser"])}</p>' if rel.get("teaser") else ""
    thumb = _thumb(rel, find_image_fn, image_fn) if image_fn else ""
    return ('<section class="section" id="new-release" aria-labelledby="new-release-title">'
            f'<div class="wrap"><article class="card release{" has-thumb" if thumb else ""}">{thumb}<div class="release-body stack">'
            '<p class="eyebrow">New release <span class="release-date">Out '
            f'<time datetime="{E(rel["date"])}">{E(_when(rel["date"]))}</time></span></p>'
            f'<h2 id="new-release-title">{E(rel["title"])}</h2>{blurb}'
            f'{_buttons(rel)}</div></article></div></section>')


def render_recent(rels, find_image_fn, image_fn):
    """Grid of the releases before the newest one."""
    if not rels:
        return ""
    def card(r):
        soon = r.get("upcoming")
        meta = ("Coming " if soon else "Out ") + f'<time datetime="{E(r["date"])}">{E(_when(r["date"]))}</time>'
        foot = ('<p class="small muted">Buy buttons appear on release day.</p>' if soon
                else _buttons(r, small=True))
        return (f'<article class="clip-card{" is-upcoming" if soon else ""}">{_thumb(r, find_image_fn, image_fn)}'
                f'<div class="clip-body"><p class="clip-meta small muted">{meta}</p>'
                f'<h3>{E(r["title"])}</h3>{foot}</div></article>')
    cards = "".join(card(r) for r in rels)
    return ('<section class="section" id="recent-releases" aria-labelledby="recent-title"><div class="wrap stack-lg">'
            '<div class="stack"><p class="eyebrow">Recent releases</p><h2 id="recent-title">Fresh from my studio</h2>'
            '<p class="muted">Hover over a clip, or scroll to it on your phone, to watch the trailer. Then buy it and do as you&rsquo;re told.</p></div>'
            f'<div class="clip-grid">{cards}</div></div></section>')


TRAILER_JS = """<script>(function(){var still=matchMedia("(prefers-reduced-motion: reduce)").matches,lite=navigator.connection&&navigator.connection.saveData;if(still||lite)return;
var touch=matchMedia("(hover: none)").matches,HOLD=2500;
function vid(a){var v=a.querySelector("video");if(v)return v;var src=a.getAttribute("data-trailer");if(!src)return null;v=document.createElement("video");v.muted=true;v.loop=!touch;v.playsInline=true;v.setAttribute("playsinline","");v.preload="none";var p=a.getAttribute("data-poster");if(p)v.poster=p;v.src=src;v.className="clip-video";v.onerror=function(){v.remove();a.classList.remove("playing")};v.addEventListener("playing",function(){if(a._want)a.classList.add("playing")});if(touch)v.addEventListener("ended",function(){a.classList.remove("playing")});a.appendChild(v);return v}
function on(a){a._want=true;var v=vid(a);if(!v)return;if(touch)v.currentTime=0;var p=v.play();if(p&&p.catch)p.catch(function(){})}
function off(a){a._want=false;clearTimeout(a._t);var v=a.querySelector("video");a.classList.remove("playing");if(v)v.pause()}
var all=document.querySelectorAll(".clip-thumb[data-trailer]:not([data-trailer=''])");
if(touch&&"IntersectionObserver"in window){var io=new IntersectionObserver(function(es){es.forEach(function(e){var a=e.target;if(e.isIntersecting){clearTimeout(a._t);a._t=setTimeout(function(){on(a)},HOLD)}else off(a)})},{threshold:.9});all.forEach(function(a){io.observe(a)})}
else all.forEach(function(a){a.addEventListener("mouseenter",function(){on(a)});a.addEventListener("mouseleave",function(){off(a)});a.addEventListener("focus",function(){on(a)});a.addEventListener("blur",function(){off(a)})});})();</script>"""
