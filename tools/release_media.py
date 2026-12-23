"""Covers and 10-second trailer previews for the gallery's release cards.

Runs in the "Build site" action before build.py. For each recent release that
release.py finds in Notion, it takes the clip's Title Card Link and Trailer Link
(Google Drive), makes a 640x360 cover and a silent 10-second preview, and uploads
them by FTP to the web host, into release-media/ beside public_html (a site
deploy replaces public_html, so the files can't live inside it). The site serves
them at /media/covers/<id>.jpg and /media/trailers/<id>.mp4 through
src/static/release-media.php.
The videos never go into GitHub. Files already on the host are skipped, so each
clip is only processed once.

It writes media-manifest.json for build.py: which covers and trailers are on the host.
It does nothing (and never fails the build) unless these secrets are set:
  NOTION_TOKEN, GOOGLE_SERVICE_ACCOUNT_JSON, FTP_HOST, FTP_USER, FTP_PASSWORD
Optional: FTP_MEDIA_DIR (folder on the host; default: release-media beside the site's public_html, found by itself), PREVIEW_START (seconds, default 1),
PREVIEW_SECONDS (default 10).
"""
import ftplib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import release  # noqa: E402

MANIFEST = ROOT / "media-manifest.json"
NEED = ["NOTION_TOKEN", "GOOGLE_SERVICE_ACCOUNT_JSON", "FTP_HOST", "FTP_USER", "FTP_PASSWORD"]
DRIVE_ID = re.compile(r"/d/([A-Za-z0-9_-]{20,})|[?&]id=([A-Za-z0-9_-]{20,})")


def drive_session():
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    info = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/drive.readonly"])
    return AuthorizedSession(creds)


def drive_download(session, link, dest):
    m = DRIVE_ID.search(link or "")
    if not m:
        raise RuntimeError("not a Drive file link")
    fid = m.group(1) or m.group(2)
    with session.get(f"https://www.googleapis.com/drive/v3/files/{fid}?alt=media&supportsAllDrives=true",
                     stream=True, timeout=300) as r:
        if r.status_code != 200:
            raise RuntimeError(f"Drive HTTP {r.status_code} (is the file shared with the service account?)")
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def make_cover(src, out):
    ffmpeg("-i", src, "-vf", "scale=640:360:force_original_aspect_ratio=increase,crop=640:360",
           "-frames:v", "1", "-q:v", "4", out)


