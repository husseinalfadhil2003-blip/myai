"""Download everything the wake word training needs: room echoes, background
noise/music, and openWakeWord's pre-computed negative features."""
import os
import sys
import tarfile
from pathlib import Path

import numpy as np
import scipy.io.wavfile
from tqdm import tqdm
import datasets
from huggingface_hub import hf_hub_download, list_repo_files

work = sys.argv[1]
os.chdir(work)


def save(path, array):
    scipy.io.wavfile.write(path, 16000, (np.clip(array, -1, 1) * 32767).astype(np.int16))


# 1. room echoes (MIT impulse responses)
os.makedirs("mit_rirs", exist_ok=True)
ds = datasets.load_dataset("davidscripka/MIT_environmental_impulse_responses",
                           split="train", streaming=True)
for row in tqdm(ds, desc="room echoes"):
    save(os.path.join("mit_rirs", row["audio"]["path"].split("/")[-1]), row["audio"]["array"])

# 2. background audio
os.makedirs("background", exist_ok=True)
got = 0
try:  # AudioSet: a couple of the balanced-train parts
    files = [f for f in list_repo_files("agkphysics/AudioSet", repo_type="dataset")
             if "bal_train" in f and f.endswith(".tar")]
    print("AudioSet parts found:", files[:5])
    for f in files[:2]:
        tar = hf_hub_download("agkphysics/AudioSet", f, repo_type="dataset", local_dir="dl")
        with tarfile.open(tar) as t:
            t.extractall("audioset")
        os.remove(tar)
    flacs = [str(p) for p in Path("audioset").glob("**/*.flac")]
    ads = datasets.Dataset.from_dict({"audio": flacs}).cast_column(
        "audio", datasets.Audio(sampling_rate=16000))
    for row in tqdm(ads, desc="audioset"):
        save(os.path.join("background", Path(row["audio"]["path"]).stem + ".wav"),
             row["audio"]["array"])
        got += 1
except Exception as e:
    print("AudioSet unavailable:", repr(e))

try:  # Free Music Archive: about 6 hours of music
    fma = datasets.load_dataset("rudraml/fma", name="small", split="train", streaming=True)
    fma = iter(fma.cast_column("audio", datasets.Audio(sampling_rate=16000)))
    for i in tqdm(range(720), desc="music"):
        row = next(fma)
        save(os.path.join("background", f"fma_{i}.wav"), row["audio"]["array"])
        got += 1
except Exception as e:
    print("FMA unavailable:", repr(e))

print("background clips:", got)
if got < 100:
    sys.exit("Not enough background audio to train with.")

# 3. pre-computed features (negatives for training, and a validation set)
for f in ("validation_set_features.npy", "openwakeword_features_ACAV100M_2000_hrs_16bit.npy"):
    hf_hub_download("davidscripka/openwakeword_features", f, repo_type="dataset", local_dir=".")
    print(f, os.path.getsize(f) // 2**20, "MB")
