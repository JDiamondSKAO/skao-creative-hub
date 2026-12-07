"""Sync Canto's staff media folder to the Creative Hub.

Reads every album under a Canto folder path (default "Staff media library"),
takes each album's newest images, makes web-sized thumbnails and publishes them
with a small manifest (canto-showcase.json) as attachments on one Hub page.
The theme reads the manifest from Confluence, so staff browsers never need a
Canto token and never see an expiring Canto link.

Adapted from the Canto client in canto-metadata-assistant, with what testing
against SKAO's Canto showed (September 2026):
- OAuth client credentials work at https://oauth.canto.global/oauth/api/oauth2/token
  (not the tenant host) and answer in camelCase (accessToken, expiresIn).
- /api/v1/album returns the web app, so albums are listed with /search?scheme=album
  (namePath, size); /album/{id} returns an album's contents.
- url.directUrlPreview gives an 800 px JPEG for images and a poster frame for videos,
  served from a CDN after a redirect. Too soft for the slideshow (tested October 2026):
  url.preview + '/{size}' returns Canto's large preview instead, about 2050 px on the
  long side for any size above 800, so that is fetched first.
Albums are grouped into collections by path (e.g. "Image bank - Staff/SKA-Low").
Videos (December 2026): each shows once, in its best version (landscape, not a social cut, subtitled, sharpest),
under its tidied file name. Video and animation shows a short gallery of the best (VIDEO_GALLERY, six): the videos
named in dev/canto-videos.json first, in that order, each with the frame to use as its poster, then one from each
upload batch, tagged first, then newest. Otherwise a video keeps Canto's poster, unless that is a blank opening
frame, when it gets the liveliest of a few frames from the video. Frames are read straight from Canto's signed
original with ffmpeg (seeking, so only a little of each file is fetched); without ffmpeg, Canto's posters stay.

Environment
  CANTO_DOMAIN        subdomain, e.g. "skao"
  CANTO_API_KEY       direct API token, or CANTO_APP_ID and CANTO_APP_SECRET
  CANTO_FOLDER_PATH   namePath prefix to publish (default "Staff media library")
  CANTO_PORTAL        private portal that shows the staff folder (default "SKAOStaff"). Tiles open the asset in
                      that portal (/v/{portal}/album/{album}?column=image&id={id}); staff sign in as Consumers
                      with access to that portal only. "library": links open the asset over its album in the Canto library
                      (/album/{album}?column=image&id=..., so closing returns to that album), which needs a Canto login with access to the folder.
                      Don't point this at a portal that doesn't include the staff folder: Canto then says the
                      album "cannot be accessed" and offers to remove the file's record.
  CANTO_ASSET_URL, CANTO_ALBUM_URL, CANTO_FOLDER_URL  override any of the three link templates
  CANTO_FEATURE_TAG   Canto tag or keyword that pins an asset to Highlights (default "Hub feature"). Files with it, of any
                      kind (videos, images, documents), uploaded in the last CANTO_NEW_DAYS days (default 90), are also
                      listed in the manifest as "new": the homepage's Just added shows them beside the Hub's own files.
  CANTO_POOL          newest assets considered per album (default 100)
  CANTO_GROUP_DEPTH   path levels below the folder that define a collection (default 2), after a wrapper folder all
                      albums share
  CANTO_ORDER         collections to list first, comma-separated (default "SKA-Low,SKA-Mid,Featured images,Hero shots,Promo videos")
  CANTO_VIDEOS        the gallery's picks (default dev/canto-videos.json): {"videos": {"Canto file name.mp4": 0.4, ...}},
                      in order, each with the point to take its poster from (a share of its length), or null for Canto's
  CANTO_OAUTH_URL     token endpoint, default https://oauth.canto.global/oauth/api/oauth2/token
  CANTO_MIN_ASSETS    leave out collections with fewer images or videos than this (default 3)
  CONFLUENCE_BASE     e.g. https://confluence.skatelescope.org
  CONFLUENCE_TOKEN    personal access token of the account that owns the sync
  CONFLUENCE_PAGE_ID  Hub page that holds the attachments

Usage
  python3 scripts/canto_sync.py --dry-run --out build/canto   # fetch from Canto, write files locally
  python3 scripts/canto_sync.py                               # fetch and publish to Confluence
  python3 scripts/canto_sync.py --self-test
Options: --per-album N (default 16), --width PX (default 2000, sharp in the full-width slideshow), --prune (remove stale canto-* thumbnails),
         --env FILE (read KEY=VALUE settings from a local file, e.g. dev/canto.env; values already set in the environment win)
"""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, HTTPRedirectHandler, HTTPSHandler, build_opener
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from statistics import fmean, pstdev
from itertools import zip_longest
import getpass, io, json, os, re, shutil, ssl, subprocess, sys, tempfile, time, uuid

MANIFEST = 'canto-showcase.json'
THUMB_PREFIX = 'canto-'

def log(msg): print(msg, file=sys.stderr, flush=True)

class _DropAuthOnRedirect(HTTPRedirectHandler):
    """Like requests: never forward the Canto token to another host (Canto previews redirect to a CDN)."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urlsplit(newurl).hostname != urlsplit(req.full_url).hostname:
            new.headers.pop('Authorization', None); new.unredirected_hdrs.pop('Authorization', None)
        return new

def _tls_context():
    """Verify HTTPS with the system bundle, or certifi's where Python ships without one (python.org builds on macOS)."""
    paths = ssl.get_default_verify_paths()
    if os.environ.get('SSL_CERT_FILE') or (paths.cafile and os.path.exists(paths.cafile)):
        return ssl.create_default_context()
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()

_opener = build_opener(HTTPSHandler(context=_tls_context()), _DropAuthOnRedirect)

class _NoRedirect(HTTPRedirectHandler):
    """Stop at a redirect, so its Location can be read (it comes back as an HTTPError)."""
    def redirect_request(self, *args, **kwargs): return None

_no_redirect = build_opener(HTTPSHandler(context=_tls_context()), _NoRedirect)

def http(method, url, headers=None, data=None, retries=4):
    """HTTP with retry and backoff on 429 and 5xx, honouring Retry-After."""
    for attempt in range(retries + 1):
        try:
            with _opener.open(Request(url, data=data, headers=headers or {}, method=method), timeout=60) as r:
                return r.status, r.read(), dict(r.headers)
        except HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                wait = float(e.headers.get('Retry-After') or 2 ** attempt)
                log(f'  {e.code} from {url.split("?")[0]}; retrying in {wait:.0f}s'); time.sleep(min(wait, 60)); continue
            raise
        except URLError:
            if attempt < retries: time.sleep(2 ** attempt); continue
            raise

# ---------- Canto ----------

class Canto:
    def __init__(self, domain, api_key=None, app_id=None, app_secret=None, oauth_url=None):
        self.domain, self.base = domain, f'https://{domain}.canto.global/api/v1'
        self.app_id, self.app_secret = app_id, app_secret
        self.oauth_url = oauth_url or 'https://oauth.canto.global/oauth/api/oauth2/token'
        # Client credentials renew themselves, so prefer them over a generated token.
        if app_id and app_secret: self.token, self.expires = None, -1
        else: self.token, self.expires = api_key, 0

    def _auth(self):
        if self.token and (self.expires == 0 or time.time() < self.expires): return
        body = urlencode({'grant_type': 'client_credentials', 'app_id': self.app_id, 'app_secret': self.app_secret}).encode()
        _, raw, _ = http('POST', self.oauth_url, {'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'}, body)
        data = json.loads(raw)
        token = data.get('accessToken') or data.get('access_token')
        if not token: raise RuntimeError('Canto did not return an access token')
        self.token = token
        self.expires = time.time() + int(data.get('expiresIn') or data.get('expires_in') or 3600) - 60

    def get(self, path, **params):
        self._auth()
        _, raw, _ = http('GET', f'{self.base}{path}?{urlencode(params)}', {'Authorization': f'Bearer {self.token}', 'Accept': 'application/json'})
        return json.loads(raw or b'{}')

    def albums(self):
        found, start = [], 0
        while True:
            data = self.get('/search', scheme='album', limit=1000, start=start)
            page = data.get('results', [])
            found += page
            if not page or len(found) >= int(data.get('found') or 0): return found
            start += len(page)

    def album_assets(self, album_id, limit):
        return self.get(f'/album/{album_id}', limit=limit, start=0, sortBy='time', sortDirection='descending').get('results', [])

    def preview_bytes(self, asset, size=2000):
        """Canto's large preview (about 2050 px), else its standard 800 px one."""
        urls = asset.get('url') or {}
        tries = ([urls['preview'].rstrip('/') + f'/{size}'] if urls.get('preview') else []) + ([urls['directUrlPreview']] if urls.get('directUrlPreview') else [])
        self._auth()
        for url in tries:
            try:
                _, raw, _ = http('GET', url, {'Authorization': f'Bearer {self.token}'})
                if raw: return raw
            except (HTTPError, URLError):
                continue
        return None

    def video_bytes(self, asset):
        """The video, to take a poster frame from: the original when it's under MAX_ORIGINAL, else Canto's playback preview."""
        urls, size = asset.get('url') or {}, int(asset.get('size') or 0)
        tries = ([urls['download']] if urls.get('download') and 0 < size <= MAX_ORIGINAL else []) + [urls[k] for k in ('directUrlPreviewPlay', 'play') if urls.get(k)]
        self._auth()
        for url in tries:
            try:
                _, raw, _ = http('GET', url, {'Authorization': f'Bearer {self.token}'})
                if raw: return raw
            except (HTTPError, URLError):
                continue
        return None

    def video_source(self, asset):
        """An address ffmpeg can seek in. Canto's download link answers, given the token, with a short-lived signed
        address for the original, so a frame costs a few hundred kilobytes rather than the whole film. None if not."""
        url = (asset.get('url') or {}).get('download')
        if not url: return None
        self._auth()
        try:
            _no_redirect.open(Request(url, headers={'Authorization': f'Bearer {self.token}'}), timeout=60).close()
        except HTTPError as e:
            loc = e.headers.get('Location') if e.code in (301, 302, 303, 307, 308) else None
            return loc if loc and loc.startswith('https://') else None
        except URLError:
            return None
        return None

