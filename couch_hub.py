"""
Couch Hub - a fullscreen "TV mode" launcher for your PC, like Steam Big Picture,
for YouTube, Netflix, Prime, Hotstar, Spotify, Steam and anything you add.

Control it with:
  * keyboard (arrows + Enter) or mouse
  * an air-mouse / USB remote (D-pad = arrows, OK = Enter)
  * an Xbox/PlayStation controller
  * your phone's browser (scan the QR code)

Run:  python couch_hub.py        (or double-click start.bat)

Press  Home  in any app opened from the hub to come back to it.

Edit apps.json to add/remove tiles.
"""
import argparse
import asyncio
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import aiohttp
from aiohttp import web, WSMsgType

HERE = Path(__file__).resolve().parent
TOKEN_FILE = HERE / "remote_token.txt"
IS_WIN = platform.system() == "Windows"

# Smart-TV identities for YouTube's TV interface, newest first. If YouTube says the "device no longer fully
# supports YouTube", Couch Hub moves to the next one and remembers the one that works (apps.json: tv_user_agent).
TV_USER_AGENTS = [
    # Sony BRAVIA (Google TV) running the YouTube TV app - the default
    "Mozilla/5.0 (Linux armeabi-v7a; Android 12) Cobalt/25.lts.30.1034943-gold (unlike Gecko) v8/8.8.278.17-jit gles "
    "Starboard/16, Sony_ATV_MT5895/BRAVIA.2024 (Sony, BRAVIA 7, Wired) com.google.android.youtube.tv/5.30.301",
    "Mozilla/5.0 (SMART-TV; LINUX; Tizen 8.0) AppleWebKit/537.36 (KHTML, like Gecko) 120.0.6099.5/8.0 TV Safari/537.36",
    "Mozilla/5.0 (Web0S; Linux/SmartTV) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 WebAppManager",
    "Mozilla/5.0 (Linux armeabi-v7a; Android 12) Cobalt/25.lts.30.1034943-gold (unlike Gecko) v8/8.8.278.17-jit gles "
    "Starboard/16, Google_ATV_2024/STTE.231215.005 (google, Chromecast) com.google.android.youtube.tv/5.30.301",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; Xbox; Xbox Series X) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/48.0.2564.82 Safari/537.36 Edge/20.02",
]
# Runs inside YouTube's TV app: whenever a video plays, switch it to the best quality it offers
# (instead of "Auto", which drops resolution to save bandwidth).
YT_BEST_QUALITY_JS = r"""
(() => {
  if (window.__couchBestQuality) return; window.__couchBestQuality = true;
  // TV apps ask "can you decode this?" with TV-only details (width=, height=, framerate=, bitrate=...).
  // Desktop browsers answer "no" to those, so YouTube falls back to 720p. Ask only about the codec instead.
  // HDR requests (eotf=...) still get "no", so videos stay in normal (SDR) colour.
  window.__couchAsked = [];
  // Answer like a real 4K SDR TV: realistic limits, "no" to impossible values, unknown options and HDR.
  // (YouTube sends trick questions such as width=99999; a browser that says "yes" to everything gets 720p.)
  const LIMITS = {width: [1, 3840], height: [1, 2160], framerate: [1, 60], bitrate: [1, 200000000], channels: [1, 8]};
  const fix = (orig) => (type) => {
    const s = String(type);
    if (window.__couchAsked.length < 60) window.__couchAsked.push(s);
    const parts = s.split(';').map(x => x.trim()).filter(Boolean);
    const base = parts.shift();
    let codecs = null;
    for (const p of parts) {
      const i = p.indexOf('=');
      if (i < 0) return false;
      const k = p.slice(0, i).trim().toLowerCase(), v = p.slice(i + 1).trim().replace(/^"|"$/g, '');
      if (k === 'codecs') { codecs = v; continue; }
      if (k in LIMITS) { const n = Number(v); if (!(n >= LIMITS[k][0] && n <= LIMITS[k][1])) return false; continue; }
      if (k === 'eotf') { if (v !== 'bt709') return false; continue; }
      if (k === 'cryptoblockformat') { if (v !== 'subsample') return false; continue; }
      if (k === 'decode-to-texture') { if (v !== 'true' && v !== 'false') return false; continue; }
      if (k === 'experimental') { if (v !== 'allowed') return false; continue; }
      if (k === 'tunnelmode') { if (v !== 'false') return false; continue; }
      return false;                                     // an option a real TV wouldn't know
    }
    if (codecs && /^vp09\.\d+\.\d+\.\d+\.\d+\.\d+\.(16|18)\b/.test(codecs)) return false;   // HDR (PQ/HLG)
    if (codecs && /^av01\.\d+\.\d+[MH]\.10\.\d+\.\d+\.\d+\.(16|18)\b/.test(codecs)) return false;
    return orig(codecs ? base + '; codecs="' + codecs + '"' : base);
  };
  try { const o = MediaSource.isTypeSupported.bind(MediaSource); MediaSource.isTypeSupported = fix(o); } catch (e) {}
  try {
    const o = HTMLMediaElement.prototype.canPlayType;
    HTMLMediaElement.prototype.canPlayType = function (t) { return fix(x => o.call(this, x))(t) ? 'probably' : ''; };
  } catch (e) {}
  const ORDER = ['highres','hd2880','hd2160','hd1440','hd1080','hd720','large','medium','small','tiny'];
  const rank = q => { const i = ORDER.indexOf(q); return i < 0 ? 99 : i; };
  setInterval(() => {
    for (const p of document.querySelectorAll('.html5-video-player, #movie_player')) {
      try {
        if (typeof p.getAvailableQualityLevels !== 'function') continue;
        const levels = p.getAvailableQualityLevels().filter(q => q !== 'auto').sort((a, b) => rank(a) - rank(b));
        if (!levels.length) continue;
        const best = levels[0];
        if (typeof p.getPlaybackQuality === 'function' && p.getPlaybackQuality() === best) continue;
        if (typeof p.setPlaybackQualityRange === 'function') p.setPlaybackQualityRange(best, best);
        if (typeof p.setPlaybackQuality === 'function') p.setPlaybackQuality(best);
      } catch (e) {}
    }
  }, 1500);
})();
"""

