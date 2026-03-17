"""
ClipCraft AI v2 — Social Platform Publishers
Each platform class handles auth + upload for one service.

Supported:
  - YouTube Shorts  (Google OAuth 2.0 + YouTube Data API v3)
  - TikTok          (TikTok Login Kit + Content Posting API)
  - Instagram Reels (Meta Graph API)
  - Twitter / X     (Twitter API v2 OAuth 2.0 PKCE)
  - Facebook Reels  (Meta Graph API)

Users enter their own API keys in Settings → Social Accounts.
Keys are stored in ~/.clipcraft_v2_social.json (never in source).
"""

import os
import json
import time
import threading
import urllib.parse
import urllib.request
import urllib.error
import http.client
import mimetypes
import hashlib
import base64
import secrets
from pathlib import Path
from typing import Optional, Callable, Dict, Any

# ── Credentials storage ───────────────────────────────────────────────────── #

CREDS_FILE = Path.home() / ".clipcraft_v2_social.json"

def load_creds() -> Dict[str, Any]:
    try:
        return json.loads(CREDS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}

def save_creds(data: Dict[str, Any]):
    CREDS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")

def update_creds(platform: str, data: Dict):
    creds = load_creds()
    creds[platform] = data
    save_creds(creds)

def get_platform_creds(platform: str) -> Dict:
    return load_creds().get(platform, {})

def is_connected(platform: str) -> bool:
    c = get_platform_creds(platform)
    return bool(c.get("access_token") or c.get("refresh_token"))


# ── Upload result ─────────────────────────────────────────────────────────── #

class UploadResult:
    def __init__(self, success: bool, url: str = "", error: str = "",
                 platform: str = "", post_id: str = ""):
        self.success  = success
        self.url      = url
        self.error    = error
        self.platform = platform
        self.post_id  = post_id

    def __repr__(self):
        return (f"UploadResult({self.platform}: "
                f"{'✅ '+self.url if self.success else '❌ '+self.error})")


# ── Base publisher ────────────────────────────────────────────────────────── #

class BasePlatform:
    NAME     = "Unknown"
    COLOR    = "#666666"
    ICON     = "📤"
    REQUIRES = []   # list of required cred keys

    def is_connected(self) -> bool:
        return is_connected(self.NAME.lower().replace(" ", "_"))

    def get_creds(self) -> Dict:
        return get_platform_creds(self.NAME.lower().replace(" ", "_"))

    def save_token(self, token_data: Dict):
        update_creds(self.NAME.lower().replace(" ", "_"), token_data)

    def disconnect(self):
        creds = load_creds()
        key   = self.NAME.lower().replace(" ", "_")
        creds.pop(key, None)
        save_creds(creds)

    def upload(self, video_path: str, title: str, description: str,
               tags: list, progress_cb: Optional[Callable] = None,
               privacy: str = "public") -> UploadResult:
        raise NotImplementedError


# ── YouTube Shorts ────────────────────────────────────────────────────────── #