# ---------- Selection and manifest (pure, covered by --self-test) ----------

def norm(path): return '/'.join(p.strip().lower() for p in str(path or '').split('/') if p.strip())

def select_albums(albums, folder_path):
    """Albums at or below the folder path that contain assets."""
    prefix = norm(folder_path)
    picked = []
    for a in albums:
        path = norm(a.get('namePath') or a.get('name'))
        segments = path.split('/')
        # namePath may or may not start at the library root, so match the folder anywhere in the path.
        if any('/'.join(segments[i:i + len(prefix.split('/'))]) == prefix for i in range(len(segments))) and (a.get('size', a.get('assetCount')) is None or int(a.get('size', a.get('assetCount'))) > 0):
            picked.append(a)
    return picked

def display_path(name_path, folder_path):
    """Album path below the published folder, e.g. "Telescopes / SKA-Low"."""
    parts = [p.strip() for p in str(name_path or '').split('/') if p.strip()]
    low = [p.lower() for p in parts]
    fp = [p.strip().lower() for p in folder_path.split('/') if p.strip()]
    for i in range(len(low)):
        if low[i:i + len(fp)] == fp: parts = parts[i + len(fp):]; break
    return ' / '.join(parts)

def tidy_title(asset):
    name = asset.get('title') or asset.get('name') or ''
    name = re.sub(r'\.[A-Za-z0-9]{2,5}$', '', str(name))
    return re.sub(r'\s+', ' ', re.sub(r'[_]+', ' ', name)).strip() or 'Untitled'

def is_image(asset):
    return str(asset.get('scheme', 'image')).lower() in ('image', 'video')

def tidy_segment(seg):
    return re.sub(r'\s+-\s+Staff$', '', seg.strip(), flags=re.I)

def collections(albums, folder_path, depth=2, order=None):
    """Group albums into collections by the first `depth` path levels below the folder ("Image bank - Staff / SKA-Low"
    makes "SKA-Low"), after any wrapper level every album shares (the library had "Asset library - Staff" on top until
    December 2026). An album is never a collection of its own when it has a parent: "Featured images / Drone
    composite" groups under "Featured images"."""
    paths = [[p for p in display_path(a.get('namePath'), folder_path).split(' / ') if p] for a in albums]
    shared = 0
    while paths and all(len(p) - shared > 2 for p in paths) and len({p[shared] for p in paths}) == 1: shared += 1
    groups = {}
    for a, full in zip(albums, paths):
        parts = full[shared:]
        key = tuple(parts[:max(1, min(depth, len(parts) - 1))]) or (a.get('name') or 'Album',)
        names = [tidy_segment(p) for p in key]
        label = names[-1] if not re.fullmatch(r'\d{4}', names[-1]) or len(names) < 2 else f'{names[-2]} {names[-1]}'
        g = groups.setdefault(key, {'name': label, 'key': key, 'albums': [], 'size': 0})
        g['albums'].append(a); g['size'] += int(a.get('size') or a.get('assetCount') or 0)
    order = [o.strip().lower() for o in (order or []) if o.strip()]
    # Preferred collections first, in the given order; the rest by newest activity.
    head = sorted([g for g in groups.values() if g['name'].lower() in order], key=lambda g: order.index(g['name'].lower()))
    tail = sorted([g for g in groups.values() if g['name'].lower() not in order], key=lambda g: max(str(a.get('time') or '') for a in g['albums']), reverse=True)
    return head + tail

# ---------- Curation (pure, covered by --self-test) ----------

MIN_LONG_SIDE = 2000
# Wording that means an asset is not cleared, whatever its approval status says.
BLOCKED = re.compile(r'heritage review|cultural review|waiting on|pending|do not (use|publish|share|distribute)|not for (use|publication|external)|'
                     r'embargo|restricted|internal only|confidential|draft|test (image|file)|placeholder|delete|duplicate', re.I)
# Subjects that make a strong showcase image, and ones that rarely do.
STRONG = re.compile(r'aerial|drone|panorama|dish|antenna|station|cluster|telescope|milky way|night sky|sunset|sunrise|dusk|dawn|emu in the sky|artist impression|composite', re.I)
WEAK = re.compile(r'vehicle|ambulance|car park|office|meeting|screenshot|poster|document|logo|signage|toilet|kitchen|desk', re.I)
CAMERA_NAME = re.compile(r'^(dji|img|dsc|dscf|gopr|mvi|pxl|p\d{7}|_mg|mg|screenshot|untitled|\d)[\s_\-]*\d*', re.I)
# File-name words that say how a file was made or labelled, not what it shows. They come out of titles.
CLASSIFICATION = re.compile(r'\b(?:for\s+)?(?:project|internal)\s+use\s+only\b', re.I)
TECH_WORDS = re.compile(r'\(\d{1,2}\)|\b(?:\d{3,4}p|[2-8]k|uhd|fhd|\d{2,3}\s?fps|h\.?26[45]|prores|no[\s-]*(?:sound|audio)|\d{1,2}x\d{1,2}|v\d{1,3})\b|(?-i:\b(?:FINAL|HD)\b)', re.I)
NO_SUBS = re.compile(r'\(?\bno[\s-]*(?:subs|subtitles)\b\)?', re.I)
SUBTITLED = re.compile(r'\(?\b(?:with\s+)?(?:subs|subtitles|subtitled)\b\)?', re.I)
ACRONYMS = {w.lower(): w for w in ('SKA', 'SKAO', 'SKA-Low', 'SKA-Mid', 'MeerKAT', 'ICRI', 'CSIRO', 'SARAO', 'UK', 'VR', 'HQ', 'G20', 'BSBF')}

def terms_of(asset):
    return [str(t).strip() for t in (asset.get('tag') or []) + (asset.get('keyword') or []) if str(t).strip()]

PEOPLE_WORDS = re.compile(r'\b(team|teams|staff|crew|workers?|engineers?|students?|visit(ors?)?|delegation|minister|ambassador|ceremony|group photo|portrait|headshot|interview)\b', re.I)

def has_people(asset):
    """People keyword, or a description about people (Canto's keyword is not applied consistently)."""
    if any(t.lower() in ('people', 'person', 'portrait', 'portraits', 'staff photo') for t in terms_of(asset)): return True
    return bool(PEOPLE_WORDS.search(str(asset.get('description') or '') + ' ' + str(asset.get('name') or '')))

def is_featured(asset, feature_tag):
    return any(t.lower() == feature_tag.lower() for t in terms_of(asset))

def long_side(asset):
    try: return max(int(asset.get('width') or 0), int(asset.get('height') or 0))
    except (TypeError, ValueError): return 0

def is_landscape(asset):
    try: return int(asset.get('width') or 0) > 1.1 * int(asset.get('height') or 0)
    except (TypeError, ValueError): return False

def text_of(asset):
    return ' '.join([str(asset.get('name') or ''), str(asset.get('description') or '')] + terms_of(asset))

def is_list_description(desc):
    """A description that is only a list of tags ("SKAO Sites, Australia, Cluster, ...")."""
    return desc.count(',') >= 4 and not re.search(r'[.!?]', desc)

def eligible(asset, video_ok=False):
    """Approved, credited, big enough, cleared, and a kind the page can show."""
    kind = str(asset.get('scheme', '')).lower()
    if BLOCKED.search(text_of(asset)): return False
    if kind not in ('image', 'video') or (kind == 'video' and not video_ok): return False
    if str(asset.get('approvalStatus', 'Approved')).lower() != 'approved': return False
    if not str(asset.get('copyright') or '').strip(): return False
    # Videos must be landscape: the slideshow is 16:9, so social reels and VR films would show as slivers.
    return is_landscape(asset) if kind == 'video' else long_side(asset) >= MIN_LONG_SIDE

def score(asset, feature_tag, people_penalty=0):
    desc = str(asset.get('description') or '')
    good_desc = len(desc) >= 50 and not is_list_description(desc)
    subject = text_of(asset)
    return ((1000 if is_featured(asset, feature_tag) else 0) + (20 if good_desc else 5 if desc else 0)
            + min(len(terms_of(asset)), 10) + (8 if is_landscape(asset) else 0) + (5 if long_side(asset) >= 4000 else 0)
            + (15 if STRONG.search(subject) else 0) - (20 if WEAK.search(subject) else 0)
            + int(str(asset.get('time') or '0')[:4] or 0) / 1000 - (people_penalty if has_people(asset) else 0))