# Runs inside every app opened from the hub: Backspace (when not typing) goes back a page, or to the hub from
# the app's first page; a small "Couch Hub" button appears in the corner when the mouse moves.
BACK_JS = r"""
(() => {
  if (window.__couchBack) return; window.__couchBack = true;
  if (/^(127\.0\.0\.1|localhost)$/.test(location.hostname) && /^\/(hub|remote)/.test(location.pathname)) return;  // the hub itself
  const call = m => { try { window.couchHub && window.couchHub(m); } catch (e) {} };
  const ytTV = location.hostname.endsWith('youtube.com') && /^\/tv/.test(location.pathname);
  addEventListener('keydown', e => {
    if (e.key !== 'Backspace' || ytTV) return;            // YouTube's TV app has its own Back on Backspace/Esc
    const t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    e.preventDefault(); e.stopImmediatePropagation(); call('back');
  }, true);
  const make = () => {
    if (document.getElementById('__couch_home')) return;
    const b = document.createElement('button');
    b.id = '__couch_home'; b.type = 'button'; b.textContent = '\u2190  Couch Hub';
    Object.assign(b.style, {position: 'fixed', top: '16px', left: '16px', zIndex: '2147483647', padding: '12px 20px',
      borderRadius: '999px', border: '1px solid rgba(255,255,255,.22)', background: 'rgba(11,12,16,.82)', color: '#f2efe9',
      font: '600 16px Inter, "Segoe UI", system-ui, sans-serif', cursor: 'pointer', opacity: '0', pointerEvents: 'none',
      transition: 'opacity .25s, transform .2s', backdropFilter: 'blur(12px)'});
    b.onmouseenter = () => { b.style.transform = 'translateX(2px)'; };
    b.onmouseleave = () => { b.style.transform = ''; };
    b.onclick = e => { e.preventDefault(); e.stopPropagation(); call('home'); };
    document.documentElement.appendChild(b);
    let timer;
    addEventListener('mousemove', () => {
      b.style.opacity = '1'; b.style.pointerEvents = 'auto'; clearTimeout(timer);
      timer = setTimeout(() => { if (!b.matches(':hover')) { b.style.opacity = '0'; b.style.pointerEvents = 'none'; } }, 2500);
    }, {passive: true});
  };
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', make); else make();
})();
"""

UNSUPPORTED_PHRASES = ("no longer fully supports", "no longer supports youtube", "isn't supported on this device",
                       "not supported on this device")


# ============================================================ keyboard / mouse
class DryInput:
    def move(self, dx, dy): print(f"  [input] move {dx:+d},{dy:+d}")
    def click(self, b, n=1): print(f"  [input] click {b} x{n}")
    def scroll(self, dx, dy): print(f"  [input] scroll {dx:+d},{dy:+d}")
    def press(self, names): print("  [input] keys", "+".join(names))
    def type(self, s): print("  [input] type", repr(s))


class RealInput:
    def __init__(self):
        from pynput.mouse import Controller as Mouse, Button
        from pynput.keyboard import Controller as Keyboard, Key
        self.m, self.k, self.Button = Mouse(), Keyboard(), Button
        K = Key
        self.named = {
            "space": K.space, "enter": K.enter, "esc": K.esc, "backspace": K.backspace,
            "tab": K.tab, "left": K.left, "right": K.right, "up": K.up, "down": K.down,
            "ctrl": K.ctrl, "shift": K.shift, "alt": K.alt, "win": K.cmd,
            "home": K.home, "end": K.end, "pageup": K.page_up, "pagedown": K.page_down,
            "f4": K.f4, "f5": K.f5, "f11": K.f11,
            "playpause": K.media_play_pause, "next": K.media_next, "prev": K.media_previous,
            "volup": K.media_volume_up, "voldown": K.media_volume_down, "mute": K.media_volume_mute,
        }

    def _key(self, name):
        if name in self.named:
            return self.named[name]
        if len(name) == 1 and name.isprintable():
            return name
        raise ValueError(f"unknown key {name!r}")

    def move(self, dx, dy): self.m.move(dx, dy)

    def click(self, b, n=1):
        self.m.click({"left": self.Button.left, "right": self.Button.right,
                      "middle": self.Button.middle}[b], n)

    def scroll(self, dx, dy): self.m.scroll(dx, dy)

    def press(self, names):
        keys = [self._key(n) for n in names]
        for k in keys:
            self.k.press(k)
        for k in reversed(keys):
            self.k.release(k)

    def type(self, s): self.k.type(s)


# ============================================================ Windows helpers
def force_foreground(title_part):
    """Bring the window whose title contains title_part to the front (Windows)."""
    if not IS_WIN:
        return False
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if title_part in buf.value:
                    found.append(hwnd)
                    return False
        return True

    user32.EnumWindows(cb, 0)
    if not found:
        return False
    h = found[0]
    if user32.IsIconic(h):
        user32.ShowWindow(h, 9)  # SW_RESTORE
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    me = kernel32.GetCurrentThreadId()
    user32.AttachThreadInput(fg_thread, me, True)
    user32.BringWindowToTop(h)
    user32.SetForegroundWindow(h)
    user32.AttachThreadInput(fg_thread, me, False)
    return True


def foreground_pid():
    import ctypes
    from ctypes import wintypes
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


