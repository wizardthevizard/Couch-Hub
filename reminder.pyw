"""Couch Hub timer reminder: an always-on-top countdown shown 5 minutes before the PC shuts down or sleeps.

Started by couch_hub.py:  reminder.pyw <port> <end-epoch-seconds> <shutdown|sleep>
Keys: Left/Right to choose, Enter to press, Esc to hide (the timer keeps running).
"""
import sys
import time
import tkinter as tk
import urllib.request

PORT, END, KIND = int(sys.argv[1]), float(sys.argv[2]), sys.argv[3]
VERB = "Shutting down" if KIND == "shutdown" else "Going to sleep"

BG, CARD, INK, INK2, ACC, BTN = "#0b0c10", "#15161b", "#f2efe9", "#b4b1ab", "#7dd3fc", "#24252b"


def post(body):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/action", data=body.encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5).read()
    except Exception:
        pass


root = tk.Tk()
root.title("Couch Hub timer")
root.overrideredirect(True)
root.attributes("-topmost", True)
root.configure(bg=ACC)                       # 2px accent edge around the card
W, H = 600, 280
sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
root.geometry(f"{W}x{H}+{(sw - W) // 2}+{(sh - H) // 2}")

card = tk.Frame(root, bg=CARD, padx=40, pady=32)
card.pack(fill="both", expand=True, padx=2, pady=2)

over = tk.Label(card, text="COUCH HUB  ·  TIMER", bg=CARD, fg=ACC, font=("Segoe UI Semibold", 10))
over.pack(anchor="w")
title = tk.Label(card, text="", bg=CARD, fg=INK, font=("Segoe UI Semibold", 30))
title.pack(anchor="w", pady=(8, 0))
sub = tk.Label(card, text="Still watching? Add more time.", bg=CARD, fg=INK2, font=("Segoe UI", 13))
sub.pack(anchor="w", pady=(4, 24))

row = tk.Frame(card, bg=CARD)
row.pack(anchor="w")


def make_btn(text, primary, cmd):
    b = tk.Label(row, text=text, bg=ACC if primary else BTN, fg=BG if primary else INK,
                 font=("Segoe UI Semibold", 13), padx=28, pady=12, cursor="hand2")
    b.cmd, b.primary = cmd, primary
    b.bind("<Button-1>", lambda e: cmd())
    b.pack(side="left", padx=(0, 12))
    return b


PREV = {"hwnd": None}   # the window you were watching, so focus goes back to it


def close():
    try:
        import ctypes
        if PREV["hwnd"]:
            ctypes.windll.user32.SetForegroundWindow(PREV["hwnd"])
    except Exception:
        pass
    root.destroy()


def add15():
    post('{"action":"extend","min":15}')
    close()


def cancel():
    post('{"action":"timer","min":0}')
    close()


buttons = [make_btn("Add 15 minutes", True, add15), make_btn("Cancel timer", False, cancel)]
focus = {"i": 0}


def paint():
    for i, b in enumerate(buttons):
        on = i == focus["i"]
        b.configure(highlightthickness=3 if on else 0, highlightbackground=INK, highlightcolor=INK)


def move(d):
    focus["i"] = (focus["i"] + d) % len(buttons)
    paint()


root.bind("<Left>", lambda e: move(-1))
root.bind("<Right>", lambda e: move(1))
root.bind("<Tab>", lambda e: move(1))
root.bind("<Return>", lambda e: buttons[focus["i"]].cmd())
root.bind("<space>", lambda e: buttons[focus["i"]].cmd())
root.bind("<Escape>", lambda e: close())
paint()


def tick():
    left = max(0, int(END - time.time()))
    title.configure(text=f"{VERB} in {left // 60}:{left % 60:02d}")
    if left <= 0:
        close()
        return
    root.after(500, tick)


def grab_focus():
    """Pull keyboard focus from a fullscreen video so Enter works straight away."""
    try:
        import ctypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        fg = user32.GetForegroundWindow()
        PREV["hwnd"] = fg
        t1, t2 = user32.GetWindowThreadProcessId(fg, None), kernel32.GetCurrentThreadId()
        user32.AttachThreadInput(t1, t2, True)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.AttachThreadInput(t1, t2, False)
        import winsound
        winsound.MessageBeep(0x30)
    except Exception:
        pass
    root.focus_force()


tick()
root.after(100, grab_focus)
root.mainloop()