def near_key(asset, album_id):
    """Frames from one sequence (DJI_0012, DJI_0013 ...) in one album count as near-duplicates.
    Canto's time is the upload time, so it cannot separate shoots."""
    name = re.sub(r'\.[A-Za-z0-9]{2,5}$', '', str(asset.get('name') or ''))
    m = re.match(r'^(.*?)[\s_\-]*\d+\D*$', name)
    return (album_id, (m.group(1) if m and m.group(1).strip() else name).lower().strip())

# Highlights mix subjects: (name, pattern, most allowed). Crops of one composite, or many night skies, read as repeats.
SUBJECTS = [('composite', re.compile(r'composite|three sites|three continents|generated image', re.I), 1),
            ('night', re.compile(r'night|milky way|emu in the sky|starry|stars\b', re.I), 3),
            ('aerial', re.compile(r'aerial|drone', re.I), 5),
            ('impression', re.compile(r'artist impression|render', re.I), 3)]
HIGHLIGHTS = 24  # the full-width slideshow cycles through these

def subject_of(asset):
    text = text_of(asset)
    return next((name for name, rx, _ in SUBJECTS if rx.search(text)), None)

def pick(candidates, n, feature_tag, per_album=2, people_penalty=0, mix_subjects=False):
    """Best n (asset, album_id) pairs: scored, at most per_album per album, no near-duplicates or identical files.
    people_penalty lowers people-tagged assets (Canto's "People" keyword is applied broadly, so it ranks rather than excludes)."""
    chosen, per, near, seen, files, titles, subjects = [], {}, set(), set(), set(), set(), {}
    caps = {name: cap for name, _, cap in SUBJECTS}
    for asset, album_id in sorted(candidates, key=lambda c: score(c[0], feature_tag, people_penalty), reverse=True):
        md5, title = asset.get('md5'), title_for(asset).lower()
        if asset.get('id') in seen or (md5 and md5 in files) or title in titles: continue
        featured = is_featured(asset, feature_tag)
        if not featured and (per.get(album_id, 0) >= per_album or near_key(asset, album_id) in near): continue
        subject = subject_of(asset) if mix_subjects else None
        if subject and not featured and subjects.get(subject, 0) >= caps[subject]: continue
        if subject: subjects[subject] = subjects.get(subject, 0) + 1
        chosen.append((asset, album_id)); seen.add(asset.get('id')); titles.add(title)
        if md5: files.add(md5)
        per[album_id] = per.get(album_id, 0) + 1; near.add(near_key(asset, album_id))
        if len(chosen) >= n: break
    return chosen

def clean_name(asset):
    """Canto's file name as a title: without its extension, format and version words ("4K", "no sound", "(1)") or a
    classification, subtitles said the same way each time, SKA-Low and SKA-Mid as the house style writes them, and
    names in capitals in sentence case. "SKA_LOW_ANIMATION_4K_no_sound.mp4" reads "SKA-Low animation"."""
    name = CLASSIFICATION.sub(' ', tidy_title(asset))
    subs = bool(SUBTITLED.search(NO_SUBS.sub(' ', name)))
    name = TECH_WORDS.sub(' ', SUBTITLED.sub(' ', NO_SUBS.sub(' ', name)))
    name = re.sub(r'\bSKA[\s-]*(LOW|MID)\b', lambda m: 'SKA-' + m.group(1).capitalize(), name, flags=re.I)
    name = re.sub(r'\s+', ' ', re.sub(r'\(\s*\)', ' ', name)).strip(' -–,;:')
    name = calm_caps(name)
    name = re.sub(r'\beoy\b', 'end of year', name, flags=re.I)
    if name.startswith('end of year'): name = 'E' + name[1:]
    return (name + ' (with subtitles)' if subs and name else name) or 'Untitled'

def calm_caps(name):
    """A name in capitals in sentence case, keeping acronyms: "SKA-Low ANIMATION" reads "SKA-Low animation"."""
    letters = re.sub(r'[^A-Za-z]', '', re.sub(r'SKA-(Low|Mid)', '', name))
    if len(letters) <= 6 or not letters.isupper(): return name
    name = ' '.join(ACRONYMS.get(w.lower(), w.lower()) for w in name.split(' '))
    return name[:1].upper() + name[1:]

def code_like(word):
    """A word from a code rather than a language: S8, AA05, 0786 or STN (but not a year or a known acronym)."""
    if re.fullmatch(r'(19|20)\d\d', word) or word.lower() in ACRONYMS: return False
    return bool(re.search(r'\d', word) or re.fullmatch(r'[A-Z]{1,3}', word))

def headline(desc, limit=70):
    """A title from a description: its first sentence, cut at a clause or a word when long, without the full stop."""
    first = re.split(r'(?<=[.!?])\s', desc)[0].strip()
    if len(first) > limit:
        clause = re.split(r'(?<=\w)[,:;]\s|\s[-–]\s', first)[0].strip()
        first = clause if 20 <= len(clause) <= limit else first[:limit - 3].rsplit(' ', 1)[0].rstrip(',;:') + '…'
    return first[:-1] if first.endswith('.') and not re.search(r'(\.\.|\b(Dr|Mr|Mrs|Ms|Prof|St|Mt|No)\.)$', first) else first

def title_for(asset):
    """The name a file was given, unless it's a file name (DJI_0012, AA05_STN_S8, SKAO-S8-Truck-16x9); then the start
    of its description. Videos are named by Comms, so their names are tidied and kept ("SKA_LOW_ANIMATION_4K_no_sound"
    reads "SKA-Low animation"). Photo names are mostly camera or project codes and their descriptions are written as
    captions, so a photo name with a long number, capitals or underscores gives way to the description."""
    video = str(asset.get('scheme', '')).lower() == 'video'
    name = clean_name(asset) if video else tidy_title(asset)
    desc = re.sub(r'\s+', ' ', CLASSIFICATION.sub(' ', str(asset.get('description') or ''))).strip(' -–')
    words = name.split()
    filey = ((CAMERA_NAME.match(name) and not (video and re.match(r'(19|20)\d\d\b', name))) or len(name) < 4
             or len(re.sub(r'[^A-Za-z]', '', name)) < 3 or re.search(r'\d{5,}|\b[A-Z]\d{3,}\b', name)
             or (words and sum(map(code_like, words)) * 2 > len(words)))
    if not video:
        filey = filey or re.search(r'\d{4,}', name) or (name.isupper() and len(name) > 6) or '_' in str(asset.get('name') or '')
    if desc and not is_list_description(desc) and filey: return headline(desc)
    return calm_caps(name)

# One version of each video: sizes, subtitled copies and social cuts of a film share a family.
FAMILY_FILLER = {'a', 'an', 'the', 'of', 'and', 'with', 'subtitles', 'video', 'videos', 'film', 'animation', 'animations',
                 'clip', 'clips', 'social', 'reel', 'version', 'edit', 'cut', 'short', 'full'}

def family_key(asset):
    """The words of a video's tidied name, less the version words, with two-figure years written out:
    "EOY_VIDEO_25 (720p)", "EOY_VIDEO_25_SOCIAL" and "End of year video 2025 (1080p)" share one key."""
    words = re.findall(r"[a-z0-9][a-z0-9'-]*", clean_name(asset).lower())
    return ' '.join(sorted({'20' + w if re.fullmatch(r'\d\d', w) else w for w in words if w not in FAMILY_FILLER}))

def version_rank(asset, feature_tag):
    """Which version of a video to show: one tagged for the Hub, then landscape, not a social cut, subtitled,
    the sharper (up to 4K), the newer."""
    name = str(asset.get('name') or '')
    social = re.search(r'\b(social|reel)\b', name + ' ' + str(asset.get('description') or ''), re.I)
    return (is_featured(asset, feature_tag), is_landscape(asset), not social, bool(SUBTITLED.search(NO_SUBS.sub(' ', name))),
            min(long_side(asset), 3840), str(asset.get('time') or ''))

VIDEO_GALLERY = 6  # Video and animation shows a short run of the best videos

def is_animation(asset):
    return bool(re.search(r'animation', text_of(asset), re.I))

def batch_of(asset, album_id):
    """Videos put in one album on one day are usually one project's set (four animations made for one talk, three
    renders of SKA-Mid), so the gallery takes one from each."""
    return (str(album_id), str(asset.get('time') or '')[:8])

def video_gallery(cands, feature_tag, picks=()):
    """The Video and animation slideshow's order: [(asset, album_id)], longer than it shows, for spares.
    cands is the best version of each eligible video, once each. Videos named in picks (Canto file names) come
    first, in that order. Then one from each other upload batch (a tagged one, else the strongest by score), tagged
    first and then newest, films and animations in turn."""
    by_name = {}
    for a, al in cands: by_name.setdefault(str(a.get('name') or ''), (a, al))
    chosen = [by_name[n] for n in dict.fromkeys(picks) if n in by_name]
    taken = {batch_of(a, al) for a, al in chosen}
    batches = {}
    for a, al in cands:
        if batch_of(a, al) not in taken: batches.setdefault(batch_of(a, al), []).append((a, al))
    reps = [max(b, key=lambda c: (is_featured(c[0], feature_tag), score(c[0], feature_tag))) for b in batches.values()]
    rank = lambda c: (is_featured(c[0], feature_tag), str(c[0].get('time') or ''))
    films = sorted((c for c in reps if not is_animation(c[0])), key=rank, reverse=True)
    anims = sorted((c for c in reps if is_animation(c[0])), key=rank, reverse=True)
    return chosen + [c for pair in zip_longest(films, anims) for c in pair if c]