def start_home_hotkey(loop, on_home, should_capture):
    """Home key -> back to the hub, but only while the hub's window (or an app opened from it) is in front,
    so Home keeps working normally everywhere else. A remote's 'Browser Home' button always works."""
    if not IS_WIN:
        return
    try:
        import ctypes
        from pynput import keyboard
    except Exception as e:
        print("  (home hotkey disabled:", e, ")")
        return
    VK_BROWSER_HOME, VK_HOME = 0xAC, 0x24
    holder = {"captured": False}

    def filt(msg, data):
        vk = data.vkCode
        down = msg in (0x0100, 0x0104)
        if vk == VK_BROWSER_HOME:
            if down:
                asyncio.run_coroutine_threadsafe(on_home(), loop)
            holder["l"].suppress_event()          # don't let the browser also handle it
        elif vk == VK_HOME:
            if down:
                holder["captured"] = bool(should_capture())
                if holder["captured"]:
                    asyncio.run_coroutine_threadsafe(on_home(), loop)
            if holder["captured"]:
                holder["l"].suppress_event()
        return True

    holder["l"] = keyboard.Listener(win32_event_filter=filt)
    holder["l"].start()


# ============================================================ browser control (CDP)
BROWSERS = {
    "brave": (r"BraveSoftware\Brave-Browser\Application\brave.exe", ("brave", "brave-browser")),
    "edge": (r"Microsoft\Edge\Application\msedge.exe", ("msedge", "microsoft-edge")),
    "chrome": (r"Google\Chrome\Application\chrome.exe", ("google-chrome", "chrome", "chromium")),
}


def find_exact(name):
    """Path of one named browser, or None if it isn't installed."""
    if name not in BROWSERS:
        return None
    rel, cmds = BROWSERS[name]
    for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(k)
        if base and os.path.isfile(os.path.join(base, rel)):
            return os.path.join(base, rel)
    for cmd in cmds:
        p = shutil.which(cmd)
        if p:
            return p
    return None


def find_browser(pref):
    """(name, path): the preferred browser, else the first installed one."""
    if pref and os.path.isfile(pref):
        return "custom", pref
    for name in [pref] + [b for b in BROWSERS if b != pref]:
        p = find_exact(name)
        if p:
            return name, p
    return None, None