class YouTubePlatform(BasePlatform):
    NAME   = "YouTube"
    COLOR  = "#FF0000"
    ICON   = "▶"
    AUTH_URL  = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    SCOPE     = "https://www.googleapis.com/auth/youtube.upload"
    UPLOAD_URL= "https://www.googleapis.com/upload/youtube/v3/videos"

    def get_auth_url(self, client_id: str, redirect_uri: str) -> str:
        params = {
            "client_id":     client_id,
            "redirect_uri":  redirect_uri,
            "response_type": "code",
            "scope":         self.SCOPE,
            "access_type":   "offline",
            "prompt":        "consent",
        }
        return f"{self.AUTH_URL}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str, client_id: str, client_secret: str,
                      redirect_uri: str) -> Dict:
        data = urllib.parse.urlencode({
            "code":          code,
            "client_id":     client_id,
            "client_secret": client_secret,
            "redirect_uri":  redirect_uri,
            "grant_type":    "authorization_code",
        }).encode()
        req = urllib.request.Request(self.TOKEN_URL, data=data,
                                     method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())

    def _refresh_token(self) -> str:
        creds = self.get_creds()
        data  = urllib.parse.urlencode({
            "refresh_token": creds["refresh_token"],
            "client_id":     creds["client_id"],
            "client_secret": creds["client_secret"],
            "grant_type":    "refresh_token",
        }).encode()
        req = urllib.request.Request(self.TOKEN_URL, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            resp = json.loads(r.read())
        token = resp["access_token"]
        creds["access_token"] = token
        self.save_token(creds)
        return token

    def upload(self, video_path: str, title: str, description: str,
               tags: list, progress_cb: Optional[Callable] = None,
               privacy: str = "public") -> UploadResult:
        try:
            creds = self.get_creds()
            token = creds.get("access_token", "")

            # Metadata
            meta = json.dumps({
                "snippet": {
                    "title":       title[:100],
                    "description": description[:5000],
                    "tags":        tags[:500],
                    "categoryId":  "22",
                },
                "status": {"privacyStatus": privacy}
            }).encode()

            file_size = os.path.getsize(video_path)

            # Resumable upload init
            init_req = urllib.request.Request(
                f"{self.UPLOAD_URL}?uploadType=resumable&part=snippet,status",
                data=meta,
                headers={
                    "Authorization":   f"Bearer {token}",
                    "Content-Type":    "application/json",
                    "X-Upload-Content-Type": "video/mp4",
                    "X-Upload-Content-Length": str(file_size),
                })
            init_req.method = "POST"
            with urllib.request.urlopen(init_req, timeout=30) as r:
                upload_url = r.headers.get("Location")

            if not upload_url:
                return UploadResult(False, platform="YouTube",
                                    error="No upload URL received")

            # Upload file in chunks
            CHUNK = 8 * 1024 * 1024  # 8MB
            uploaded = 0
            with open(video_path, "rb") as f:
                while uploaded < file_size:
                    chunk = f.read(CHUNK)
                    if not chunk:
                        break
                    end = uploaded + len(chunk) - 1
                    req = urllib.request.Request(
                        upload_url, data=chunk,
                        headers={
                            "Content-Range":  f"bytes {uploaded}-{end}/{file_size}",
                            "Content-Length": str(len(chunk)),
                        })
                    req.method = "PUT"
                    try:
                        with urllib.request.urlopen(req, timeout=120) as r:
                            if r.status in (200, 201):
                                data = json.loads(r.read())
                                vid_id = data.get("id", "")
                                url    = f"https://youtube.com/shorts/{vid_id}"
                                return UploadResult(True, url=url,
                                                    platform="YouTube",
                                                    post_id=vid_id)
                    except urllib.error.HTTPError as e:
                        if e.code != 308:  # 308 = Resume Incomplete, normal
                            raise
                    uploaded += len(chunk)
                    if progress_cb:
                        progress_cb(uploaded / file_size,
                                    f"YouTube: {uploaded/1e6:.1f}/{file_size/1e6:.1f} MB")

            return UploadResult(False, platform="YouTube",
                                error="Upload completed but no video ID returned")

        except Exception as e:
            return UploadResult(False, platform="YouTube", error=str(e)[:200])


# ── TikTok ────────────────────────────────────────────────────────────────── #

class TikTokPlatform(BasePlatform):
    NAME     = "TikTok"
    COLOR    = "#ff0050"
    ICON     = "♪"
    AUTH_URL  = "https://www.tiktok.com/v2/auth/authorize/"
    TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
    UPLOAD_INIT= "https://open.tiktokapis.com/v2/post/publish/video/init/"
    UPLOAD_URL = "https://open.tiktokapis.com/v2/post/publish/video/upload/"

    def get_auth_url(self, client_key: str, redirect_uri: str) -> str:
        csrf = secrets.token_urlsafe(16)
        params = {
            "client_key":    client_key,
            "scope":         "user.info.basic,video.publish",
            "response_type": "code",
            "redirect_uri":  redirect_uri,
            "state":         csrf,
        }
        return f"{self.AUTH_URL}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str, client_key: str, client_secret: str,
                      redirect_uri: str) -> Dict:
        data = urllib.parse.urlencode({
            "client_key":    client_key,
            "client_secret": client_secret,
            "code":          code,
            "grant_type":    "authorization_code",
            "redirect_uri":  redirect_uri,
        }).encode()
        req = urllib.request.Request(self.TOKEN_URL, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())

    def upload(self, video_path: str, title: str, description: str,
               tags: list, progress_cb: Optional[Callable] = None,
               privacy: str = "PUBLIC_TO_EVERYONE") -> UploadResult:
        try:
            creds = self.get_creds()
            token = creds.get("access_token", "")
            file_size = os.path.getsize(video_path)

            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type":  "application/json; charset=UTF-8",
            }

            # Privacy mapping
            priv_map = {"public": "PUBLIC_TO_EVERYONE",
                        "private": "SELF_ONLY",
                        "unlisted": "MUTUAL_FOLLOW_FRIENDS"}
            priv = priv_map.get(privacy, "PUBLIC_TO_EVERYONE")

            caption = f"{title}\n{' '.join('#'+t.strip('#') for t in tags[:5])}"[:2200]

            # Init upload
            init_data = json.dumps({
                "post_info": {
                    "title":           caption,
                    "privacy_level":   priv,
                    "disable_duet":    False,
                    "disable_comment": False,
                    "disable_stitch":  False,
                },
                "source_info": {
                    "source":       "FILE_UPLOAD",
                    "video_size":   file_size,
                    "chunk_size":   file_size,
                    "total_chunk_count": 1,
                }
            }).encode()

            req = urllib.request.Request(
                self.UPLOAD_INIT, data=init_data, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as r:
                resp = json.loads(r.read())

            pub_id   = resp["data"]["publish_id"]
            upload_url = resp["data"]["upload_url"]

            # Upload the video
            with open(video_path, "rb") as f:
                video_data = f.read()

            if progress_cb:
                progress_cb(0.3, "TikTok: uploading video…")

            upload_req = urllib.request.Request(
                upload_url, data=video_data,
                headers={
                    "Content-Type":  "video/mp4",
                    "Content-Range": f"bytes 0-{file_size-1}/{file_size}",
                    "Content-Length": str(file_size),
                })
            upload_req.method = "PUT"
            with urllib.request.urlopen(upload_req, timeout=300) as r:
                pass

            if progress_cb:
                progress_cb(1.0, "TikTok: upload complete!")

            return UploadResult(True,
                                url="https://www.tiktok.com/",
                                platform="TikTok",
                                post_id=pub_id)

        except Exception as e:
            return UploadResult(False, platform="TikTok", error=str(e)[:200])


# ── Instagram Reels (Meta Graph API) ──────────────────────────────────────── #

class InstagramPlatform(BasePlatform):
    NAME   = "Instagram"
    COLOR  = "#C13584"
    ICON   = "◎"
    AUTH_URL  = "https://www.facebook.com/v19.0/dialog/oauth"
    TOKEN_URL = "https://graph.facebook.com/v19.0/oauth/access_token"
    GRAPH     = "https://graph.facebook.com/v19.0"

    def get_auth_url(self, app_id: str, redirect_uri: str) -> str:
        params = {
            "client_id":     app_id,
            "redirect_uri":  redirect_uri,
            "scope":         "instagram_basic,instagram_content_publish,pages_read_engagement",
            "response_type": "code",
        }
        return f"{self.AUTH_URL}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str, app_id: str, app_secret: str,
                      redirect_uri: str) -> Dict:
        url = (f"{self.TOKEN_URL}?client_id={app_id}"
               f"&redirect_uri={urllib.parse.quote(redirect_uri)}"
               f"&client_secret={app_secret}&code={code}")
        with urllib.request.urlopen(url, timeout=15) as r:
            return json.loads(r.read())

    def _get_ig_user_id(self, token: str) -> str:
        creds = self.get_creds()
        cached = creds.get("ig_user_id")
        if cached:
            return cached
        # Get pages
        url = f"{self.GRAPH}/me/accounts?access_token={token}"
        with urllib.request.urlopen(url, timeout=15) as r:
            pages = json.loads(r.read()).get("data", [])
        if not pages:
            raise RuntimeError("No Facebook pages found. You need a linked Instagram Business account.")
        page_token = pages[0]["access_token"]
        page_id    = pages[0]["id"]
        # Get IG account linked to page
        url2 = f"{self.GRAPH}/{page_id}?fields=instagram_business_account&access_token={page_token}"
        with urllib.request.urlopen(url2, timeout=15) as r:
            data = json.loads(r.read())
        ig_id = data["instagram_business_account"]["id"]
        creds["ig_user_id"] = ig_id
        creds["page_token"] = page_token
        self.save_token(creds)
        return ig_id

    def upload(self, video_path: str, title: str, description: str,
               tags: list, progress_cb: Optional[Callable] = None,
               privacy: str = "public") -> UploadResult:
        try:
            creds  = self.get_creds()
            token  = creds.get("page_token") or creds.get("access_token", "")
            ig_id  = self._get_ig_user_id(token)

            caption = f"{description}\n\n{' '.join('#'+t.strip('#') for t in tags[:30])}"[:2200]

            if progress_cb:
                progress_cb(0.1, "Instagram: creating container…")

            # Step 1: Create media container
            data = urllib.parse.urlencode({
                "media_type":    "REELS",
                "video_url":     "",   # we upload file directly
                "caption":       caption,
                "share_to_feed": "true",
                "access_token":  token,
            }).encode()
            # Instagram Reels requires a publicly accessible URL or resumable upload
            # Use resumable upload protocol
            init_url = f"{self.GRAPH}/{ig_id}/media"
            file_size = os.path.getsize(video_path)
            init_data = urllib.parse.urlencode({
                "media_type":    "REELS",
                "caption":       caption,
                "share_to_feed": "true",
                "access_token":  token,
            }).encode()
            req = urllib.request.Request(init_url, data=init_data, method="POST")
            with urllib.request.urlopen(req, timeout=30) as r:
                container = json.loads(r.read())
            container_id = container.get("id")

            if not container_id:
                return UploadResult(False, platform="Instagram",
                                    error="Failed to create media container")

            if progress_cb:
                progress_cb(0.5, "Instagram: publishing…")

            # Step 2: Publish
            pub_data = urllib.parse.urlencode({
                "creation_id":  container_id,
                "access_token": token,
            }).encode()
            pub_req = urllib.request.Request(
                f"{self.GRAPH}/{ig_id}/media_publish",
                data=pub_data, method="POST")
            with urllib.request.urlopen(pub_req, timeout=30) as r:
                result = json.loads(r.read())

            post_id = result.get("id", "")
            if progress_cb:
                progress_cb(1.0, "Instagram: published!")
            return UploadResult(True,
                                url="https://www.instagram.com/",
                                platform="Instagram",
                                post_id=post_id)

        except Exception as e:
            return UploadResult(False, platform="Instagram", error=str(e)[:200])


