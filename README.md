# electrasantiago.com

Static site. Edit files in `src/` on the `main` branch.

How it goes live: every push to `main` runs the "Build site" GitHub Action, which builds the site and puts the finished files on the `live` branch. Hostinger deploys the `live` branch to `public_html`. Never edit `live` by hand; it is replaced on every build.

To build locally: `pip install markdown`, then `python3 build.py` (output in `public/`).

- `src/site.json`: links, nav, footer, contact email, Telegram, form ids and form endpoints.
- `src/pages/*.html`: one file per page; the `<!--meta {...} -->` block sets the URL, search title, description and structured data.
- `src/posts/*.md`: blog posts, one per file (see `src/posts/README.md`).
- `src/images/`: photos, named as the placeholders show (e.g. `gallery-01.jpg`, `about-portrait.jpg`, `og-share.jpg` for link previews). A missing photo shows a placeholder.
- `src/assets/`: styles and the small script (menu, 18+ notice, copy buttons, forms).

`python3 build.py --preview` builds a self-contained preview into `preview/`.

## Gallery release cards

Covers and trailers are stored on the host in `release-media/` beside `public_html` (a deploy replaces `public_html`) and served at `/media/...` by `release-media.php`. (/gallery)
- The New release spot and Recent releases grid come from Notion's Content Workflow (see `release.py`): the newest clips whose Release Date has arrived (New York date) and that have a store link, with a buy button for each store link.
- `tools/release_media.py` makes each release's cover and a 10-second silent trailer preview from its Title Card Link and Trailer Link in Drive, and uploads them by FTP to `media/` on the web host (never into GitHub).
- Secrets: NOTION_TOKEN, GOOGLE_SERVICE_ACCOUNT_JSON, FTP_HOST, FTP_USER, FTP_PASSWORD. Without them the page uses `src/data/releases.json` and covers in `src/images`.
- The daily 13:00 UTC rebuild picks up new releases and new store links.
