import os, re, json, time, html, threading, subprocess, webbrowser, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime
import ollama

MODEL = "llama3.2:3b"
UA = {"User-Agent": "Mozilla/5.0 (Jarvis research agent)"}
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10,
         "fifteen": 15, "twenty": 20, "thirty": 30, "sixty": 60}
SCIENCE = r"\b(ai|a\.i\.|artificial intelligence|machine learning|llm|robot\w*|quantum|physics|biology|science|research|neural)\b"
job = {}


def get(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")


def clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def google_news(q):
    url = ("https://news.google.com/rss/search?hl=en-AU&gl=AU&ceid=AU:en&q="
           + urllib.parse.quote(q + " when:2d"))
    out = []
    for it in ET.fromstring(get(url)).iter("item"):
        out.append({"title": clean(it.findtext("title")), "link": it.findtext("link") or "",
                    "source": clean(it.findtext("source")) or "News",
                    "date": it.findtext("pubDate") or "", "snippet": ""})
    return out[:15]


def hacker_news(q):
    url = "https://hn.algolia.com/api/v1/search_by_date?tags=story&hitsPerPage=15&query=" + urllib.parse.quote(q)
    out = []
    for h in json.loads(get(url)).get("hits", []):
        if h.get("title"):
            out.append({"title": h["title"],
                        "link": h.get("url") or "https://news.ycombinator.com/item?id=" + h["objectID"],
                        "source": "Hacker News", "date": h.get("created_at", ""), "snippet": ""})
    return out


def arxiv(q):
    if re.fullmatch(r"(ai|a\.i\.|artificial intelligence|machine learning)", q):
        search = "cat:cs.AI+OR+cat:cs.LG+OR+cat:cs.CL"
    else:
        search = "all:" + urllib.parse.quote(q)
    url = ("https://export.arxiv.org/api/query?sortBy=submittedDate&sortOrder=descending"
           "&max_results=15&search_query=" + search)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for e in ET.fromstring(get(url)).findall("a:entry", ns):
        out.append({"title": clean(e.findtext("a:title", "", ns)), "link": e.findtext("a:id", "", ns),
                    "source": "arXiv", "date": e.findtext("a:published", "", ns),
                    "snippet": clean(e.findtext("a:summary", "", ns))[:400]})
    return out


def say(text):
    ps = ("Add-Type -AssemblyName System.Speech;"
          "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak($env:JTEXT)")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       env={**os.environ, "JTEXT": text}, creationflags=0x08000000)
    except Exception:
        pass


def collect():
    topic = job["topic"]
    plan = [(google_news, topic + " news"), (google_news, topic + " breakthrough"),
            (google_news, "latest " + topic), (hacker_news, topic)]
    if re.search(SCIENCE, topic):
        plan.append((arxiv, topic))
    for fn, q in plan:
        try:
            for it in fn(q):
                key = it["link"] or it["title"]
                if key and key not in job["items"]:
                    it["found"] = datetime.now().strftime("%H:%M")
                    job["items"][key] = it
        except Exception as error:
            print("Research source error:", fn.__name__, error)
    job["rounds"] += 1
    with open(os.path.join(job["folder"], "raw_items.json"), "w", encoding="utf-8") as f:
        json.dump(list(job["items"].values()), f, indent=1)


def overview(items):
    lines = []
    for it in items[:30]:
        lines.append("- " + it["title"] + (" | " + it["snippet"][:150] if it["snippet"] else ""))
    prompt = ("Here are items collected about '" + job["topic"] + "'. Write 6 short bullet points "
              "summarising the main developments. Use only these items. Do not invent anything.\n"
              + "\n".join(lines))
    r = ollama.chat(model=MODEL, messages=[{"role": "user", "content": prompt}],
                    options={"num_predict": 400})
    return r["message"]["content"].strip()


