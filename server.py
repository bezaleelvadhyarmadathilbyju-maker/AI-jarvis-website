import os, re, json, subprocess, threading, webbrowser, difflib, urllib.request
from urllib.parse import quote

from flask import Flask, request, jsonify, Response, send_from_directory
import ollama
import pyautogui
import pygetwindow as gw

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

MODEL = "llama3.2:3b"
SYSTEM = {
    "role": "system",
    "content": (
        "You are Nexo, a calm, witty assistant. "
        "Begin every reply with exactly one mood tag: "
        "[calm], [happy], [excited], [serious], [alert] or [playful]. "
        "Then answer in 1-3 short spoken sentences. "
        "No markdown, lists or emojis. "
        "Never claim to have opened an application or website unless "
        "a command has actually performed that action."
    ),
}

app = Flask(__name__)
HERE = os.path.dirname(os.path.abspath(__file__))
history, history_lock = [], threading.Lock()
last_results = []   # video links from the last YouTube search
START_APPS = []     # (name, AppID) of every app in the Start menu

SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "outlook web": "https://outlook.office.com/mail/",
}
SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query=%s",
    "google": "https://www.google.com/search?q=%s",
    "bing": "https://www.bing.com/search?q=%s",
    "amazon": "https://www.amazon.com.au/s?k=%s",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=%s",
    "github": "https://github.com/search?q=%s",
    "reddit": "https://www.reddit.com/search/?q=%s",
    "spotify": "https://open.spotify.com/search/%s",
}
APPS = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "paint": "mspaint.exe",
    "chrome": "chrome.exe", "edge": "msedge.exe", "spotify": "spotify.exe",
    "word": "winword.exe", "excel": "excel.exe", "file explorer": "explorer.exe",
    "task manager": "taskmgr.exe", "terminal": "wt.exe",
    "command prompt": "cmd.exe", "powershell": "powershell.exe",
}
HOTKEYS = {
    "new tab": ("ctrl", "t"), "close tab": ("ctrl", "w"), "next tab": ("ctrl", "tab"),
    "previous tab": ("ctrl", "shift", "tab"), "show desktop": ("win", "d"),
    "switch window": ("alt", "tab"), "minimize": ("win", "down"),
    "refresh": ("f5",), "full screen": ("f11",),
}
KEYS = {"volume up": "volumeup", "volume down": "volumedown", "mute": "volumemute"}
ORD = {"first": 0, "1st": 0, "top": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2,
       "fourth": 3, "4th": 3, "fifth": 4, "5th": 4}


def has(phrase, text):
    return re.search(r"\b" + re.escape(phrase) + r"\b", text) is not None


def load_start_apps():
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=0x08000000).stdout
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        START_APPS[:] = [(d["Name"].lower(), d["AppID"]) for d in data
                         if d.get("Name") and d.get("AppID")]
        print("Found", len(START_APPS), "apps in the Start menu")
    except Exception as error:
        print("App list error:", error)


def find_app(target):
    for n, a in START_APPS:
        if n == target:
            return n, a
    hits = sorted((len(n), n, a) for n, a in START_APPS if target in n)
    if hits:
        return hits[0][1], hits[0][2]
    close = difflib.get_close_matches(target, [n for n, _ in START_APPS], 1, .75)
    if close:
        return next((n, a) for n, a in START_APPS if n == close[0])
    return None


def launch_app(target):
    if target in APPS:
        try:
            os.startfile(APPS[target])
            return target
        except Exception:
            pass
    hit = find_app(target)
    if hit:
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + hit[1]])
        return hit[0]
    return None


def as_url(target):
    t = target.replace(" dot ", ".").replace(" ", "") if " dot " in target else target
    if re.match(r"^(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?$", t):
        return t if t.startswith("http") else "https://" + t
    return None


def open_site(name):
    if name in SITES:
        webbrowser.open(SITES[name])
    else:
        webbrowser.open(as_url(name) or "https://duckduckgo.com/?q=%5C" + quote(name))


def youtube_urls(query, n=5):
    urls = []
    if yt_dlp:
        try:
            opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info("ytsearch%d:%s" % (n, query), download=False)
            urls = ["https://www.youtube.com/watch?v=" + e["id"]
                    for e in info.get("entries", []) if e.get("id")]
        except Exception as error:
            print("yt_dlp error:", error)
    if not urls:
        try:
            req = urllib.request.Request(
                "https://www.youtube.com/results?hl=en&search_query=" + quote(query),
                headers={"User-Agent": "Mozilla/5.0"})
            html = urllib.request.urlopen(req, timeout=10).read().decode("utf-8", "replace")
            for v in re.findall(r'"videoId":"([\w-]{11})"', html):
                u = "https://www.youtube.com/watch?v=" + v
                if u not in urls:
                    urls.append(u)
        except Exception as error:
            print("YouTube fetch error:", error)
    return urls[:n]


def play_youtube(query):
    urls = youtube_urls(query)
    if not urls:
        webbrowser.open(SEARCH_URLS["youtube"] % quote(query))
        return "[alert] I couldn't pick a video, so I opened the YouTube results for " + query + "."
    last_results[:] = urls
    webbrowser.open(urls[0])
    return "[happy] Playing " + query + " on YouTube."


def search_youtube(query):
    last_results[:] = youtube_urls(query)
    webbrowser.open(SEARCH_URLS["youtube"] % quote(query))
    return "[happy] Here are the YouTube results for " + query + ". Say play the first video, or tell me the name."


try:
    import agent
except Exception as error:
    print("Research agent not loaded:", error)
    agent = None