class BrowserCtl:
    """Runs one fullscreen browser window and steers it over the DevTools protocol."""

    def __init__(self, name, exe, cdp_port, hub_url, profile_root, extra_args):
        self.name, self.exe, self.cdp_port, self.hub_url = name, exe, cdp_port, hub_url
        self.profile_root, self.extra = Path(profile_root), extra_args
        self.profile = str(self.profile_root / f"{name}-profile")
        self.tv_uas = list(TV_USER_AGENTS)
        self.tv_ua = self.tv_uas[0]
        self.on_tv_ua = None      # callback to remember a working TV identity
        self.tv_check = None
        self.session = None
        self.ws = None
        self.reader = None
        self.target_id = None
        self.msg_id = 0
        self.pending = {}
        self.pid = None           # the hub browser's main process (owns its window)
        self.side = None          # a second browser for apps that stream better elsewhere (Netflix/Prime in Edge)
        self.tv = False          # YouTube-TV user agent currently applied
        self.mode = "hub"        # hub | web | tv | app
        self.lock = asyncio.Lock()

    async def _http(self, path):
        async with self.session.get(f"http://127.0.0.1:{self.cdp_port}{path}",
                                    timeout=aiohttp.ClientTimeout(total=2)) as r:
            return await r.json(content_type=None)

    async def alive(self):
        try:
            await self._http("/json/version")
            return True
        except Exception:
            return False

    async def launch(self):
        if not self.exe:
            raise RuntimeError("Brave/Edge/Chrome not found - set \"browser\" in apps.json to its .exe path")
        args = [self.exe,
                f"--remote-debugging-port={self.cdp_port}",
                f"--user-data-dir={self.profile}",
                "--no-first-run", "--no-default-browser-check",
                "--start-fullscreen",
                "--autoplay-policy=no-user-gesture-required",
                f"--app={self.hub_url}", *self.extra]
        kw = {"creationflags": 0x00000008} if IS_WIN else {"start_new_session": True}  # detached
        self.pid = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw).pid
        for _ in range(75):
            await asyncio.sleep(0.2)
            if await self.alive():
                break
        else:
            raise RuntimeError("browser did not start")
        self.tv, self.mode = False, "hub"

    async def connect(self):
        if self.ws is not None and not self.ws.closed:
            return
        if not await self.alive():
            await self.launch()
        pages = []
        for _ in range(25):
            pages = [t for t in await self._http("/json/list")
                     if t.get("type") == "page"
                     and not t.get("url", "").startswith(("devtools://", "chrome-extension://"))]
            if pages:
                break
            await asyncio.sleep(0.2)
        if not pages:
            raise RuntimeError("no browser page to control")
        pages.sort(key=lambda t: 0 if t["url"].startswith(self.hub_url) else 1)
        self.target_id = pages[0]["id"]
        self.ws = await self.session.ws_connect(pages[0]["webSocketDebuggerUrl"], max_msg_size=0)
        self.reader = asyncio.create_task(self._read(self.ws))
        try:  # Back key + "Couch Hub" button in every app page
            await self.call("Runtime.enable")
            await self.call("Runtime.addBinding", {"name": "couchHub"})
            await self.call("Page.enable")
            await self.call("Page.addScriptToEvaluateOnNewDocument", {"source": BACK_JS})
        except Exception as e:
            print("  (back button setup failed:", e, ")")
        if self.tv:  # overrides die with the old connection; re-apply
            await self.call("Emulation.setUserAgentOverride", {"userAgent": self.tv_ua})
            await self.call("Page.addScriptToEvaluateOnNewDocument", {"source": YT_BEST_QUALITY_JS})

    async def _read(self, ws):
        try:
            async for m in ws:
                if m.type == WSMsgType.TEXT:
                    d = json.loads(m.data)
                    if d.get("method") == "Runtime.bindingCalled" and d["params"].get("name") == "couchHub":
                        asyncio.create_task(self._from_page(d["params"].get("payload")))
                        continue
                    f = self.pending.pop(d.get("id"), None)
                    if f and not f.done():
                        if "error" in d:
                            f.set_exception(RuntimeError(d["error"].get("message")))
                        else:
                            f.set_result(d.get("result", {}))
        finally:
            for f in self.pending.values():
                if not f.done():
                    f.set_exception(ConnectionError("browser connection closed"))
            self.pending.clear()

    async def call(self, method, params=None, _retry=True):
        await self.connect()
        self.msg_id += 1
        i = self.msg_id
        fut = asyncio.get_running_loop().create_future()
        self.pending[i] = fut
        try:
            await self.ws.send_json({"id": i, "method": method, "params": params or {}})
            return await asyncio.wait_for(fut, 8)
        except (ConnectionError, aiohttp.ClientError):
            self.pending.pop(i, None)
            if _retry:
                self.ws = None
                return await self.call(method, params, False)
            raise

    async def _drop_session(self):
        """Closing our DevTools session removes the user-agent override."""
        if self.ws is not None and not self.ws.closed:
            await self.ws.close()
        self.ws = None

    async def _page_text(self):
        try:
            r = await self.call("Runtime.evaluate", {"expression": "document.body ? document.body.innerText : ''",
                                                      "returnByValue": True})
            return (r.get("result", {}).get("value") or "").lower()
        except Exception:
            return ""

    async def _check_tv(self):
        """Watch the TV page; if YouTube rejects this TV identity, try the next one."""
        tried = 0
        while tried < len(self.tv_uas):
            bad = False
            for _ in range(14):                          # the TV app takes a few seconds to render
                await asyncio.sleep(1)
                if not self.tv or self.mode != "tv":
                    return
                text = await self._page_text()
                if any(p in text for p in UNSUPPORTED_PHRASES):
                    bad = True
                    break
            if not bad:
                if self.on_tv_ua:
                    self.on_tv_ua(self.tv_ua)
                return
            tried += 1
            i = (self.tv_uas.index(self.tv_ua) + 1) % len(self.tv_uas)
            self.tv_ua = self.tv_uas[i]
            print(f"  YouTube rejected that TV identity; trying #{i + 1}")
            await self.call("Emulation.setUserAgentOverride", {"userAgent": self.tv_ua})
            await self.call("Page.reload", {"ignoreCache": True})
        print("  YouTube rejected every TV identity; leaving the last one in place")

    async def open_url(self, url, tv=False):
        async with self.lock:
            if self.tv and not tv:
                self.tv = False
                await self._drop_session()
            if tv and not self.tv:
                await self.call("Emulation.setUserAgentOverride", {"userAgent": self.tv_ua})
                await self.call("Page.enable")
                await self.call("Page.addScriptToEvaluateOnNewDocument", {"source": YT_BEST_QUALITY_JS})
                self.tv = True
            await self.call("Page.navigate", {"url": url})
            self.mode = "tv" if tv else "web"
            if tv:
                if self.tv_check and not self.tv_check.done():
                    self.tv_check.cancel()
                self.tv_check = asyncio.create_task(self._check_tv())

    async def diag(self):
        js = r"""(() => {
          const v = document.querySelector('video');
          const p = [...document.querySelectorAll('.html5-video-player, #movie_player')].find(x => x.getAvailableQualityLevels);
          let q = null, levels = null;
          try { q = p && p.getPlaybackQuality(); levels = p && p.getAvailableQualityLevels(); } catch (e) {}
          let codec = null;
          try { const s = p && p.getStatsForNerds && p.getStatsForNerds(); codec = s && (s.codecs || s.video_codec || null); } catch (e) {}
          return {fix: !!window.__couchBestQuality, asked: (window.__couchAsked || []).slice(0, 40),
                  hasH5vcc: typeof window.h5vcc,
                  url: location.href, ua: navigator.userAgent.slice(0, 60), dpr: devicePixelRatio,
                  screen: [screen.width, screen.height], window: [innerWidth, innerHeight],
                  playing: v ? [v.videoWidth, v.videoHeight] : null, quality: q, levels, codec,
                  dropped: v && v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality().droppedVideoFrames : null};
        })()"""
        r = await self.call("Runtime.evaluate", {"expression": js, "returnByValue": True})
        return r.get("result", {}).get("value")

    async def _from_page(self, what):
        try:
            if what == "home":
                await self.home()
            elif what == "back":
                await self.back()
        except Exception as e:
            print("  (page action failed:", e, ")")

    async def back(self):
        """One page back inside the app; from the app's first page, back to the hub."""
        h = await self.call("Page.getNavigationHistory")
        i, entries = h["currentIndex"], h["entries"]
        if entries[i]["url"].startswith(self.hub_url):
            return
        if i <= 0 or entries[i - 1]["url"].startswith(self.hub_url) or entries[i - 1]["url"] == "about:blank":
            await self.home()
        else:
            await self.call("Page.navigateToHistoryEntry", {"entryId": entries[i - 1]["id"]})

    async def current_url(self):
        try:
            h = await self.call("Page.getNavigationHistory")
            return h["entries"][h["currentIndex"]]["url"]
        except Exception:
            return ""

    def open_side(self, name, exe, url):
        """Open an app full screen in another browser (own profile), closing any earlier one."""
        self.close_side()
        prof = self.profile_root / f"{name}-apps-profile"
        args = [exe, f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check",
                "--start-fullscreen", "--autoplay-policy=no-user-gesture-required", f"--app={url}"]
        kw = {"creationflags": 0x00000008} if IS_WIN else {"start_new_session": True}
        self.side = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
        self.mode = "app"

    def close_side(self):
        p, self.side = self.side, None
        if p and p.poll() is None:
            try:
                if IS_WIN:
                    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True,
                                   creationflags=0x08000000)
                else:
                    p.terminate()
            except Exception:
                pass

    async def home(self):
        self.close_side()                         # stop Netflix/Prime playing in the background
        async with self.lock:
            was_app = self.mode == "app"
            if self.tv:
                self.tv = False
                await self._drop_session()
            if await self.alive():
                await self.call("Page.navigate", {"url": self.hub_url})
            else:
                await self.connect()          # relaunches straight into the hub
            self.mode = "hub"
            await self._raise(was_app)

    async def _raise(self, hard):
        try:
            wid = (await self.call("Browser.getWindowForTarget", {"targetId": self.target_id}))["windowId"]
            states = ("minimized", "normal", "fullscreen") if hard else ("fullscreen",)
            for st in states:
                try:
                    await self.call("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": st}})
                    await asyncio.sleep(0.05)
                except Exception:
                    pass
            await self.call("Page.bringToFront")
        except Exception as e:
            print("  (couldn't raise window:", e, ")")
        if IS_WIN:
            for _ in range(10):  # wait until the hub page has set its title
                await asyncio.sleep(0.2)
                if await asyncio.to_thread(force_foreground, "Couch Hub"):
                    break

    async def switch(self, name, exe):
        """Close the current browser and reopen the hub in another one."""
        await self.close()
        for _ in range(25):
            if not await self.alive():
                break
            await asyncio.sleep(0.2)
        self.name, self.exe = name, exe
        self.profile = str(self.profile_root / f"{name}-profile")
        await self.home()

    async def close(self):
        self.close_side()
        try:
            await self.call("Browser.close")
        except Exception:
            pass
        self.ws, self.tv, self.mode = None, False, "hub"