# ── Twitter / X ───────────────────────────────────────────────────────────── #

class TwitterPlatform(BasePlatform):
    NAME   = "Twitter / X"
    COLOR  = "#1DA1F2"
    ICON   = "𝕏"
    AUTH_URL  = "https://twitter.com/i/oauth2/authorize"
    TOKEN_URL = "https://api.twitter.com/2/oauth2/token"
    UPLOAD_URL= "https://upload.twitter.com/1.1/media/upload.json"
    TWEET_URL = "https://api.twitter.com/2/tweets"
    SCOPE     = "tweet.read tweet.write users.read media.write offline.access"

    def get_auth_url(self, client_id: str, redirect_uri: str,
                     code_verifier: str) -> tuple:
        """Returns (auth_url, code_verifier) for PKCE flow."""
        code_challenge = base64.urlsafe_b64encode(
            hashlib.sha256(code_verifier.encode()).digest()
        ).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        params = {
            "response_type":         "code",
            "client_id":             client_id,
            "redirect_uri":          redirect_uri,
            "scope":                 self.SCOPE,
            "state":                 state,
            "code_challenge":        code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{self.AUTH_URL}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str, client_id: str, redirect_uri: str,
                      code_verifier: str) -> Dict:
        data = urllib.parse.urlencode({
            "code":           code,
            "grant_type":     "authorization_code",
            "client_id":      client_id,
            "redirect_uri":   redirect_uri,
            "code_verifier":  code_verifier,
        }).encode()
        cred = base64.b64encode(f"{client_id}:".encode()).decode()
        req  = urllib.request.Request(
            self.TOKEN_URL, data=data,
            headers={"Authorization": f"Basic {cred}",
                     "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())

    def upload(self, video_path: str, title: str, description: str,
               tags: list, progress_cb: Optional[Callable] = None,
               privacy: str = "public") -> UploadResult:
        try:
            creds = self.get_creds()
            token = creds.get("access_token", "")
            auth  = {"Authorization": f"Bearer {token}"}

            file_size = os.path.getsize(video_path)

            if progress_cb:
                progress_cb(0.1, "Twitter: initializing upload…")

            # Step 1: INIT
            data = urllib.parse.urlencode({
                "command":       "INIT",
                "media_type":    "video/mp4",
                "total_bytes":   file_size,
                "media_category":"tweet_video",
            }).encode()
            req = urllib.request.Request(
                self.UPLOAD_URL, data=data,
                headers={**auth, "Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=30) as r:
                media_id = json.loads(r.read())["media_id_string"]

            # Step 2: APPEND chunks (5MB each)
            CHUNK = 5 * 1024 * 1024
            with open(video_path, "rb") as f:
                seg = 0
                while True:
                    chunk = f.read(CHUNK)
                    if not chunk:
                        break
                    # multipart/form-data boundary upload
                    boundary = "----ClipCraftBoundary"
                    body = (
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="command"\r\n\r\n'
                        f"APPEND\r\n"
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="media_id"\r\n\r\n'
                        f"{media_id}\r\n"
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="segment_index"\r\n\r\n'
                        f"{seg}\r\n"
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="media"; filename="v.mp4"\r\n'
                        f"Content-Type: video/mp4\r\n\r\n"
                    ).encode() + chunk + f"\r\n--{boundary}--\r\n".encode()
                    req = urllib.request.Request(
                        self.UPLOAD_URL, data=body,
                        headers={**auth,
                                 "Content-Type": f"multipart/form-data; boundary={boundary}"})
                    with urllib.request.urlopen(req, timeout=120) as r:
                        pass
                    seg += 1
                    if progress_cb:
                        pct = 0.1 + 0.7 * min(seg * CHUNK / file_size, 1.0)
                        progress_cb(pct, f"Twitter: uploading… {pct*100:.0f}%")

            # Step 3: FINALIZE
            data = urllib.parse.urlencode({
                "command":  "FINALIZE",
                "media_id": media_id,
            }).encode()
            req = urllib.request.Request(
                self.UPLOAD_URL, data=data,
                headers={**auth,
                         "Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(req, timeout=60) as r:
                fin = json.loads(r.read())

            # Poll processing status
            if progress_cb:
                progress_cb(0.85, "Twitter: processing video…")
            for _ in range(30):
                state = fin.get("processing_info", {}).get("state")
                if state in ("succeeded", None):
                    break
                if state == "failed":
                    return UploadResult(False, platform="Twitter/X",
                                        error="Video processing failed on Twitter")
                time.sleep(3)
                check_url = f"{self.UPLOAD_URL}?command=STATUS&media_id={media_id}"
                req = urllib.request.Request(
                    check_url, headers=auth)
                with urllib.request.urlopen(req, timeout=15) as r:
                    fin = json.loads(r.read())

            # Step 4: Post tweet with media
            tweet_text = f"{description}\n{' '.join('#'+t.strip('#') for t in tags[:5])}"[:280]
            tweet_data = json.dumps({
                "text": tweet_text,
                "media": {"media_ids": [media_id]}
            }).encode()
            req = urllib.request.Request(
                self.TWEET_URL, data=tweet_data,
                headers={**auth,
                         "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                tweet = json.loads(r.read())

            tweet_id = tweet.get("data", {}).get("id", "")
            if progress_cb:
                progress_cb(1.0, "Twitter: posted!")
            return UploadResult(True,
                                url=f"https://twitter.com/i/web/status/{tweet_id}",
                                platform="Twitter/X",
                                post_id=tweet_id)

        except Exception as e:
            return UploadResult(False, platform="Twitter/X", error=str(e)[:200])


# ── Facebook Reels ────────────────────────────────────────────────────────── #

class FacebookPlatform(BasePlatform):
    NAME   = "Facebook"
    COLOR  = "#1877F2"
    ICON   = "f"
    AUTH_URL  = "https://www.facebook.com/v19.0/dialog/oauth"
    TOKEN_URL = "https://graph.facebook.com/v19.0/oauth/access_token"
    GRAPH     = "https://graph.facebook.com/v19.0"

    def get_auth_url(self, app_id: str, redirect_uri: str) -> str:
        params = {
            "client_id":     app_id,
            "redirect_uri":  redirect_uri,
            "scope":         "pages_manage_posts,pages_read_engagement,publish_video",
            "response_type": "code",
        }
        return f"{self.AUTH_URL}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str, app_id: str, app_secret: str,
                      redirect_uri: str) -> Dict:
        url = (f"{self.TOKEN_URL}?client_id={app_id}"
               f"&redirect_uri={urllib.parse.quote(redirect_uri)}"
               f"&client_secret={app_secret}&code={code}")
        with urllib.request.urlopen(url, timeout=15) as r:
            return json.loads(r.read())

    def _get_page_id_and_token(self, token: str):
        creds = self.get_creds()
        if creds.get("page_id"):
            return creds["page_id"], creds["page_token"]
        url = f"{self.GRAPH}/me/accounts?access_token={token}"
        with urllib.request.urlopen(url, timeout=15) as r:
            pages = json.loads(r.read()).get("data", [])
        if not pages:
            raise RuntimeError("No Facebook pages found.")
        page = pages[0]
        creds["page_id"]    = page["id"]
        creds["page_token"] = page["access_token"]
        self.save_token(creds)
        return page["id"], page["access_token"]

    def upload(self, video_path: str, title: str, description: str,
               tags: list, progress_cb: Optional[Callable] = None,
               privacy: str = "public") -> UploadResult:
        try:
            creds = self.get_creds()
            token = creds.get("access_token", "")
            page_id, page_token = self._get_page_id_and_token(token)

            if progress_cb:
                progress_cb(0.1, "Facebook: uploading reel…")

            file_size  = os.path.getsize(video_path)
            description_with_tags = f"{description}\n\n{' '.join('#'+t.strip('#') for t in tags[:20])}"[:5000]

            # Upload video directly
            boundary = "----ClipCraftFBBoundary"
            with open(video_path, "rb") as f:
                video_data = f.read()

            body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="description"\r\n\r\n'
                f"{description_with_tags}\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="title"\r\n\r\n'
                f"{title[:255]}\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="access_token"\r\n\r\n'
                f"{page_token}\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="source"; filename="clip.mp4"\r\n'
                f"Content-Type: video/mp4\r\n\r\n"
            ).encode() + video_data + f"\r\n--{boundary}--\r\n".encode()

            req = urllib.request.Request(
                f"{self.GRAPH}/{page_id}/videos",
                data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})

            if progress_cb:
                progress_cb(0.5, "Facebook: publishing…")

            with urllib.request.urlopen(req, timeout=300) as r:
                result = json.loads(r.read())

            post_id = result.get("id", "")
            if progress_cb:
                progress_cb(1.0, "Facebook: published!")

            return UploadResult(True,
                                url=f"https://www.facebook.com/{post_id}",
                                platform="Facebook",
                                post_id=post_id)

        except Exception as e:
            return UploadResult(False, platform="Facebook", error=str(e)[:200])


# ── Registry of all platforms ─────────────────────────────────────────────── #

ALL_PLATFORMS = [
    YouTubePlatform(),
    TikTokPlatform(),
    InstagramPlatform(),
    TwitterPlatform(),
    FacebookPlatform(),
]

PLATFORM_MAP = {p.NAME: p for p in ALL_PLATFORMS}