def local_command(text):
    t = text.lower().strip().rstrip(".!?")
    t = re.sub(r"^(?:hey |ok |okay )?(?:jarvis|nexo)[, ]+", "", t)
    if agent:
        r = agent.handle(t, local_command)
        if r:
            return r

    # 1. "play the first video" / "play number 2"
    m = re.match(r"^(?:please )?(?:play|open|watch)(?: the| number)?\s+(\w+)"
                 r"(?: one| video| result| link)?$", t)
    if m and (m.group(1) in ORD or m.group(1).isdigit()):
        g = m.group(1)
        i = ORD[g] if g in ORD else int(g) - 1
        if not last_results:
            return "[alert] Ask me to search YouTube first."
        if 0 <= i < len(last_results):
            webbrowser.open(last_results[i])
            return "[happy] Playing result number %d." % (i + 1)
        return "[alert] I only found %d results." % len(last_results)

    # 2. "search amazing grace on youtube"
    m = (re.match(r"^(?:please )?(?:search|look up|find)(?: for)?\s+(.+?)\s+(?:on|in) youtube$", t)
         or re.match(r"^(?:please )?(?:search|look up|find)\s+youtube\s+for\s+(.+)$", t))
    if m:
        return search_youtube(m.group(1).strip())

    # 3. "play this is amazing grace by phil wickham official"
    m = re.match(r"^(?:please )?(?:play|watch)\s+(.+?)(?:\s+on youtube)?$", t)
    if m and m.group(1) not in ("youtube", "something", "music"):
        return play_youtube(m.group(1).strip())

    # 4. Keyboard shortcuts, volume, screenshot
    for phrase, keys in HOTKEYS.items():
        if has(phrase, t):
            pyautogui.hotkey(*keys)
            return "[happy] Done, " + phrase + "."
    for phrase, key in KEYS.items():
        if has(phrase, t):
            for _ in range(1 if phrase == "mute" else 5):
                pyautogui.press(key)
            return "[happy] Okay, " + phrase + "."
    if has("screenshot", t):
        path = os.path.join(os.path.expanduser("~"), "Desktop", "jarvis_screenshot.png")
        pyautogui.screenshot(path)
        return "[happy] Screenshot saved to your desktop."

    # 5. "search pizza on amazon" (any site)
    m = re.match(r"^(?:please )?(?:search|look up|find)(?: for)?\s+(.+?)\s+(?:on|in|at)\s+"
                 r"(\S+)$", t)
    if m:
        q, site = m.group(1).strip(), m.group(2).strip()
        if site in SEARCH_URLS:
            webbrowser.open(SEARCH_URLS[site] % quote(q))
        else:
            webbrowser.open(SEARCH_URLS["google"] % quote(q + " " + site))
        return "[happy] Searching " + site + " for " + q + "."

    # 6. "go to ..." any website
    m = re.match(r"^(?:please )?(?:go to|visit|browse to|open the website|open website)\s+(.+)$", t)
    if m:
        open_site(m.group(1).strip())
        return "[happy] Opening " + m.group(1).strip() + "."

    # 7. "open ..." any app or site
    m = re.match(r"^(?:please )?(?:open|launch)\s+(?:up\s+)?(?:my\s+)?(.+)$", t)
    if m:
        target = m.group(1).strip()
        if target in SITES or as_url(target):
            open_site(target)
            return "[happy] Opening " + target + "."
        name = launch_app(target)
        if name:
            return "[happy] Opening " + name + "."
        open_site(target)
        return "[happy] I couldn't find an app called " + target + ", so I'm opening the website."

    # 8. Plain Google search
    m = re.match(r"^(?:please )?(?:search|google)(?: for)?\s+(.+)$", t)
    if m:
        webbrowser.open(SEARCH_URLS["google"] % quote(m.group(1).strip()))
        return "[happy] Searching Google for " + m.group(1).strip() + "."
    return None


@app.get("/")
def home():
    return send_from_directory(HERE, "index.html")


@app.post("/chat")
def chat():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text", "")).strip()
    if not text:
        return Response("[alert] I didn't hear anything.", mimetype="text/plain")

    def stream():
        try:
            reply = local_command(text)
        except Exception as error:
            print("Command error:", error)
            yield "[alert] That command didn't work."
            return
        if reply:
            yield reply
            return
        with history_lock:
            history.append({"role": "user", "content": text})
            messages = [SYSTEM] + history[-8:]
        output = ""
        try:
            for chunk in ollama.chat(model=MODEL, messages=messages, stream=True,
                                     keep_alive="30m", options={"num_predict": 100, "num_ctx": 2048}):
                piece = chunk["message"]["content"]
                output += piece
                yield piece
            with history_lock:
                history.append({"role": "assistant", "content": output})
        except Exception as error:
            print("Ollama error:", error)
            with history_lock:
                if history and history[-1]["role"] == "user":
                    history.pop()
            yield "[alert] I can't reach Ollama. Please make sure it is running."

    return Response(stream(), mimetype="text/plain")


@app.get("/windows")
def windows():
    try:
        titles = []
        for w in gw.getAllWindows():
            title = w.title.strip()
            if title and title != "Program Manager" and w.width > 0 and title not in titles:
                titles.append(title)
        active = gw.getActiveWindow()
        return jsonify(windows=titles[:12], active=active.title if active else "")
    except Exception as error:
        print("Window error:", error)
        return jsonify(windows=[], active="")


try:
    import explain
    explain.register(app, MODEL)
except Exception as error:
    print("Explain module not loaded:", error)


if __name__ == "__main__":
    threading.Thread(target=load_start_apps, daemon=True).start()
    try:
        threading.Thread(target=lambda: ollama.generate(model=MODEL, prompt="", keep_alive="30m"), daemon=True).start()
    except Exception as error:
        print("Ollama warmup:", error)
    print("Jarvis is ready at http://localhost:5000")
    app.run(host="127.0.0.1", port=5000, threaded=True)