# ============================================================ Windows shortcuts
APP_ICON = HERE / "icons" / "app" / "couch-hub.ico"
LAUNCHER = HERE / "launch.pyw"


def pythonw():
    p = Path(sys.executable).with_name("pythonw.exe")
    return str(p if p.exists() else sys.executable)


def make_shortcut(lnk, args=""):
    """Create a Windows .lnk that runs the quiet launcher, with the Couch Hub icon."""
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:CH_LNK);"
          "$s.TargetPath=$env:CH_TARGET;$s.Arguments=$env:CH_ARGS;$s.WorkingDirectory=$env:CH_DIR;"
          "$s.IconLocation=$env:CH_ICON;$s.Description='Couch Hub: TV-style launcher';$s.Save()")
    env = dict(os.environ, CH_LNK=str(lnk), CH_TARGET=pythonw(),
               CH_ARGS=f'"{LAUNCHER}" {args}'.strip(), CH_DIR=str(HERE), CH_ICON=f"{APP_ICON},0")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                   env=env, check=True, creationflags=0x08000000)


def startmenu_dir():
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def autostart_lnk():
    return startmenu_dir() / "Startup" / "Couch Hub.lnk"


def desktop_dir():
    out = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                         capture_output=True, text=True, creationflags=0x08000000).stdout.strip()
    return Path(out) if out else Path.home() / "Desktop"


def install_shortcuts():
    if not IS_WIN:
        print("Shortcuts are only created on Windows.")
        return
    made = []
    for lnk in (startmenu_dir() / "Couch Hub.lnk", desktop_dir() / "Couch Hub.lnk"):
        make_shortcut(lnk)
        made.append(str(lnk))
    print("Created:\n  " + "\n  ".join(made))


def set_autostart(on):
    if not IS_WIN:
        return
    lnk = autostart_lnk()
    if on:
        make_shortcut(lnk, "--background")
    elif lnk.exists():
        lnk.unlink()


# ============================================================ misc helpers
def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def load_token(new=False):
    if TOKEN_FILE.exists() and not new:
        t = TOKEN_FILE.read_text().strip()
        if t:
            return t
    t = secrets.token_urlsafe(8)
    TOKEN_FILE.write_text(t)
    return t


def clamp(v, lo, hi):
    return max(lo, min(hi, int(v)))


def open_native(target, args=None):
    if args:
        subprocess.Popen([target, *args])
    elif IS_WIN:
        os.startfile(target)
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


def sleep_pc(dry):
    if dry:
        print("  [power] SLEEP")
        return
    s = platform.system()
    if s == "Windows":
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
    elif s == "Darwin":
        subprocess.Popen(["pmset", "sleepnow"])
    else:
        subprocess.Popen(["systemctl", "suspend"])


def shutdown_pc(dry):
    if dry:
        print("  [power] SHUT DOWN")
        return
    s = platform.system()
    if s == "Windows":
        subprocess.Popen(["shutdown", "/s", "/t", "0"], creationflags=0x08000000)
    elif s == "Darwin":
        subprocess.Popen(["osascript", "-e", 'tell app "System Events" to shut down'])
    else:
        subprocess.Popen(["systemctl", "poweroff"])


def lock_pc(inp, dry):
    if dry:
        print("  [power] LOCK")
    elif IS_WIN:
        import ctypes
        ctypes.windll.user32.LockWorkStation()
    else:
        inp.press(["win", "l"])


PORT_HOLDER = {"port": 8765}


def merge_new_defaults(cfg, cfg_path):
    """Apps that ship in a later update are added to an existing apps.json once (never re-added if removed)."""
    path = HERE / "default_apps.json"
    if not path.exists():
        return cfg
    try:
        defaults = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return cfg
    have = {t["id"] for r in cfg.get("rows", []) for t in r.get("tiles", [])}
    by_id = {t["id"]: t for r in defaults.get("rows", []) for t in r["tiles"]}
    filled = False
    for r in cfg.get("rows", []):
        for t in r.get("tiles", []):
            for k, v in by_id.get(t["id"], {}).items():
                if k not in t and k in ("browser",):
                    t[k] = v
                    filled = True
    seen = set(cfg.get("seen_defaults", have))
    added = []
    for drow in defaults.get("rows", []):
        row = next((r for r in cfg["rows"] if r.get("title") == drow["title"]), None)
        if row is None:
            row = {"title": drow["title"], "tiles": []}
            cfg["rows"].insert(max(0, len(cfg["rows"]) - 1), row)   # before System
        ids = [t["id"] for t in drow["tiles"]]
        for t in drow["tiles"]:
            if t["id"] in seen or t["id"] in have:
                continue
            prev = ids[:ids.index(t["id"])]
            pos = max([i + 1 for i, x in enumerate(row["tiles"]) if x["id"] in prev], default=len(row["tiles"]))
            row["tiles"].insert(pos, dict(t))
            added.append(t["name"])
    cfg["seen_defaults"] = sorted(seen | have | {t["id"] for r in defaults.get("rows", []) for t in r["tiles"]})
    if added or filled or "seen_defaults" not in json.loads(cfg_path.read_text(encoding="utf-8")):
        cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    if added:
        print("  added new apps:", ", ".join(added))
    return cfg


