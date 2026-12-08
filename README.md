# Couch Hub

A fullscreen "TV mode" launcher for a Windows PC, in the spirit of Steam Big Picture.
YouTube, Netflix, Prime Video, JioHotstar, Spotify, Steam and anything else you add,
controlled from the bed with:

- **Keyboard & mouse**: arrows to move, Enter to open
- **An air-mouse remote** (2.4 GHz with a USB receiver, e.g. G20S Pro): D-pad = arrows, OK = Enter
- **An Xbox / PlayStation controller**: D-pad or stick, A to open, B for back, Start for settings
- **Your phone**: a web remote with D-pad, volume, media keys, touchpad, typing and an app list

Two looks, switchable in Settings:

| Index | Spotlight |
|---|---|
| Giant scrolling list with a side panel | Big feature area with a row of brand-coloured tiles |

## Setup

1. Install Python 3.10+ from python.org and tick **Add Python to PATH**.
2. Download or clone this folder somewhere it can stay (e.g. `Documents\Couch-Hub`).
3. Double-click **install.bat** once. It installs the packages, adds **Couch Hub** to the Start menu and the desktop (with its icon), and opens the hub.
4. If Windows Firewall asks, allow **Private networks**, and make sure your Wi-Fi is set to Private.
5. Sign in to Netflix, Prime and the rest once inside the hub.
   It uses its own browser profile, so the logins stay separate from your normal browser.
6. For the phone remote, open **Settings → Phone remote** and scan the QR code.
   In Chrome on the phone, use ⋮ → **Add to Home screen**: it installs as "Couch Remote" with the Couch Hub icon.

## Opening it every day

- Press **Win**, type **couch**, Enter. Or double-click **Couch Hub** on the desktop.
- It runs quietly in the background with no console window. Opening it again just brings the hub back.
- **Settings → Sleep & power → Start with Windows** keeps it running from login, so the phone remote can open the hub any time (it doesn't cover your screen at login).
- **Close hub** closes the window but keeps Couch Hub ready; **Quit Couch Hub** stops it completely.
- `start.bat` still runs it with a console window, which is handy if something goes wrong. Quiet runs log to `couch_hub.log`.

**Browser.** The hub runs in **Brave** by default, so Brave Shields block ads and trackers on every site.
Switch in **Settings → Browser**:
- **Brave**: blocks ads; Netflix and Prime usually stream at up to 720p.
- **Edge**: sharpest Netflix and Prime on Windows (1080p and higher); no ad blocking.
- **Chrome**: no ad blocking.

The first time Netflix or Prime plays in Brave, Brave asks to enable Widevine (the video protection those services need). Click **Enable**.

## Controls

Four keys, that's it:

| Key | What it does |
|---|---|
| **Arrows** | Move |
| **Enter** | Open |
| **Esc** | Back (closes Settings) |
| **Home** | Back to the hub from any app you opened in it |

Home only does this while the hub (or an app opened from it) is in front, so it still works normally everywhere else.
The mouse works too: point and click, drag the ≡ handles in Settings to reorder.
A remote's D-pad, OK and Home buttons, a game controller, and the phone remote all map to the same four.

## Settings

- **Look & apps**: switch between Index and Spotlight; reorder apps by dragging the three-line handle (or OK, then ↑ ↓, then OK); add any website.
- **Phone remote**: QR code and link.
- **Sleep & power**: sleep timer, sleep now, lock, exit the hub.

Everything is saved to `apps.json`, which you can also edit by hand.

## Notes

- YouTube opens in its TV interface, so a remote's arrows and OK work everywhere in it.
  If YouTube ever stops showing the TV interface, change `tv_user_agent` in `apps.json`, or remove `"tv": true` from the YouTube tile.
- Netflix and Prime aren't built for arrow keys, so use the phone touchpad or an air mouse's pointer to pick titles.
- The phone link contains a secret key. Run `start.bat --new-token` to make a new one.
  Use it on your home Wi-Fi only.

## Credits

The app logos in `icons/` come from [homarr-labs/dashboard-icons](https://github.com/homarr-labs/dashboard-icons) (Apache-2.0).
They are trademarks of their owners.
Apps without a bundled icon show the icon from their own website.