def write_report():
    items = list(job["items"].values())
    esc = html.escape
    try:
        ov = overview(items) if items else "Nothing was found."
    except Exception as error:
        ov = "(The local AI could not write an overview: %s)" % error
    groups = {}
    for it in items:
        groups.setdefault(it["source"] if it["source"] in ("arXiv", "Hacker News") else "News", []).append(it)
    page = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>%s</title><style>"
            "body{font-family:Segoe UI,sans-serif;max-width:860px;margin:30px auto;padding:0 16px;"
            "background:#0b1620;color:#d6eaf5;line-height:1.5}a{color:#6ee7ff}h2{border-bottom:1px solid #17324a;"
            "padding-bottom:4px}li{margin:10px 0}small{color:#6f8ca0}</style></head><body>" % esc(job["topic"]),
            "<h1>%s</h1><p><small>Researched for %d minutes, finished %s. %d items found.</small></p>"
            % (esc(job["topic"].upper() if len(job["topic"]) <= 3 else job["topic"].title()), job["minutes"], datetime.now().strftime("%d %b %Y %H:%M"), len(items)),
            "<h2>Overview</h2><p><small>Written by the local AI from the items below. It can make mistakes.</small></p>"
            "<p>%s</p>" % esc(ov).replace("\n", "<br>")]
    for name in ("News", "arXiv", "Hacker News"):
        if name in groups:
            page.append("<h2>%s (%d)</h2><ul>" % (esc(name), len(groups[name])))
            for it in groups[name]:
                page.append("<li><a href='%s'>%s</a><br><small>%s | %s</small>%s</li>" % (
                    esc(it["link"], True), esc(it["title"]), esc(it["source"]), esc(it["date"]),
                    "<br>" + esc(it["snippet"]) if it["snippet"] else ""))
            page.append("</ul>")
    page.append("</body></html>")
    path = os.path.join(job["folder"], "report.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(page))
    return path


def run_job():
    end = job["start"] + job["minutes"] * 60
    interval = max(45, job["minutes"] * 60 / 5)
    try:
        while True:
            collect()
            remaining = end - time.time()
            if remaining <= 5 or job.get("stop"):
                break
            for _ in range(int(min(interval, remaining))):
                if job.get("stop"):
                    break
                time.sleep(1)
        job["status"] = "writing"
        job["report"] = write_report()
        job["status"] = "done"
        say("Your research on %s is ready. I found %d items." % (job["topic"], len(job["items"])))
    except Exception as error:
        job["status"] = "failed"
        print("Research job failed:", error)


def start_job(topic, minutes):
    if job.get("status") in ("running", "writing"):
        return "[alert] I'm still busy researching " + job["topic"] + ". Say stop the research first."
    base = os.path.join(os.path.expanduser("~"), "Desktop")
    if not os.path.isdir(base):
        base = os.path.expanduser("~")
    name = re.sub(r"[^\w -]", "", topic)[:40].strip() or "research"
    folder = os.path.join(base, "Jarvis Research", name + " " + datetime.now().strftime("%Y-%m-%d %H-%M"))
    os.makedirs(folder, exist_ok=True)
    job.clear()
    job.update(topic=topic, minutes=minutes, folder=folder, start=time.time(),
               items={}, rounds=0, status="running")
    threading.Thread(target=run_job, daemon=True).start()
    webbrowser.open("https://www.bing.com/news/search?q=" + urllib.parse.quote("latest " + topic))
    return ("[happy] Started. I'll research " + topic + " for " + str(minutes) +
            " minutes and save it in a folder on your desktop.")


def minutes_in(t):
    m = re.search(r"\b(?:(\d+)|(one|two|three|four|five|ten|fifteen|twenty|thirty|sixty))"
                  r"\s*-?\s*(?:min|mins|minute|minutes)\b", t)
    if not m:
        return None, t
    return (int(m.group(1)) if m.group(1) else WORDS[m.group(2)]), t[:m.start()]


def topic_from(before):
    m = re.search(r"\b(?:save|collect|gather|research|track|monitor|compile|store|put)\b(.*)$", before)
    rest = (m.group(1) if m else before).strip(" ,.")
    rest = re.sub(r"\b(?:within|in|for|over|during|after|the next)\s*$", "", rest).strip(" ,.")
    m2 = re.search(r".*\b(?:in|about|on|regarding)\s+(.+)$", rest)
    if m2:
        return m2.group(1).strip(" ,.")
    rest = re.sub(r"\b(?:the|latest|newest|new|stuff|all|everything|and|news)\b", " ", rest)
    return re.sub(r"\s+", " ", rest).strip(" ,.")


def handle(t, fn=None):
    parts = re.split(r",?\s+(?:and then|then|after that)\s+", t)
    if fn and len(parts) > 1:
        replies = [re.sub(r"^\[\w+\]\s*", "", r) for r in (fn(p) for p in parts) if r]
        return "[happy] " + " ".join(replies) if replies else None

    minutes, before = minutes_in(t)
    if minutes and re.search(r"\b(collect|gather|research|track|monitor|compile)\b|\bsave\b.*\b(folder|latest|new|news)\b", before):
        topic = topic_from(before)
        if topic:
            return start_job(topic, minutes)

    if re.match(r"^(?:please )?(?:stop|cancel)(?: the| my)? (?:research|job|task)$", t) and job:
        job["stop"] = True
        return "[happy] Okay, wrapping up the research now."

    if job and re.search(r"\b(?:how is|how's|status|progress|update)\b.*\b(?:research|job|task)\b"
                         r"|\b(?:research|job|task)\b.*\b(?:done|ready|finished|going)\b"
                         r"|\bis it (?:done|ready|finished)\b", t):
        n = len(job["items"])
        if job["status"] == "done":
            return "[happy] The research on %s is done. I found %d items. Say open the research." % (job["topic"], n)
        if job["status"] == "failed":
            return "[alert] The research on " + job["topic"] + " ran into a problem."
        left = max(0, int((job["start"] + job["minutes"] * 60 - time.time()) / 60) + 1)
        return "[calm] Still researching %s. I have %d items so far, about %d minutes left." % (job["topic"], n, left)

    if job and re.match(r"^(?:please )?(?:open|show)(?: me)?(?: the| my)? (?:research|report|results|research folder|folder)$", t):
        path = job.get("report") if job.get("status") == "done" else job["folder"]
        os.startfile(path if path and os.path.exists(path) else job["folder"])
        return "[happy] Opening your research."
    return None