def best_versions(videos, feature_tag):
    """{family key: id of the version to show}."""
    best = {}
    for a in videos:
        k = family_key(a)
        if k not in best or version_rank(a, feature_tag) > version_rank(best[k], feature_tag): best[k] = a
    return {k: str(a.get('id')) for k, a in best.items()}

def alt_for(asset):
    desc = re.sub(r'\s+', ' ', str(asset.get('description') or '')).strip()
    if is_list_description(desc): desc = ''
    return (desc if len(desc) <= 160 else desc[:157].rsplit(' ', 1)[0] + '…') or title_for(asset)

# The asset opens over its own album, so closing it returns to that album rather than to every image in Canto.
ASSET_URL = 'https://{domain}.canto.global/album/{album}?column={kind}&id={id}'
ANY_ASSET_URL = 'https://{domain}.canto.global/smartalbum/{kind}?column={kind}&id={id}'
ALBUM_URL = 'https://{domain}.canto.global/album/{id}'
FOLDER_URL = 'https://{domain}.canto.global/folder/{id}'

def link_templates(portal=''):
    """(asset, album, folder) link templates: the Canto library, or a portal when one is named."""
    if not portal: return ASSET_URL, ALBUM_URL, FOLDER_URL
    base = 'https://{domain}.canto.global/v/' + re.sub(r'[^A-Za-z0-9_-]', '', portal)
    return base + '/album/{album}?column={kind}&id={id}', base + '/album/{id}', base + '/folder/{id}'

def asset_link(domain, asset, album_id='', template=None):
    scheme = str(asset.get('scheme', '')).lower()
    kind = scheme if scheme in ('video', 'document', 'audio') else 'image'
    template = template or (ASSET_URL if album_id else ANY_ASSET_URL)
    return template.format(domain=domain, kind=kind, id=asset['id'], album=album_id)

# ---------- Just added (pure, covered by --self-test) ----------

JUST_ADDED = 12  # Canto files the homepage's Just added strip can choose from

def canto_when(value):
    """Canto's time (20261203124500000, the upload time) as an ISO date in UTC, or ''."""
    m = re.match(r'(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?', str(value or ''))
    if not m: return ''
    try: return datetime(*(int(x or 0) for x in m.groups()), tzinfo=timezone.utc).isoformat().replace('+00:00', 'Z')
    except ValueError: return ''

def ext_of(asset):
    m = re.search(r'\.([A-Za-z0-9]{2,5})$', str(asset.get('name') or ''))
    return m.group(1).lower() if m else ''

def just_added(pools, albums, feature_tag, now, days, limit=JUST_ADDED):
    """Files in the staff folder tagged feature_tag, of any kind, approved, not marked as uncleared and uploaded in the
    last `days` days, newest first: [(asset, album)], each file once (in the first album it's found in)."""
    found, cutoff = {}, now.timestamp() - days * 86400
    for al in albums:
        for a in pools.get(al['id'], []):
            if not a.get('id') or str(a['id']) in found or not is_featured(a, feature_tag): continue
            if str(a.get('approvalStatus', 'Approved')).lower() != 'approved' or BLOCKED.search(text_of(a)): continue
            when = canto_when(a.get('time'))
            if not when or datetime.fromisoformat(when.replace('Z', '+00:00')).timestamp() < cutoff: continue
            found[str(a['id'])] = (a, al)
    return sorted(found.values(), key=lambda t: str(t[0].get('time') or ''), reverse=True)[:limit]

def build_manifest(albums, domain, page_id, folder_path, asset_url=None, album_url=None, generated=None):
    """albums: [(album, [assets])]. Returns the manifest the theme reads."""
    album_url = album_url or ALBUM_URL
    out = {'version': 1, 'generated': generated or datetime.now(timezone.utc).isoformat(timespec='seconds'),
           'source': f'Canto: {folder_path}', 'albums': []}
    for album, assets in albums:
        items = []
        for a in assets:
            if not is_image(a) or not a.get('id'): continue
            thumb = f'{THUMB_PREFIX}{re.sub(r"[^A-Za-z0-9_-]", "", str(a["id"]))}.jpg'
            items.append({'id': str(a['id']), 'title': tidy_title(a), 'credit': str(a.get('copyright') or '').strip(),
                          'kind': 'video' if str(a.get('scheme', '')).lower() == 'video' else 'image',
                          'width': a.get('width'), 'height': a.get('height'), 'thumb': thumb,
                          'src': f'/download/attachments/{page_id}/{quote(thumb)}',
                          'href': asset_link(domain, a, album.get('id'), asset_url)})
        if items:
            out['albums'].append({'id': str(album.get('id')), 'name': album.get('name') or 'Album',
                                  'path': display_path(album.get('namePath'), folder_path) or album.get('name') or 'Album',
                                  'count': int(album.get('size') or album.get('assetCount') or len(items)),
                                  'href': album_url.format(domain=domain, id=album.get('id')), 'assets': items})
    return out