# ============================================================ web app
def make_app(cfg_path, token, phone_url, inp, ctl, dry):
    WARN_SECS = 5 * 60
    state = {"timer_end": None, "timer_kind": None, "tasks": [], "reminder": None, "warned": False, "phones": 0}
    hub_sockets, phone_sockets = set(), set()

    def load_cfg():
        return json.loads(Path(cfg_path).read_text(encoding="utf-8"))

    def save_cfg(cfg):
        tmp = Path(cfg_path).with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, cfg_path)

    def tiles():
        return {t["id"]: t for row in load_cfg().get("rows", []) for t in row.get("tiles", [])}

    def is_local(req):
        return req.remote in ("127.0.0.1", "::1")

    def allowed(req):
        return is_local(req) or req.query.get("t") == token

    def status():
        end = state["timer_end"]
        left = max(0, int(end - time.time())) if end else 0
        return {"t": "status", "phones": state["phones"], "timer_left": left,
                "timer_kind": state["timer_kind"] if end else None, "warning": bool(end and state["warned"])}

    async def broadcast(msg, phones=False):
        for group in ((hub_sockets, phone_sockets) if phones else (hub_sockets,)):
            for ws in list(group):
                try:
                    await ws.send_json(msg)
                except Exception:
                    group.discard(ws)

    def close_reminder():
        p = state["reminder"]
        if p and p.poll() is None:
            p.terminate()
        state["reminder"] = None

    def show_reminder():
        """Always-on-top countdown window, so the warning shows over Netflix, Steam or anything else."""
        if dry or not IS_WIN:
            print("  [timer] 5-minute warning")
            return
        close_reminder()
        state["reminder"] = subprocess.Popen(
            [pythonw(), str(HERE / "reminder.pyw"), str(PORT_HOLDER["port"]), str(state["timer_end"]), state["timer_kind"]],
            cwd=HERE, creationflags=0x00000008)

    def cancel_tasks():
        for t in state["tasks"]:
            if not t.done():
                t.cancel()
        state["tasks"] = []

    def schedule():
        cancel_tasks()
        end = state["timer_end"]

        async def warn():
            await asyncio.sleep(max(0, end - WARN_SECS - time.time()))
            state["warned"] = True
            show_reminder()
            await broadcast(status(), phones=True)
            await broadcast({"t": "warn"}, phones=True)

        async def fire():
            await asyncio.sleep(max(0, end - time.time()))
            kind = state["timer_kind"]
            state["timer_end"], state["timer_kind"], state["warned"] = None, None, False
            close_reminder()
            await broadcast(status(), phones=True)
            print(f"  timer finished: {kind}")
            (shutdown_pc if kind == "shutdown" else sleep_pc)(dry)

        state["tasks"] = [asyncio.create_task(warn()), asyncio.create_task(fire())]

    async def set_timer(kind, mins):
        cancel_tasks()
        close_reminder()
        state["warned"] = False
        if mins and kind in ("shutdown", "sleep"):
            state["timer_end"], state["timer_kind"] = time.time() + mins * 60, kind
            schedule()
            print(f"  timer: {kind} in {mins} min")
        else:
            state["timer_end"], state["timer_kind"] = None, None
            print("  timer off")
        await broadcast(status(), phones=True)

    async def extend(mins):
        if not state["timer_end"]:
            return
        state["timer_end"] = max(state["timer_end"], time.time()) + mins * 60
        state["warned"] = False
        close_reminder()
        schedule()
        print(f"  timer extended by {mins} min")
        await broadcast(status(), phones=True)

    async def launch(tile_id):
        t = tiles().get(tile_id)
        if not t:
            return {"ok": False, "error": "unknown tile"}
        side = t.get("browser")
        if t.get("url") and side and side != ctl.name and find_exact(side):
            ctl.open_side(side, find_exact(side), t["url"])
        elif t.get("url"):
            try:
                await ctl.open_url(t["url"], tv=bool(t.get("tv")))
            except Exception as e:
                print("  (browser control failed:", e, ")")
                return {"ok": False, "fallback": t["url"]}
        elif t.get("app"):
            open_native(t["app"], t.get("args"))
            ctl.mode = "app"
        return {"ok": True}

    async def action(name, d=None):
        d = d or {}
        if name == "home":
            await ctl.home()
        elif name == "menu":                      # phone's Menu button -> hub settings
            if ctl.mode != "hub":
                state["pending_menu"] = True       # hub page reloads; deliver when it reconnects
                await ctl.home()
            else:
                await broadcast({"t": "menu"})
        elif name == "exit":
            await ctl.close()
        elif name == "quit":                      # stop everything: hub window and this server
            await ctl.close()
            asyncio.get_running_loop().call_later(0.5, os._exit, 0)
        elif name == "sleep":
            await set_timer(None, 0)
            sleep_pc(dry)
        elif name == "shutdown":
            await set_timer(None, 0)
            shutdown_pc(dry)
        elif name == "timer":
            await set_timer(d.get("kind"), clamp(d.get("min", 0), 0, 600))
        elif name == "extend":
            await extend(clamp(d.get("min", 15), 1, 240))
        elif name == "sleep_in":                  # older phone pages
            await set_timer("sleep", clamp(d.get("min", 0), 0, 600))
        elif name == "lock":
            lock_pc(inp, dry)
        elif name == "back":
            if ctl.mode in ("tv", "app"):
                inp.press(["esc"])
            else:
                await ctl.back()

    # ---- pages
    async def hub_page(req):
        if not is_local(req):
            raise web.HTTPForbidden(text="The hub only opens on the PC itself.")
        return web.FileResponse(HERE / "hub.html", headers={"Cache-Control": "no-store"})

    async def remote_page(req):
        if not allowed(req):
            raise web.HTTPForbidden(text="Wrong or missing token. Scan the QR code again.")
        return web.FileResponse(HERE / "remote.html", headers={"Cache-Control": "no-store"})

    async def manifest(req):
        if not allowed(req):
            raise web.HTTPForbidden()
        return web.json_response({
            "name": "Couch Remote", "short_name": "Couch Remote",
            "start_url": f"/remote?t={token}", "display": "standalone",
            "background_color": "#0b0c10", "theme_color": "#0b0c10",
            "icons": [{"src": "/icons/app/couch-hub-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/icons/app/couch-hub-512.png", "sizes": "512x512", "type": "image/png"}]},
            content_type="application/manifest+json")

    async def root(req):
        raise web.HTTPFound("/hub" if is_local(req) else f"/remote?t={req.query.get('t', '')}")

    # ---- api (state-changing calls are JSON-only, so other websites can't trigger them)
    async def api_config(req):
        if not allowed(req):
            raise web.HTTPForbidden()
        cfg = load_cfg()
        out = {"theme": cfg.get("theme", "index"), "accent": cfg.get("accent", "#7dd3fc"),
               "rows": cfg.get("rows", []), "browser": ctl.name,
               "browsers": {b: bool(find_exact(b)) for b in BROWSERS},
               "autostart": IS_WIN and autostart_lnk().exists(), "windows": IS_WIN}
        if is_local(req):
            out["phone_url"] = phone_url
        return web.json_response(out)

    async def api_save(req):
        if not is_local(req) or req.content_type != "application/json":
            raise web.HTTPForbidden()
        d = await req.json()
        cfg = load_cfg()
        if d.get("theme") in ("index", "spotlight"):
            cfg["theme"] = d["theme"]
        if "autostart" in d:
            try:
                set_autostart(bool(d["autostart"]))
            except Exception as e:
                return web.json_response({"ok": False, "error": str(e)})
        switch_to = None
        if d.get("browser") in BROWSERS and d["browser"] != ctl.name:
            exe = find_exact(d["browser"])
            if not exe:
                return web.json_response({"ok": False, "error": "not installed"})
            cfg["browser"] = d["browser"]
            switch_to = (d["browser"], exe)
        if isinstance(d.get("rows"), list):
            old = tiles()
            rows = []
            for r in d["rows"]:
                ts = []
                for t in r.get("tiles", []):
                    base = old.get(t.get("id"), {})
                    if base:
                        new = dict(base)
                        new["hidden"] = bool(t.get("hidden"))
                        if not new["hidden"]:
                            new.pop("hidden")
                    elif t.get("url", "").startswith(("http://", "https://")) and t.get("name"):
                        new = {"id": str(t["id"])[:40], "name": str(t["name"])[:40], "url": t["url"],
                               "color": t.get("color", "#2a2b31"), "domain": t.get("domain", ""),
                               "blurb": str(t.get("blurb", ""))[:120]}
                    else:
                        continue
                    ts.append(new)
                rows.append({"title": str(r.get("title", ""))[:30], "tiles": ts})
            cfg["rows"] = rows
        save_cfg(cfg)
        if switch_to:   # reply first: the page asking is about to be closed
            async def later():
                await asyncio.sleep(0.4)
                await ctl.switch(*switch_to)
            asyncio.create_task(later())
        else:
            await broadcast({"t": "config"})
        return web.json_response({"ok": True})

    async def api_post(req):
        if not is_local(req) or req.content_type != "application/json":
            raise web.HTTPForbidden()
        d = await req.json()
        if req.path == "/api/launch":
            return web.json_response(await launch(d.get("id")))
        await action(d.get("action"), d)
        return web.json_response({"ok": True})

    async def api_diag(req):
        if not is_local(req) or req.content_type != "application/json":
            raise web.HTTPForbidden()
        d = await req.json()
        vid = str(d.get("play", ""))
        KEYS = {"Enter": 13, "Escape": 27, "ArrowUp": 38, "ArrowDown": 40, "ArrowLeft": 37, "ArrowRight": 39}
        if d.get("key") in KEYS:
            k, code = d["key"], KEYS[d["key"]]
            for typ in ("rawKeyDown", "keyUp"):
                await ctl.call("Input.dispatchKeyEvent", {"type": typ, "key": k, "code": k,
                                                          "windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code})
            return web.json_response({"ok": True})
        if isinstance(d.get("ua"), int) and 0 <= d["ua"] < len(TV_USER_AGENTS):   # try one TV identity
            ctl.tv_ua = TV_USER_AGENTS[d["ua"]]
            if ctl.tv:
                await ctl.call("Emulation.setUserAgentOverride", {"userAgent": ctl.tv_ua})
        if vid and vid.replace("-", "").replace("_", "").isalnum() and len(vid) <= 15:
            await ctl.open_url("about:blank", tv=False)
            await ctl.open_url(f"https://www.youtube.com/tv#/watch?v={vid}", tv=True)
            return web.json_response({"ok": True})
        return web.json_response(await ctl.diag())

    async def api_qr(req):
        if not is_local(req):
            raise web.HTTPForbidden()
        import qrcode
        import qrcode.image.svg
        img = qrcode.make(phone_url, image_factory=qrcode.image.svg.SvgPathImage, border=2)
        return web.Response(body=img.to_string(), content_type="image/svg+xml")

    # ---- hub websocket (server -> launcher: phone status, sleep timer, menu)
    async def hub_ws(req):
        if not is_local(req):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(req)
        hub_sockets.add(ws)
        await ws.send_json(status())
        if state.pop("pending_menu", False):
            await ws.send_json({"t": "menu"})
        async for _ in ws:
            pass
        hub_sockets.discard(ws)
        return ws

    # ---- phone websocket
    async def ws_handler(req):
        if not allowed(req):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(req)
        state["phones"] += 1
        phone_sockets.add(ws)
        print(f"  phone connected ({req.remote})")
        await broadcast(status(), phones=True)
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    d = json.loads(msg.data)
                    t = d.get("t")
                    if t == "move":
                        inp.move(clamp(d["dx"], -500, 500), clamp(d["dy"], -500, 500))
                    elif t == "click":
                        inp.click(d.get("b", "left"), clamp(d.get("n", 1), 1, 3))
                    elif t == "scroll":
                        inp.scroll(clamp(d.get("dx", 0), -50, 50), clamp(d.get("dy", 0), -50, 50))
                    elif t == "keys":
                        inp.press([str(k) for k in d["keys"]][:4])
                    elif t == "type":
                        inp.type(str(d["s"])[:500])
                    elif t == "launch":
                        await launch(str(d.get("id")))
                    elif t == "action" and d.get("a") in ("home", "back", "menu", "exit", "sleep", "shutdown", "lock"):
                        await action(d["a"])
                    elif t == "timer":
                        await set_timer(d.get("kind"), clamp(d.get("min", 0), 0, 600))
                    elif t == "extend":
                        await extend(clamp(d.get("min", 15), 1, 240))
                    elif t == "sleep_in":
                        await set_timer("sleep", clamp(d.get("min", 0), 0, 600))
                except Exception as e:
                    print("  bad message:", msg.data[:100], e)
        finally:
            state["phones"] -= 1
            phone_sockets.discard(ws)
            print("  phone disconnected")
            await broadcast(status())
        return ws

    app = web.Application()
    app.router.add_get("/", root)
    app.router.add_get("/hub", hub_page)
    app.router.add_get("/remote", remote_page)
    app.router.add_get("/manifest.webmanifest", manifest)
    app.router.add_get("/api/config", api_config)
    app.router.add_post("/api/config", api_save)
    app.router.add_post("/api/launch", api_post)
    app.router.add_post("/api/action", api_post)
    app.router.add_get("/api/qr.svg", api_qr)
    app.router.add_post("/api/diag", api_diag)
    app.router.add_get("/hubws", hub_ws)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/icons", HERE / "icons")
    return app


# ============================================================ main
async def amain(args):
    PORT_HOLDER["port"] = args.port

    def quiet(loop, context):
        if isinstance(context.get("exception"), (ConnectionResetError, ConnectionAbortedError)):
            return                                  # a phone/page went away mid-connection: harmless
        loop.default_exception_handler(context)
    asyncio.get_running_loop().set_exception_handler(quiet)
    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg = merge_new_defaults(cfg, cfg_path)
    token = load_token(args.new_token)
    phone_url = f"http://{lan_ip()}:{args.port}/remote?t={token}"
    hub_url = f"http://127.0.0.1:{args.port}/hub"

    if IS_WIN:
        profile_root = Path(os.environ.get("LOCALAPPDATA", HERE)) / "CouchHub"
    else:
        profile_root = Path.home() / ".couchhub"
    extra = os.environ.get("COUCH_BROWSER_ARGS", "").split()
    bname, bexe = find_browser(args.browser or cfg.get("browser", "brave"))
    ctl = BrowserCtl(bname, bexe, args.cdp_port, hub_url, profile_root, extra)
    saved = cfg.get("tv_user_agent")
    if saved:
        ctl.tv_uas = [saved] + [u for u in TV_USER_AGENTS if u != saved]
        ctl.tv_ua = saved

    def remember_tv_ua(ua):
        try:
            c2 = json.loads(cfg_path.read_text(encoding="utf-8"))
            if c2.get("tv_user_agent") != ua:
                c2["tv_user_agent"] = ua
                cfg_path.write_text(json.dumps(c2, indent=2, ensure_ascii=False), encoding="utf-8")
                print("  remembered working YouTube TV identity")
        except Exception as e:
            print("  couldn't save TV identity:", e)
    ctl.on_tv_ua = remember_tv_ua
    ctl.session = aiohttp.ClientSession()

    inp = DryInput() if args.dry_run else RealInput()
    runner = web.AppRunner(make_app(cfg_path, token, phone_url, inp, ctl, args.dry_run))
    await runner.setup()
    try:
        await web.TCPSite(runner, "0.0.0.0", args.port).start()
    except OSError:
        print(f"  Port {args.port} is busy: Couch Hub is probably already running.")
        return

    print("\n  Couch Hub is running")
    print(f"  Browser : {ctl.name or ''} {ctl.exe or 'NOT FOUND'}")
    print(f"  Phone   : {phone_url}")
    print("  Home    : Home key, from any app opened in the hub")
    try:
        import qrcode
        q = qrcode.QRCode(border=1)
        q.add_data(phone_url)
        q.print_ascii(invert=True)
    except Exception:
        pass
    print("  Close this window to stop.\n")

    def should_capture():
        if ctl.mode == "app":                      # something like Steam was opened from the hub
            return True
        return ctl.mode != "hub" and ctl.pid is not None and foreground_pid() == ctl.pid
    start_home_hotkey(asyncio.get_running_loop(), ctl.home, should_capture)
    if not args.no_browser:
        try:
            await ctl.connect()
            await ctl._raise(False)          # make sure it's true fullscreen, above the taskbar
        except Exception as e:
            print(f"  Couldn't open the browser ({e}). Open {hub_url} yourself.")
    await asyncio.Event().wait()


def main():
    if sys.stdout is None:   # started with pythonw (no console): log to a file instead
        log = open(HERE / "couch_hub.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    ap = argparse.ArgumentParser(description="Couch Hub")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--cdp-port", type=int, default=9333)
    ap.add_argument("--config", default=str(HERE / "apps.json"))
    ap.add_argument("--browser", help="brave, edge, chrome, or a path to the browser .exe")
    ap.add_argument("--no-browser", action="store_true", help="phone remote only, don't open the hub")
    ap.add_argument("--dry-run", action="store_true", help="print inputs instead of pressing keys")
    ap.add_argument("--new-token", action="store_true", help="make a new phone link")
    ap.add_argument("--install", action="store_true", help="create Start menu and desktop shortcuts, then exit")
    args = ap.parse_args()
    if args.install:
        install_shortcuts()
        return
    try:
        asyncio.run(amain(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
