import numpy as np, sounddevice as sd
from openwakeword.model import Model
print("Microphone:", sd.query_devices(sd.default.device[0])["name"])
oww = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
print("Say 'Hey Jarvis' now, a few times, for 15 seconds...")
best = 0
with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1280) as st:
    for i in range(190):
        d, _ = st.read(1280)
        f = d[:, 0]
        vol = int(np.sqrt(np.mean(f.astype(np.float32) ** 2)))
        sc = max(oww.predict(f).values())
        best = max(best, sc)
        if i % 6 == 0 or sc > 0.2:
            print("volume", vol, " score %.2f" % sc)
print("Best score:", round(best, 2))