def fingerprint(jpeg):
    """64-bit difference hash of an image, for spotting visual duplicates across files and albums."""
    try:
        from PIL import Image
    except ImportError:
        return None
    def dhash(im):
        px = list(im.convert('L').resize((9, 8)).getdata())
        return sum(1 << i for i in range(64) if px[(i // 8) * 9 + i % 8] > px[(i // 8) * 9 + i % 8 + 1])
    im = Image.open(io.BytesIO(jpeg))
    side = min(im.size)
    centre = im.crop(((im.width - side) // 2, (im.height - side) // 2, (im.width + side) // 2, (im.height + side) // 2))
    # Whole image and centre square: crops and re-exports of one picture share the centre.
    return (dhash(im), dhash(centre))

def distinct(items, prints, limit, threshold=10):
    """Keep items in order, dropping any that look like one already kept."""
    kept, seen = [], []
    for it in items:
        fp = prints.get(it['thumb'])
        if fp is not None and any(bin(a ^ b).count('1') <= threshold for s in seen for a, b in zip(fp, s)): continue
        kept.append(it)
        if fp is not None: seen.append(fp)
        if len(kept) >= limit: break
    return kept

def make_thumb(raw, width):
    """Resize to web width and drop embedded metadata (including any location data)."""
    try:
        from PIL import Image
    except ImportError:
        return raw
    im = Image.open(io.BytesIO(raw))
    im = im.convert('RGB')
    if im.width > width: im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO(); im.save(buf, 'JPEG', quality=82, optimize=True, progressive=True)
    return buf.getvalue()

BLANK_POSTER = 10  # brightness spread below which Canto's poster is a black, faded or flat opening frame
POSTER_SPOTS = (0.3, 0.4, 0.5, 0.6, 0.7)  # where in a video to look for a better one
MAX_ORIGINAL = 300 * 1024 * 1024  # bigger originals: frames come from Canto's playback preview (960 px) instead

def spread(jpeg):
    """How much brightness varies across a picture (its standard deviation, 0 to about 128)."""
    try:
        from PIL import Image, ImageStat
    except ImportError:
        return 128.0
    return ImageStat.Stat(Image.open(io.BytesIO(jpeg)).convert('L').resize((160, 90))).stddev[0]

def liveliness(jpeg):
    """Colour, contrast and how much of the frame has something in it: higher for a frame that makes a good poster."""
    from PIL import Image, ImageStat
    im = Image.open(io.BytesIO(jpeg)).convert('RGB').resize((160, 90)); grey = im.convert('L')
    px = list(im.getdata()); rg = [r - g for r, g, b in px]; yb = [(r + g) / 2 - b for r, g, b in px]
    colour = (pstdev(rg) ** 2 + pstdev(yb) ** 2) ** .5 + .3 * (fmean(rg) ** 2 + fmean(yb) ** 2) ** .5
    stats = [ImageStat.Stat(grey.crop((x, y, x + 10, y + 10))) for y in range(0, 90, 10) for x in range(0, 160, 10)]
    filled = sum(1 for st in stats if st.stddev[0] > 8 or st.mean[0] > 60) / len(stats)
    return colour + ImageStat.Stat(grey).stddev[0] / 2 + 40 * filled

def frames_at(src, spots=POSTER_SPOTS):
    """JPEG frames at the given shares of a video's length. src is a file path or an address ffmpeg can seek in.
    [] without ffmpeg and ffprobe, or if the video can't be read."""
    ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    if not (src and ffmpeg and ffprobe): return []
    try:
        probe = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', str(src)],
                               capture_output=True, text=True, timeout=120)
        length = float(probe.stdout.strip())
    except (ValueError, OSError, subprocess.SubprocessError):
        return []
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, at in enumerate(spots):
            jpg = Path(tmp) / f'{i}.jpg'
            try:
                subprocess.run([ffmpeg, '-v', 'error', '-y', '-ss', f'{length * at:.2f}', '-i', str(src), '-frames:v', '1', '-q:v', '2', str(jpg)],
                               capture_output=True, timeout=180)
            except (OSError, subprocess.SubprocessError):
                continue
            if jpg.exists() and jpg.stat().st_size: out.append(jpg.read_bytes())
    return out

def frames_from(video, spots=POSTER_SPOTS):
    """frames_at for a video held in memory (a download, when Canto gives no address to seek in)."""
    if not video: return []
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / 'video'; src.write_bytes(video)
        return frames_at(src, spots)

# ---------- Confluence ----------

class Confluence:
    def __init__(self, base, token, page_id):
        self.base, self.page = base.rstrip('/'), str(page_id)
        self.headers = {'Authorization': f'Bearer {token}', 'X-Atlassian-Token': 'nocheck', 'Accept': 'application/json'}

    def attachments(self):
        found, start = {}, 0
        while True:
            _, raw, _ = http('GET', f'{self.base}/rest/api/content/{self.page}/child/attachment?limit=200&start={start}', self.headers)
            data = json.loads(raw)
            for r in data.get('results', []): found[r['title']] = r['id']
            if data.get('size', 0) < 200: return found
            start += 200

    def upload(self, name, body, content_type, existing):
        boundary = uuid.uuid4().hex
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="minorEdit"\r\n\r\ntrue\r\n'.encode(),
                 f'--{boundary}\r\nContent-Disposition: form-data; name="comment"\r\n\r\nPublished from Canto by the Creative Hub sync\r\n'.encode(),
                 f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: {content_type}\r\n\r\n'.encode(), body, f'\r\n--{boundary}--\r\n'.encode()]
        url = f'{self.base}/rest/api/content/{self.page}/child/attachment' + (f'/{existing[name]}/data' if name in existing else '')
        http('POST', url, {**self.headers, 'Content-Type': f'multipart/form-data; boundary={boundary}'}, b''.join(parts))

    def delete(self, attachment_id):
        http('DELETE', f'{self.base}/rest/api/content/{attachment_id}', self.headers)

# ---------- Run ----------

def load_env(path):
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line: continue
        key, value = line.split('=', 1)
        value = value.strip().strip('"').strip("'")
        if value and key.strip() not in os.environ: os.environ[key.strip()] = value

def run(args):
    if args.get('--env'): load_env(args['--env'])
    env = os.environ.get
    domain, folder = env('CANTO_DOMAIN'), env('CANTO_FOLDER_PATH', 'Staff media library')
    if not domain: sys.exit('Set CANTO_DOMAIN and CANTO_API_KEY (or CANTO_APP_ID and CANTO_APP_SECRET).')
    per_album = int(args.get('--per-album', 16)); width = int(args.get('--width', 2000))
    page_id = env('CONFLUENCE_PAGE_ID', 'PAGE_ID')
    if not env('CANTO_API_KEY') and not (env('CANTO_APP_ID') and env('CANTO_APP_SECRET')):
        sys.exit('Canto credentials missing: set CANTO_API_KEY (generated access token), or both CANTO_APP_ID and CANTO_APP_SECRET.')
    log('Canto auth: ' + ('client credentials (App ID and App Secret)' if env('CANTO_APP_ID') and env('CANTO_APP_SECRET') else 'generated access token'))
    canto = Canto(domain, env('CANTO_API_KEY'), env('CANTO_APP_ID'), env('CANTO_APP_SECRET'), env('CANTO_OAUTH_URL'))
    feature = env('CANTO_FEATURE_TAG', 'Hub feature')
    portal = env('CANTO_PORTAL', 'SKAOStaff')
    if portal.lower() == 'library': portal = ''
    asset_url, album_url, folder_url = link_templates(portal)
    asset_url, album_url, folder_url = env('CANTO_ASSET_URL') or asset_url, env('CANTO_ALBUM_URL') or album_url, env('CANTO_FOLDER_URL') or folder_url
    log('Links open ' + (f'the "{portal}" portal' if portal else 'the Canto library (staff need a Canto login)'))
    pool_size, min_assets = int(env('CANTO_POOL', 100)), int(env('CANTO_MIN_ASSETS', 3))
    preferred = [o.strip() for o in (env('CANTO_ORDER') or 'SKA-Low,SKA-Mid,Featured images,Hero shots,Promo videos').split(',')]
    albums = select_albums(canto.albums(), folder)
    groups = collections(albums, folder, int(env('CANTO_GROUP_DEPTH', 2)), preferred)
    log(f'{len(albums)} albums under "{folder}", in {len(groups)} collections')
    pools = {al['id']: canto.album_assets(al['id'], pool_size) for g in groups for al in g['albums']}
    link = lambda album_id, asset: asset_link(domain, asset, album_id, asset_url)
    def item(asset, album_id):
        thumb = f'{THUMB_PREFIX}{re.sub(r"[^A-Za-z0-9_-]", "", str(asset["id"]))}.jpg'
        return {'id': str(asset['id']), 'title': title_for(asset), 'alt': alt_for(asset), 'credit': str(asset.get('copyright') or '').strip(),
                'kind': 'video' if str(asset.get('scheme', '')).lower() == 'video' else 'image', 'people': has_people(asset),
                'width': asset.get('width'), 'height': asset.get('height'), 'thumb': thumb,
                'src': f'/download/attachments/{page_id}/{quote(thumb)}', 'href': link(album_id, asset),
                **({'note': 'For project use only'} if restricted(asset) else {})}
    manifest = {'version': 2, 'generated': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'source': f'Canto: {folder}', 'highlights': [], 'albums': []}
    root = next((a for a in albums if a.get('idPath')), None)
    if root:
        parts, ids = str(root.get('namePath')).split('/'), str(root.get('idPath')).split('/')
        top = next((i for i, p in enumerate(parts) if p.strip().lower() == folder.split('/')[-1].strip().lower()), None)
        if top is not None and len(ids) == len(parts): manifest['href'] = folder_url.format(domain=domain, id=ids[top])
    if portal and not env('CANTO_FOLDER_URL'): manifest['href'] = link_templates(portal)[1].split('/album/')[0].format(domain=domain)
    # One version of each video (the best of its sizes, subtitled copies and social cuts), shown in one collection only.
    # A label such as "For project use only" on any version is carried to the one shown.
    is_video = lambda a: str(a.get('scheme', '')).lower() == 'video'
    videos = [a for g in groups for al in g['albums'] for a in pools[al['id']] if is_video(a) and eligible(a, True)]
    best = best_versions(videos, feature)
    labelled = {family_key(a) for g in groups for al in g['albums'] for a in pools[al['id']] if is_video(a) and CLASSIFICATION.search(text_of(a))}
    restricted = lambda a: bool(CLASSIFICATION.search(text_of(a))) or (is_video(a) and family_key(a) in labelled)
    shown_videos = set()
    sources, showcase = {}, []
    for g in groups:
        video_ok = bool(re.search(r'video|animation', g['name'], re.I))
        people_ok = bool(re.search(r'event', g['name'], re.I))
        cands = [(a, al['id']) for al in g['albums'] for a in pools[al['id']] if eligible(a, video_ok)
                 and (not is_video(a) or (best.get(family_key(a)) == str(a['id']) and str(a['id']) not in shown_videos))]
        cap = max(2, -(-per_album // max(1, len(g['albums']))))
        chosen = pick(cands, per_album + 4, feature, per_album=cap + 1, people_penalty=0 if people_ok else 10)  # spares for visual de-duplication
        # Video collections are shown together on Video and animation, so a short one still counts.
        need = 1 if video_ok and any(is_video(a) for a, _ in chosen) else 2 if g['name'].lower() in (x.lower() for x in preferred) else min_assets
        if len(chosen) < need:
            log(f'  {g["name"]}: skipped ({len(chosen)} suitable of {g["size"]})'); continue
        if not people_ok: showcase += [(a, al, g['name']) for a, al in cands]
        biggest = max(g['albums'], key=lambda al: int(al.get('size') or 0))
        href = album_url.format(domain=domain, id=biggest['id'])
        if len(g['albums']) > 1:
            parts, ids = str(biggest.get('namePath') or '').split('/'), str(biggest.get('idPath') or '').split('/')
            idx = next((i for i, p in enumerate(parts) if p.strip() == g['key'][-1]), None)
            if idx is not None and len(ids) == len(parts): href = folder_url.format(domain=domain, id=ids[idx])
        for asset, album_id in chosen:
            sources[str(asset['id'])] = asset
            if is_video(asset): shown_videos.add(str(asset['id']))
        manifest['albums'].append({'id': str(biggest.get('id')), 'name': g['name'], 'path': g['name'], 'count': g['size'], 'href': href,
                                   'assets': [item(a, al) for a, al in chosen], '_newest': max(str(a.get('time') or '') for a, _ in chosen)})
        log(f'  {g["name"]}: {len(chosen)} chosen of {len(cands)} suitable ({g["size"]} in {len(g["albums"])} albums)')
    # Preferred collections first, in order; the rest by their newest chosen asset.
    rank = {n.lower(): i for i, n in enumerate(preferred)}
    head = sorted((al for al in manifest['albums'] if al['name'].lower() in rank), key=lambda al: rank[al['name'].lower()])
    tail = sorted((al for al in manifest['albums'] if al['name'].lower() not in rank), key=lambda al: al['_newest'], reverse=True)
    manifest['albums'] = head + tail
    for al in manifest['albums']: al.pop('_newest', None)
    album_of = {str(a['id']): al for a, al, _ in showcase}
    images = [(a, grp) for a, al, grp in showcase if str(a.get('scheme')).lower() == 'image']
    want = HIGHLIGHTS + 8  # spares for visual de-duplication
    by_collection = pick([c for c in images if not has_people(c[0]) or is_featured(c[0], feature)], want, feature, per_album=8, mix_subjects=True)
    if len(by_collection) < HIGHLIGHTS * 2 // 3:  # top up only when the mix is thin: first without it, then people-tagged, ranked below
        by_collection += [c for c in pick([c for c in images if not has_people(c[0])], want, feature, per_album=8) if c not in by_collection][:want - len(by_collection)]
    if len(by_collection) < HIGHLIGHTS * 5 // 6:
        by_collection += [c for c in pick(images, want, feature, per_album=8, people_penalty=40) if c not in by_collection][:want - len(by_collection)]
    highlights = [(a, album_of[str(a['id'])]) for a, _ in by_collection]
    for asset, album_id in highlights: sources[str(asset['id'])] = asset
    manifest['highlights'] = [item(a, al) for a, al in highlights]
    log(f'  Highlights: {len(highlights)} ({sum(1 for a, _ in highlights if is_featured(a, feature))} tagged "{feature}")')
    # Just added: recent files tagged "Hub feature", by the name Comms gave them, with their album and portal links.
    days = int(env('CANTO_NEW_DAYS', 90))
    fresh = just_added(pools, albums, feature, datetime.now(timezone.utc), days)
    manifest['new'] = [{'id': str(a['id']), 'title': tidy_title(a), 'ext': ext_of(a), 'kind': str(a.get('scheme') or '').lower(),
                        'when': canto_when(a.get('time')), 'href': link(al['id'], a), 'album': tidy_segment(str(al.get('name') or '')),
                        'albumHref': album_url.format(domain=domain, id=al['id'])} for a, al in fresh]
    log(f'  Just added: {len(fresh)} tagged "{feature}" in the last {days} days' + (': ' + ', '.join(i['title'] for i in manifest['new']) if fresh else ''))
    def poster(asset, at=None):
        """A video's picture: the frame at `at` (a share of its length) when one is set, else Canto's poster, or the
        liveliest of a few frames when Canto's is a blank opening frame."""
        raw = canto.preview_bytes(asset)
        if at is None and not (raw and spread(raw) < BLANK_POSTER): return raw
        spots = (float(at),) if at is not None else POSTER_SPOTS
        frames = frames_at(canto.video_source(asset), spots) or frames_from(canto.video_bytes(asset), spots)
        if not frames:
            log(f'  Poster for "{title_for(asset)}": Canto\'s, as no frame could be read (is ffmpeg installed?)'); return raw
        log(f'  Poster for "{title_for(asset)}": ' + (f'the frame at {float(at):.0%}' if at is not None else 'a frame from the video, as its Canto poster is blank'))
        return frames[0] if at is not None else max(frames, key=liveliness)
    thumb_of = lambda aid: f'{THUMB_PREFIX}{re.sub(r"[^A-Za-z0-9_-]", "", str(aid))}.jpg'
    files = {}
    # Video and animation: a short run of the best videos, Comms' picks first (dev/canto-videos.json), each with a
    # poster that suits the slideshow, and no two that look alike.
    picks_file = Path(env('CANTO_VIDEOS') or Path(__file__).resolve().parents[1] / 'dev' / 'canto-videos.json')
    picks = json.loads(picks_file.read_text()).get('videos', {}) if picks_file.is_file() else {}
    vcands, ids = [], set()
    for g in groups:
        if not re.search(r'video|animation', g['name'], re.I): continue
        for al in g['albums']:
            for a in pools[al['id']]:
                if is_video(a) and eligible(a, True) and best.get(family_key(a)) == str(a['id']) and str(a['id']) not in ids:
                    ids.add(str(a['id'])); vcands.append((a, al['id']))
    gallery, looks = [], []
    for a, al in video_gallery(vcands, feature, list(picks)):
        picked = str(a.get('name') or '') in picks
        raw = poster(a, picks.get(str(a.get('name') or '')))
        if not raw: continue
        data = make_thumb(raw, width); fp = fingerprint(data)
        if not picked and fp is not None and any(bin(x ^ y).count('1') <= 10 for seen in looks for x, y in zip(fp, seen)): continue
        files[thumb_of(a['id'])] = data; gallery.append(item(a, al)); sources.pop(str(a['id']), None)
        if fp is not None: looks.append(fp)
        if len(gallery) >= VIDEO_GALLERY: break
    manifest['videos'] = gallery
    missing = [n for n in picks if n not in {str(a.get('name') or '') for a, _ in vcands}]
    log(f'  Video gallery: {len(gallery)}: ' + ', '.join(i['title'] for i in gallery) + (f' ({len(missing)} picks not found: {", ".join(missing)})' if missing else ''))
    for aid, asset in sources.items():
        thumb = thumb_of(aid)
        if thumb in files: continue
        raw = poster(asset) if is_video(asset) else canto.preview_bytes(asset)
        if raw: files[thumb] = make_thumb(raw, width)
    # Drop entries whose image could not be fetched, then near-identical images (crops, re-exports, copies in other albums).
    prints = {name: fingerprint(data) for name, data in files.items()}
    for al in manifest['albums']: al['assets'] = distinct([i for i in al['assets'] if i['thumb'] in files], prints, per_album)
    manifest['albums'] = [al for al in manifest['albums'] if al['assets']]
    manifest['highlights'] = distinct([i for i in manifest['highlights'] if i['thumb'] in files], prints, HIGHLIGHTS)
    used = {i['thumb'] for al in manifest['albums'] for i in al['assets']} | {i['thumb'] for i in manifest['highlights']} | {i['thumb'] for i in manifest['videos']}
    files = {k: v for k, v in files.items() if k in used}
    body = json.dumps(manifest, indent=1).encode()
    if '--dry-run' in args:
        out = Path(args.get('--out', 'build/canto')); out.mkdir(parents=True, exist_ok=True)
        for name, data in files.items(): (out / name).write_bytes(data)
        (out / MANIFEST).write_bytes(body)
        log(f'Wrote {len(files)} thumbnails and {MANIFEST} to {out}'); return
    conf = Confluence(env('CONFLUENCE_BASE') or sys.exit('Set CONFLUENCE_BASE'), env('CONFLUENCE_TOKEN') or sys.exit('Set CONFLUENCE_TOKEN'), page_id)
    existing = conf.attachments()
    for name, data in files.items(): conf.upload(name, data, 'image/jpeg', existing)
    conf.upload(MANIFEST, body, 'application/json', existing)  # last, so it never points at missing images
    if '--prune' in args:
        for name, att in existing.items():
            if name.startswith(THUMB_PREFIX) and name.endswith('.jpg') and name not in files: conf.delete(att)
    log(f'Published {len(files)} thumbnails and {MANIFEST} to page {page_id}')

def publish(args):
    """Publish a dry run's output (its images, then the manifest last) to the Hub page it was made for, without
    asking Canto again. For the first publish, or when the Canto credentials aren't to hand; the next full sync
    replaces it. The Confluence token is asked for here, so it never sits in the shell history."""
    if args.get('--env'): load_env(args['--env'])
    folder = Path(args['--publish'] if isinstance(args['--publish'], str) else 'build/canto')
    body = (folder / MANIFEST).read_bytes(); manifest = json.loads(body)
    items = [a for al in manifest.get('albums', []) for a in al['assets']] + manifest.get('highlights', []) + manifest.get('videos', [])
    pages = {a['src'].split('/')[3] for a in items}  # /download/attachments/<page>/<name>
    if len(pages) != 1: sys.exit(f'The manifest points at {len(pages)} pages, not one.')
    page_id, names = pages.pop(), sorted({a['thumb'] for a in items})
    missing = [n for n in names if not (folder / n).exists()]
    if missing: sys.exit(f'{len(missing)} images are missing from {folder}, for example {missing[0]}.')
    base = os.environ.get('CONFLUENCE_BASE') or 'https://confluence.skatelescope.org'
    # The same token routine as the other Confluence tools: cleaned of what pasting adds, and checked before anything else.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from upload_kit import confluence_token, signed_in
    token = confluence_token()
    signed_in(lambda path: json.loads(http('GET', base.rstrip('/') + path, {'Authorization': f'Bearer {token}', 'Accept': 'application/json'})[1]))
    conf = Confluence(base, token, page_id)
    existing = conf.attachments()
    for i, name in enumerate(names, 1):
        conf.upload(name, (folder / name).read_bytes(), 'image/jpeg', existing)
        if i % 15 == 0: log(f'  {i} of {len(names)} images')
    conf.upload(MANIFEST, body, 'application/json', existing)  # last, so it never points at missing images
    log(f'Published {len(names)} images and {MANIFEST} (made {str(manifest.get("generated", ""))[:10]}) to page {page_id}')

def self_test():
    albums = [{'id': 'a1', 'name': 'Telescopes', 'namePath': 'Library/Staff media library/Asset library - Staff/Telescopes', 'assetCount': 3},
              {'id': 'a2', 'name': 'Press', 'namePath': 'Library/Media Kits/Press', 'assetCount': 9},
              {'id': 'a3', 'name': 'Empty', 'namePath': 'Staff media library/Empty', 'assetCount': 0}]
    picked = select_albums(albums, 'Staff media library')
    assert [a['id'] for a in picked] == ['a1'], picked
    assert display_path(albums[0]['namePath'], 'Staff media library') == 'Asset library - Staff / Telescopes'
    assets = [{'id': 'x1', 'name': 'SKA_Low_station.jpg', 'copyright': 'SKAO', 'scheme': 'image', 'width': 4000, 'height': 3000},
              {'id': 'v1', 'name': 'clip.mp4', 'scheme': 'video'}]
    m = build_manifest([(albums[0], assets)], 'skao', '123', 'Staff media library', generated='t')
    item = m['albums'][0]['assets'][0]
    assert [i['kind'] for i in m['albums'][0]['assets']] == ['image', 'video'] and item['title'] == 'SKA Low station' and item['credit'] == 'SKAO'
    assert item['src'] == '/download/attachments/123/canto-x1.jpg' and item['href'] == 'https://skao.canto.global/album/a1?column=image&id=x1'
    assert m['albums'][0]['path'] == 'Asset library - Staff / Telescopes'
    assert build_manifest([(albums[0], [])], 'skao', '1', 'x')['albums'] == []
    staff = [{'id': 'l1', 'name': 'Stations', 'namePath': 'Staff media library/Asset library - Staff/Image bank - Staff/SKA-Low/Stations', 'size': 30, 'time': '2026'},
             {'id': 'l2', 'name': 'Aerials', 'namePath': 'Staff media library/Asset library - Staff/Image bank - Staff/SKA-Low/Aerials', 'size': 5, 'time': '2025'},
             {'id': 'e1', 'name': 'Vienna', 'namePath': 'Staff media library/Asset library - Staff/Events - Staff/2025/Vienna', 'size': 70, 'time': '2025'},
             {'id': 'e2', 'name': 'Launch', 'namePath': 'Staff media library/Asset library - Staff/Events - Staff/2026/Launch', 'size': 9, 'time': '2026'},
             {'id': 'h1', 'name': 'Dusk', 'namePath': 'Staff media library/Asset library - Staff/Image bank - Staff/Hero shots/Dusk', 'size': 5, 'time': '2024'}]
    groups = collections(staff, 'Staff media library', 2, ['SKA-Low', 'Hero shots'])
    assert [g['name'] for g in groups] == ['SKA-Low', 'Hero shots', 'Events 2026', 'Events 2025'], [g['name'] for g in groups]
    assert groups[0]['size'] == 35 and len(groups[0]['albums']) == 2
    flat = [{**a, 'namePath': a['namePath'].replace('Asset library - Staff/', '').replace('Image bank - Staff/Hero shots', 'Featured images')} for a in staff]
    flat.append({'id': 'g1', 'name': 'G20 - Media visit', 'namePath': 'Staff media library/Events - Staff/2025/09.2025 G20 site visit/G20 - Media visit', 'size': 36, 'time': '2025'})
    regrouped = collections(flat, 'Staff media library', 2, ['SKA-Low', 'Featured images'])
    assert [g['name'] for g in regrouped] == ['SKA-Low', 'Featured images', 'Events 2026', 'Events 2025'], ('the same collections without the wrapper, and an album under its parent', [g['name'] for g in regrouped])
    assert sum(len(g['albums']) for g in regrouped if g['name'] == 'Events 2025') == 2, 'a nested event album stays with its year'
    vid = build_manifest([(albums[0], [{'id': 'v2', 'name': 'Zoom.mp4', 'scheme': 'video'}])], 'skao', '1', 'x')
    assert vid['albums'][0]['assets'][0]['kind'] == 'video'
    # Curation
    base = {'scheme': 'image', 'approvalStatus': 'Approved', 'copyright': 'SKAO', 'width': 6000, 'height': 4000, 'description': 'A long and useful description of the SKA-Low site at dawn.', 'tag': ['SKA-Low', 'Australia']}
    assert eligible(base) and not eligible({**base, 'copyright': ''}) and not eligible({**base, 'width': 1200, 'height': 800})
    assert not eligible({**base, 'approvalStatus': 'Restricted'}) and not eligible({**base, 'scheme': 'video'}) and eligible({**base, 'scheme': 'video'}, video_ok=True)
    burst = [({**base, 'id': f'b{i}', 'name': f'DJI_00{12 + i}.JPG', 'time': '2025062604'}, 'A') for i in range(4)]
    other = [({**base, 'id': f'o{i}', 'name': f'Dish {chr(65 + i)}.jpg', 'time': '2025011000', 'md5': f'm{i}'}, 'B') for i in range(3)]
    got = pick(burst + other, 5, 'Hub feature', per_album=2)
    assert sum(1 for a, al in got if al == 'A') == 1, 'one per frame sequence'
    assert sum(1 for a, al in got if al == 'B') == 2, 'at most two per album'
    people = ({**base, 'id': 'p1', 'name': 'Crew', 'keyword': ['People'], 'time': '2026'}, 'C')
    ranked = pick([people] + other, 5, 'Hub feature', people_penalty=40)
    assert ranked[-1] == people and len(ranked) == 3, 'people-tagged assets rank last rather than vanish'
    dupe = ({**base, 'id': 'd1', 'name': 'Copy', 'md5': 'm0'}, 'D')
    assert dupe not in pick(other + [dupe], 5, 'Hub feature'), 'identical files appear once'
    star = ({**base, 'id': 's1', 'tag': ['hub feature'], 'description': '', 'width': 2400, 'height': 3000}, 'A')
    assert pick(burst + other + [star], 3, 'Hub feature')[0][0]['id'] == 's1', 'tagged assets come first'
    assert title_for({'name': 'DJI_0012.JPG', 'description': 'Aerial view of SKA-Mid dishes. More text.'}) == 'Aerial view of SKA-Mid dishes'
    assert title_for({'name': 'SKA-Low station at dusk.jpg'}) == 'SKA-Low station at dusk'
    assert not eligible({**base, 'description': 'WAITING ON HERITAGE REVIEW. Aerial view of the site.'}), 'uncleared wording blocks an asset'
    assert title_for({'name': 'DFM D850 45MP June 2025 00793.jpg', 'description': 'Field Node Distribution Hub for station S10-3. Taken June 2025.'}) == 'Field Node Distribution Hub for station S10-3'
    assert title_for({'name': 'MID LOW DRONE COMPOSITE 2.jpg', 'description': 'SKAO Sites, Australia, Cluster, SKA-low, Station'}) == 'Mid low drone composite 2', 'names in capitals read in sentence case'
    assert alt_for({'name': 'x', 'description': 'SKAO Sites, Australia, Cluster, SKA-low, Station'}) == 'x'
    lifts = [({**base, 'id': f'l{i}', 'name': f'Big Lift {n}.jpg', 'md5': f'lift{i}'}, 'E') for i, n in enumerate([6, 45])]
    assert len(pick(lifts, 5, 'Hub feature', per_album=5)) == 1, 'numbered frames of one sequence appear once'
    same = [({**base, 'id': f't{i}', 'name': 'Aerial view of the CPF.jpg', 'md5': f't{i}'}, f'F{i}') for i in range(2)]
    assert len(pick(same, 5, 'Hub feature')) == 1, 'identical titles appear once'
    weak = ({**base, 'id': 'w1', 'name': 'Ambulance next to vehicle', 'md5': 'w'}, 'G'); strong = ({**base, 'id': 'g1', 'name': 'Aerial panorama of dishes', 'md5': 'g'}, 'G')
    assert pick([weak, strong], 2, 'Hub feature', per_album=2)[0] == strong
    try:
        from PIL import Image, ImageDraw
        def img(shift):
            im = Image.new('RGB', (300, 200), 'navy'); d = ImageDraw.Draw(im); d.ellipse((60 + shift, 40, 200 + shift, 180), fill='white')
            b = io.BytesIO(); im.save(b, 'JPEG'); return b.getvalue()
        def crop(raw):
            im = Image.open(io.BytesIO(raw)); b = io.BytesIO(); im.crop((50, 0, 250, 200)).save(b, 'JPEG'); return b.getvalue()
        near = {'a': fingerprint(img(0)), 'b': fingerprint(make_thumb(img(0), 150)), 'c': fingerprint(img(90)), 'd': fingerprint(crop(img(0)))}
        kept = distinct([{'thumb': 'a'}, {'thumb': 'b'}, {'thumb': 'c'}, {'thumb': 'd'}], near, 5)
        assert [k['thumb'] for k in kept] == ['a', 'c'], ('resized copies and crops count as the same image', [k['thumb'] for k in kept])
    except ImportError:
        pass
    assert asset_link('skao', {'id': 'x1', 'scheme': 'video'}, 'S980K') == 'https://skao.canto.global/album/S980K?column=video&id=x1'
    assert asset_link('skao', {'id': 'x2'}) == 'https://skao.canto.global/smartalbum/image?column=image&id=x2'
    pa, pal, pf = link_templates('SKAOStaff')
    assert asset_link('skao', {'id': 'x1', 'scheme': 'video'}, 'S980K', pa) == 'https://skao.canto.global/v/SKAOStaff/album/S980K?column=video&id=x1'
    assert pal.format(domain='skao', id='A1') == 'https://skao.canto.global/v/SKAOStaff/album/A1' and link_templates('') == (ASSET_URL, ALBUM_URL, FOLDER_URL)
    skies = [({**base, 'id': f'n{i}', 'name': f'Night sky {chr(65 + i)}', 'description': 'The Milky Way over the stations at night, a long description.', 'md5': f'n{i}'}, f'N{i}') for i in range(5)]
    mixed = pick(skies + other, 5, 'Hub feature', mix_subjects=True)
    night_cap = next(cap for name, _, cap in SUBJECTS if name == 'night')
    assert sum(1 for a, _ in mixed if subject_of(a) == 'night') == night_cap, f'at most {night_cap} night skies in a mixed pick'
    assert has_people({'description': 'Team installs the third hydrogen maser in South Africa.'}) and not has_people({'description': 'Aerial view of the S8 cluster.'})
    # Just added: tagged files of any kind from the last 90 days, newest first, once each, uncleared ones left out.
    assert canto_when('20261203124500000') == '2026-12-03T12:45:00Z' and canto_when('2026') == '' and canto_when(None) == ''
    assert asset_link('skao', {'id': 'd1', 'scheme': 'document'}, 'A1', pa) == 'https://skao.canto.global/v/SKAOStaff/album/A1?column=document&id=d1'
    tag = {'tag': ['Hub feature'], 'approvalStatus': 'Approved'}
    trailer = {**tag, 'id': 'tr', 'name': 'SKAO event trailer 2026.mp4', 'scheme': 'video', 'time': '20261203124500000'}
    deck = {**tag, 'id': 'dk', 'name': 'Talk.pptx', 'scheme': 'document', 'time': '20261203110000000'}
    old = {**tag, 'id': 'ol', 'name': 'Old.jpg', 'scheme': 'image', 'time': '20260101000000000'}
    plain = {'id': 'pl', 'name': 'Untagged.mp4', 'scheme': 'video', 'time': '20261203130000000', 'approvalStatus': 'Approved'}
    held = {**tag, 'id': 'hd', 'name': 'Held.mp4', 'scheme': 'video', 'time': '20261203130000000', 'approvalStatus': 'Pending'}
    draft = {**tag, 'id': 'df', 'name': 'Cut.mp4', 'scheme': 'video', 'time': '20261203130000000', 'description': 'Draft, do not use.'}
    shelves = [{'id': 'A1', 'name': 'Published videos - Staff'}, {'id': 'A2', 'name': 'Animations'}]
    pools_ = {'A1': [trailer, plain, held, draft, old], 'A2': [deck, trailer]}
    now = datetime(2026, 12, 3, 14, 0, tzinfo=timezone.utc)
    got = [(a['id'], al['id']) for a, al in just_added(pools_, shelves, 'Hub feature', now, 90)]
    assert got == [('tr', 'A1'), ('dk', 'A2')], got
    assert ext_of(trailer) == 'mp4' and tidy_title(trailer) == 'SKAO event trailer 2026' and tidy_segment('Published videos - Staff') == 'Published videos'
    # Videos: tidy titles, one version of each, and a better poster when Canto's is a blank frame.
    assert clean_name({'name': 'SKA_LOW_ANIMATION_4K_no_sound.mp4'}) == 'SKA-Low animation'
    assert clean_name({'name': 'SKA-Mid impact video (subs) (1).mp4'}) == 'SKA-Mid impact video (with subtitles)'
    assert clean_name({'name': 'SCIENCE_MEETING_2025_v5_SUBS.mp4'}) == 'Science meeting 2025 (with subtitles)'
    assert clean_name({'name': 'Final dish installed.jpg'}) == 'Final dish installed', 'ordinary words stay'
    assert title_for({'scheme': 'video', 'name': 'SKAO event trailer 2026.mp4', 'description': 'A 72-second film introducing the SKAO.'}) == 'SKAO event trailer 2026', 'a year is not a file number in a video name'
    assert title_for({'scheme': 'video', 'name': 'SKA-Mid construction 2024.mp4', 'description': 'Montage video of 2024 SKA-Mid construction activities.'}) == 'SKA-Mid construction 2024'
    assert title_for({'name': 'SARAO G20 Visit 2025-171.jpg', 'description': 'Antennas of the MeerKAT radio telescope. More.'}) == 'Antennas of the MeerKAT radio telescope', 'photos: a numbered name gives way to the caption'
    assert title_for({'name': 'SKAO-S8-Truck-16x9.jpg', 'description': 'SKA-Low at night shown from height.'}) == 'SKA-Low at night shown from height'
    assert headline('This photograph shows SKAO Senior Operations Scientist Dr. Someone at work.') == 'This photograph shows SKAO Senior Operations Scientist Dr.'
    assert title_for({'name': 'AA05_STN_S8_6.jpg', 'description': 'Station S8-6 at dusk, with the Milky Way rising over the antennas in the far distance.'}) == 'Station S8-6 at dusk', 'code names give way to the description'
    assert headline('One Observatory operating two telescopes on three continents: the SKA-Low telescope in Australia and more.') == 'One Observatory operating two telescopes on three continents'
    assert headline('SKA-Low telescope artist impressions.') == 'SKA-Low telescope artist impressions'
    film = {'scheme': 'video', 'approvalStatus': 'Approved', 'copyright': 'SKAO'}
    eoy = [{**film, 'id': 'e1', 'name': 'EOY_VIDEO_25 (720p).mp4', 'width': 1280, 'height': 720, 'description': 'FOR PROJECT USE ONLY 2025 - SKAO year in review video'},
           {**film, 'id': 'e2', 'name': 'EOY_VIDEO_25_SOCIAL.mp4', 'width': 1080, 'height': 1920},
           {**film, 'id': 'e3', 'name': 'End of year video 2025 (1080p).mp4', 'width': 1920, 'height': 1080}]
    assert len({family_key(a) for a in eoy}) == 1, 'sizes and social cuts of one film are one family'
    assert not eligible(eoy[1], video_ok=True) and eligible(eoy[2], video_ok=True), 'portrait videos stay out of the 16:9 slideshow'
    assert best_versions(eoy, 'Hub feature') == {family_key(eoy[0]): 'e3'}, 'the landscape 1080p version is the one shown'
    assert CLASSIFICATION.search(text_of(eoy[0])) and title_for(eoy[0]) == 'End of year video 25', 'the label comes out of the title'
    impact = [{**film, 'id': 'i1', 'name': 'SKA-Mid impact video (no subs).mp4', 'width': 1920, 'height': 1080},
              {**film, 'id': 'i2', 'name': 'SKA-Mid impact video (subs) (1).mp4', 'width': 1920, 'height': 1080}]
    assert list(best_versions(impact, 'Hub feature').values()) == ['i2'], 'the subtitled copy wins a tie'
    assert family_key({'name': 'SKA-Low Core Animation.mp4'}) != family_key({'name': 'SKA-Mid Core Animation.mp4'})
    assert frames_from(b'') == [] and frames_at(None) == [] and frames_at('') == []
    # The gallery: picks first, in order; then one per upload batch, tagged then newest, films and animations in turn.
    trailer_ = ({**film, 'id': 't1', 'name': 'Trailer.mp4', 'width': 1920, 'height': 1080, 'time': '20261203120000000', 'tag': ['Hub feature']}, 'P')
    icri = [({**film, 'id': f'c{i}', 'name': f'Chart {i}.mp4', 'width': 1920, 'height': 1080, 'time': '20261203110000000', 'tag': ['Hub feature', 'animation']}, 'N') for i in range(4)]
    renders = [({**film, 'id': f'r{i}', 'name': f'SKA-Mid {w} Animation.mp4', 'width': 1920, 'height': 1080, 'time': '20260624100000000', 'description': 'A long description of the SKA-Mid dishes at the core, rendered.'}, 'N') for i, w in enumerate(['Core', 'Zoom-out', 'Dish'])]
    yir = ({**film, 'id': 'y1', 'name': 'End of year video 2025 (1080p).mp4', 'width': 1920, 'height': 1080, 'time': '20251210100000000'}, 'B')
    order = [a['id'] for a, _ in video_gallery([trailer_, yir] + icri + renders, 'Hub feature')]
    assert order[:2] == ['t1', 'c0'] and len(order) == 4, ('tagged first, one of each batch, films and animations in turn', order)
    assert sum(1 for i in order if i.startswith('r')) == 1, 'one of the three SKA-Mid renders'
    picked = [a['id'] for a, _ in video_gallery([trailer_, yir] + icri + renders, 'Hub feature', ['SKA-Mid Dish Animation.mp4', 'Missing.mp4', 'End of year video 2025 (1080p).mp4'])]
    assert picked[:2] == ['r2', 'y1'] and not any(i in ('r0', 'r1') for i in picked), ('picks lead in their order and stand for their batch', picked)
    assert is_animation(icri[0][0]) and not is_animation(trailer_[0]) and batch_of(*renders[0]) == batch_of(*renders[2])
    try:
        from PIL import Image, ImageDraw
        def frame(colour, bars):
            im = Image.new('RGB', (320, 180), colour); d = ImageDraw.Draw(im)
            for i in range(bars): d.rectangle((10 + i * 34, 40, 30 + i * 34, 140), fill='orange')
            b = io.BytesIO(); im.save(b, 'JPEG'); return b.getvalue()
        assert spread(frame((12, 14, 40), 0)) < BLANK_POSTER <= spread(frame((12, 14, 40), 6)), 'a flat opening frame counts as blank'
        assert max([frame((12, 14, 40), 1), frame((12, 14, 40), 9), frame((5, 5, 5), 0)], key=liveliness) == frame((12, 14, 40), 9), 'the fullest, most colourful frame wins'
    except ImportError:
        pass
    print('canto_sync self-test passed')

if __name__ == '__main__':
    argv = sys.argv[1:]
    if '--self-test' in argv: self_test(); sys.exit(0)
    opts = {}
    for i, a in enumerate(argv):
        if a.startswith('--'): opts[a] = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith('--') else True
    publish(opts) if '--publish' in opts else run(opts)
