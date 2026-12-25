import os, json, math, queue, random, re, codecs, subprocess, threading, time, traceback, urllib.request, zipfile
import numpy as np, sounddevice as sd, tkinter as tk
from scipy.signal import lfilter
from vosk import Model as VoskModel, KaldiRecognizer, SetLogLevel
from faster_whisper import WhisperModel

URL = "http://localhost:5000/chat"
GREETING = "Yes?"
SUBTITLES = False
MOODS = {"calm": "#6ee7ff", "happy": "#7dffb2", "excited": "#ff7ad9",
         "serious": "#8aa4ff", "alert": "#ff5c5c", "playful": "#ffd166"}
BG = "#010203"
ui, audio = queue.Queue(), queue.Queue()
stt = None
tts = None

WAKE = [
    "hey nexo",
    "hey nexus",
    "hey neck so",
    "hey next so",
    "hey next oh",
    "hey necks oh",
    "hey necks so"
]
VOSK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vosk-model-small-en-us-0.15")
VOSK_URLS = ["https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
             "https://huggingface.co/grimso/vosk-models/resolve/main/vosk-model-small-en-us-0.15.zip"]

def get_vosk_model():
    if os.path.isdir(VOSK_DIR):
        return VOSK_DIR
    zpath = VOSK_DIR + ".zip"
    for url in VOSK_URLS:
        try:
            print("Downloading the wake word model (about 40 MB)...")
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as r, open(zpath, "wb") as out:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
            with zipfile.ZipFile(zpath) as z:
                z.extractall(os.path.dirname(VOSK_DIR))
            os.remove(zpath)
            return VOSK_DIR
        except Exception as e:
            print("Download failed:", e)
    raise RuntimeError("Could not download the wake word model")

def rms(f):
    return float(np.sqrt(np.mean(f.astype(np.float32) ** 2)))

def tts_start():
    global tts
    ps = ("Add-Type -AssemblyName System.Speech;"
          "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Rate = 1;"
          "while ($l = [Console]::In.ReadLine()) {"
          " try { $s.Speak($l) } catch {}; [Console]::Out.WriteLine('done') }")
    tts = subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, text=True, encoding="ascii",
                           creationflags=0x08000000)

def speak(text):
    text = " ".join(text.encode("ascii", "ignore").decode().split())
    if not text:
        return
    if tts is None or tts.poll() is not None:
        tts_start()
    tts.stdin.write(text + "\n"); tts.stdin.flush(); tts.stdout.readline()

def ask_and_speak(text):
    req = urllib.request.Request(URL, json.dumps({"text": text}).encode(),
                                 {"Content-Type": "application/json"})
    dec = codecs.getincrementaldecoder("utf-8")("replace")
    buf, tagged, first = "", False, True
    def say_it(s):
        nonlocal first
        if first:
            ui.put(("state", "speaking")); first = False
        speak(s)
    with urllib.request.urlopen(req, timeout=120) as r:
        while True:
            c = r.read1(256)
            if not c:
                break
            buf += dec.decode(c)
            if not tagged:
                m = re.match(r"\s*\[(\w+)\]\s*", buf)
                if m:
                    ui.put(("mood", m.group(1).lower())); buf = buf[m.end():]; tagged = True
                elif len(buf.strip()) > 12 or re.match(r"\s*[^\[\s]", buf):
                    tagged = True
                else:
                    continue
            while True:
                m = re.match(r"([\s\S]+?[.!?])\s+", buf)
                if not m:
                    break
                say_it(m.group(1).strip()); buf = buf[m.end():]
    if buf.strip():
        say_it(buf.strip())

def drain():
    while not audio.empty():
        audio.get()

HALLU = ("thank you", "thanks", "thanks for watching", "you", "bye", "okay", "ok", "yeah", "hmm", "the", "uh", "um", "so")
PROMPT = "Nexo, open, search, play, YouTube, Spotify, Chrome, Notepad, volume, new tab, close tab, screenshot."
DISMISS = ("you can go", "go away", "dismiss", "that's all", "that is all", "goodbye", "never mind")

def listen(thr):
    time.sleep(.15); drain()
    frames, loud, quiet, n = [], 0, 0, 0
    while n < 100:
        f = audio.get(); n += 1; frames.append(f)
        if rms(f) > thr:
            loud += 1; quiet = 0
        elif loud >= 3:
            quiet += 1
            if quiet >= 8: break
        else:
            loud = 0
            if n > 75: return ""
    if loud < 3:
        return ""
    x = np.concatenate(frames).astype(np.float32) / 32768
    x = lfilter([1, -1], [1, -.97], x).astype(np.float32)
    peak = float(np.abs(x).max())
    if peak > 0:
        x = x / peak * .9
    segs, _ = stt.transcribe(x, language="en", beam_size=1, vad_filter=True, without_timestamps=True,
                             condition_on_previous_text=False, initial_prompt=PROMPT)
    text = " ".join(s.text.strip() for s in segs if s.no_speech_prob < .5 and s.avg_logprob > -1.0).strip()
    if text.lower().strip(" .!?,") in HALLU:
        return ""
    return text

def converse(thr):
    ui.put(("show", 1)); ui.put(("mood", "calm"))
    try:
        ui.put(("state", "speaking")); speak(GREETING)
        while True:
            ui.put(("state", "listening"))
            said = listen(thr)
            low = said.lower().strip(" .!?")
            if len(low) < 3:
                continue
            if any(p in low for p in DISMISS):
                ui.put(("state", "speaking")); speak("Okay.")
                break
            ui.put(("state", "thinking")); ui.put(("mood", "calm"))
            ask_and_speak(said)
    except Exception as e:
        print("error:", e); time.sleep(2)
    ui.put(("hide", 1)); ui.put(("state", "idle"))


def worker():
    global stt
    try:
        SetLogLevel(-1)

        rec = KaldiRecognizer(
            VoskModel(get_vosk_model()),
            16000,
            json.dumps(WAKE + ["[unk]"])
        )

        print("Loading speech model...")

        stt = WhisperModel(
            "base.en",
            device="cpu",
            compute_type="int8",
            cpu_threads=min(8, os.cpu_count() or 4)
        )

        list(stt.transcribe(
            np.zeros(16000, dtype=np.float32),
            language="en"
        )[0])

        tts_start()
        noise = 300.0

        with sd.InputStream(
            samplerate=16000,
            channels=1,
            dtype="int16",
            blocksize=1280,
            callback=lambda d, n, t, s: audio.put(d[:, 0].copy())
        ):
            print("Ready. Say 'Hey Nexo'.")

            while True:
                f = audio.get()
                r = rms(f)

                if r < noise * 2 + 200:
                    noise = noise * .95 + r * .05

                if rec.AcceptWaveform(f.tobytes()):
                    heard = json.loads(rec.Result()).get("text", "")
                else:
                    heard = json.loads(rec.PartialResult()).get("partial", "")

                if not any(p in heard for p in WAKE):
                    continue

                print("Wake word heard:", heard)
                rec.Reset()
                converse(noise * 2.5 + 250)
                rec.Reset()
                drain()

    except Exception:
        traceback.print_exc()


if __name__ == "__main__":
    worker()