def make_preview(src, out):
    start = os.environ.get("PREVIEW_START") or "1"
    secs = os.environ.get("PREVIEW_SECONDS") or "10"
    ffmpeg("-ss", start, "-i", src, "-t", secs, "-an",
           "-vf", "scale=640:360:force_original_aspect_ratio=increase,crop=640:360",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", out)


class Host:
    def __init__(self):
        host = re.sub(r"^[a-z]+://", "", os.environ["FTP_HOST"].strip()).strip("/")
        # GitHub's runners can't reach IPv6 hosts, so connect over IPv4
        ip = (os.environ.get("FTP_SERVER_IP") or "").strip() or \
            socket.getaddrinfo(host, 21, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
        print(f"Release media: connecting to the web host over FTP")
        for attempt in range(1, 4):
            try:
                self.ftp = ftplib.FTP_TLS(timeout=60)
                self.ftp.connect(ip, 21)
                self.ftp.login(os.environ["FTP_USER"].strip(), os.environ["FTP_PASSWORD"].strip())
                self.ftp.prot_p()
                break
            except (OSError, ftplib.Error) as e:
                print(f"Release media: FTP attempt {attempt} failed ({e})")
                if attempt == 3:
                    raise
                time.sleep(20)
        root = self._find_site_root()
        parent = root.rsplit("/", 1)[0] if "/" in root else ""
        self.base = (os.environ.get("FTP_MEDIA_DIR") or (parent + "/release-media")).strip("/")
        print(f"Release media: host folder {self.base}")

    def _find_site_root(self):
        """Hostinger's main FTP login opens above the website: find its public_html."""
        top = set(self.ftp.nlst())
        if "public_html" in top:
            return "public_html"
        if "domains" in top:
            self.ftp.cwd("domains")
            sites = set(self.ftp.nlst())
            self.ftp.cwd("/")
            if "electrasantiago.com" in sites:
                return "domains/electrasantiago.com/public_html"
        return ""

    def _cd(self, sub):
        self.ftp.cwd("/")
        for part in f"{self.base}/{sub}".strip("/").split("/"):
            try:
                self.ftp.cwd(part)
            except ftplib.error_perm:
                self.ftp.mkd(part)
                self.ftp.cwd(part)

    def names(self, sub):
        self._cd(sub)
        try:
            return {n.rsplit("/", 1)[-1] for n in self.ftp.nlst()}
        except ftplib.error_perm:
            return set()

    def upload(self, sub, name, path):
        self._cd(sub)
        with open(path, "rb") as f:
            self.ftp.storbinary(f"STOR {name}", f)


def check_drive(rels):
    """Without the FTP secrets: only check that each title card and trailer can be read from Drive."""
    drive = drive_session()
    for r in rels:
        for what, link in (("title card", r.get("cover_src")), ("trailer", r.get("trailer_src"))):
            m = DRIVE_ID.search(link or "")
            if not m:
                print(f"Release media check: {r['title']}: no {what} link in Notion")
                continue
            fid = m.group(1) or m.group(2)
            resp = drive.get(f"https://www.googleapis.com/drive/v3/files/{fid}?fields=name,size&supportsAllDrives=true", timeout=60)
            print(f"Release media check: {r['title']}: {what} "
                  + ("readable" if resp.status_code == 200 else f"NOT readable (HTTP {resp.status_code})"))


def main():
    missing = [k for k in NEED if not os.environ.get(k, "").strip()]
    if missing:
        print("Release media: skipped, missing secrets: " + ", ".join(missing))
        if all(os.environ.get(k, "").strip() for k in ("NOTION_TOKEN", "GOOGLE_SERVICE_ACCOUNT_JSON")):
            check_drive([r for r in release.recent(ROOT / "src" / "data" / "releases.json") if r.get("key")])
        return
    rels = [r for r in release.recent(ROOT / "src" / "data" / "releases.json") if r.get("key")]
    host = Host()
    covers, trailers = host.names("covers"), host.names("trailers")
    drive = drive_session()
    with tempfile.TemporaryDirectory() as tmp:
        for r in rels:
            key = r["key"]
            for kind, have, src_link, name, make in (
                    ("covers", covers, r.get("cover_src"), f"{key}.jpg", make_cover),
                    ("trailers", trailers, r.get("trailer_src"), f"{key}.mp4", make_preview)):
                if name in have or not src_link:
                    continue
                try:
                    raw, out = os.path.join(tmp, "raw"), os.path.join(tmp, name)
                    drive_download(drive, src_link, raw)
                    make(raw, out)
                    host.upload(kind, name, out)
                    have.add(name)
                    print(f"Release media: uploaded {kind}/{name} ({r['title']})")
                except Exception as e:
                    print(f"Release media: {kind} for {r['title']} failed: {e}")
    MANIFEST.write_text(json.dumps({
        "covers": sorted(n[:-4] for n in covers if n.endswith(".jpg")),
        "trailers": sorted(n[:-4] for n in trailers if n.endswith(".mp4"))}), encoding="utf-8")


def assume_manifest():
    """Host unreachable: list every release with Drive links, as earlier runs will have uploaded
    them. A cover that turns out to be missing falls back to the title on the page."""
    rels = [r for r in release.recent(ROOT / "src" / "data" / "releases.json") if r.get("key")]
    MANIFEST.write_text(json.dumps({
        "covers": sorted(r["key"] for r in rels if r.get("cover_src")),
        "trailers": sorted(r["key"] for r in rels if r.get("trailer_src"))}), encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # never break the site build over the media
        print(f"Release media: stopped ({e}); the gallery uses the media already on the host.")
        try:
            if os.environ.get("NOTION_TOKEN", "").strip():
                assume_manifest()
        except Exception as e2:
            print(f"Release media: couldn't list releases ({e2})")
