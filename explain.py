import re, json, urllib.parse, urllib.request
import ollama
from flask import request, jsonify

MODEL = "llama3.2:3b"
UA = {"User-Agent": "NexoAssistant/1.0 (personal project)"}


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=12).read().decode("utf-8", "replace")


def clean_q(q):
    q = re.sub(r"[^\w\s'-]", " ", q.lower())
    q = re.sub(r"^(?:please |can you |could you )*(?:what(?:'s| is| are| was| were)?|who(?:'s| is| was)?|why(?: is| are| do| does)?"
               r"|how(?: does| do| is| are| did)?|when(?: is| was| did)?|where(?: is| are)?|which|explain|tell me about|tell me"
               r"|describe|define)\s+", "", q)
    q = re.sub(r"^(?:an? |the )", "", q)
    return re.sub(r"\s+", " ", q).strip()


def wiki(q):
    s = json.loads(get("https://en.wikipedia.org/w/api.php?action=query&list=search&srlimit=1&format=json&srsearch="
                       + urllib.parse.quote(q)))
    hits = s.get("query", {}).get("search", [])
    if not hits:
        return None
    title = hits[0]["title"]
    d = json.loads(get("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_"))))
    if d.get("type") == "disambiguation":
        return None
    return {"title": d.get("title", title), "extract": d.get("extract", ""),
            "image": (d.get("thumbnail") or {}).get("source", "")}


def structure(q, w):
    ctx = w["extract"] if w and w["extract"] else "(no reference text)"
    prompt = ("Reference text: " + ctx + "\n\nQuestion: " + q + "\n\n"
              "Reply with JSON only, using the reference text for facts:\n"
              '{"steps": [], "cards": [{"title": "", "text": ""}, {"title": "", "text": ""}], "narration": ""}\n'
              "Rules: steps = 3 or 4 short labels (1-2 words each) in order if the topic is a process or a "
              "sequence of events, otherwise an empty list. cards = 2 interesting facts, title max 3 words, "
              "text max 10 words. narration = 2 short sentences that add detail, no greeting.")
    r = ollama.chat(model=MODEL, messages=[{"role": "user", "content": prompt}], format="json",
                    options={"num_predict": 260, "num_ctx": 2048, "temperature": 0.3})
    return json.loads(r["message"]["content"])


def register(app, model):
    global MODEL
    MODEL = model

    @app.post("/explain")
    def explain():
        q = str((request.get_json(silent=True) or {}).get("q", "")).strip()
        w = None
        try:
            w = wiki(clean_q(q))
        except Exception as error:
            print("Wikipedia error:", error)
        try:
            d = structure(q, w)
        except Exception as error:
            print("Explain error:", error)
            d = {}
        steps = [str(s)[:22] for s in d.get("steps", []) if isinstance(s, str)][:4]
        cards = [{"title": str(c.get("title", ""))[:28], "text": str(c.get("text", ""))[:90]}
                 for c in d.get("cards", []) if isinstance(c, dict)][:2]
        return jsonify(title=w["title"] if w else "", image=w["image"] if w else "",
                       steps=steps if len(steps) >= 3 else [], cards=cards,
                       narration=str(d.get("narration", ""))[:320])
