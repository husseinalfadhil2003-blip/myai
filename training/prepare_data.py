"""Download the background noise and room echo data used to train the wake word."""
import os
import sys
import numpy as np
import scipy.io.wavfile
from tqdm import tqdm
import datasets

work = sys.argv[1]

rirs = os.path.join(work, "mit_rirs")
os.makedirs(rirs, exist_ok=True)
ds = datasets.load_dataset("davidscripka/MIT_environmental_impulse_responses",
                           split="train", streaming=True)
for row in tqdm(ds, desc="room echoes"):
    name = row["audio"]["path"].split("/")[-1]
    scipy.io.wavfile.write(os.path.join(rirs, name), 16000,
                           (row["audio"]["array"] * 32767).astype(np.int16))

# background noise: AudioSet parts (already 16 kHz after conversion below)
out = os.path.join(work, "audioset_16k")
os.makedirs(out, exist_ok=True)
from pathlib import Path
files = [str(p) for p in Path(os.path.join(work, "audioset")).glob("**/*.flac")]
ads = datasets.Dataset.from_dict({"audio": files}).cast_column(
    "audio", datasets.Audio(sampling_rate=16000))
for row in tqdm(ads, desc="background"):
    name = row["audio"]["path"].split("/")[-1].replace(".flac", ".wav")
    scipy.io.wavfile.write(os.path.join(out, name), 16000,
                           (row["audio"]["array"] * 32767).astype(np.int16))
print("rirs:", len(os.listdir(rirs)), "background:", len(os.listdir(out)))
