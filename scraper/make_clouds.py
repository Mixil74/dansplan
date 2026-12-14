"""One-off: generate cloud textures with a Gemini image model, key the black background out to alpha,
and save them as site/clouds/cloudNN.png (512 px wide). Uses the paid key (image models aren't free)."""
import base64
import io
import os

import requests
from PIL import Image

KEY = (os.environ.get("GEMINI_SEARCH_KEY") or os.environ["GEMINI_API_KEY"]).strip()
BASE = "https://generativelanguage.googleapis.com/v1beta"
H = {"x-goog-api-key": KEY, "Content-Type": "application/json"}
SHAPES = [
    "a single large fluffy cumulus cloud",
    "a small round puffy cloud",
    "a long flat bank of stratocumulus",
    "a cluster of three small cumulus puffs",
    "a tall towering cumulus with a cauliflower top",
    "a thin wispy elongated cloud",
    "a broken patch of cloud with soft holes",
    "a heavy dark rain cloud with a ragged base",
    "a wide soft cloud shaped like a lying oval",
    "two overlapping cumulus clouds, one behind the other",
]
PROMPT = ("Photorealistic aerial photograph of {shape} at night, seen from an airplane slightly above. "
          "The underside glows faintly warm orange from city lights far below, the top is cool blue-grey moonlight. "
          "The cloud is isolated and centered, completely surrounded by pure black empty space, nothing else in the frame: "
          "no ground, no city, no stars, no horizon, no text. Soft volumetric edges.")


def pick_model():
    r = requests.get(f"{BASE}/models", headers=H, params={"pageSize": 1000}, timeout=30).json()
    ms = [m["name"].split("/")[-1] for m in r.get("models", [])
          if "image" in m["name"] and "generateContent" in m.get("supportedGenerationMethods", [])]
    ms = [m for m in ms if "imagen" not in m]
    ms.sort(key=lambda m: ("preview" in m, m), reverse=False)
    print("image models:", ms)
    stable = [m for m in ms if "preview" not in m]
    return (stable or ms)[-1]


def to_alpha(png):
    im = Image.open(io.BytesIO(png)).convert("RGB")
    px = im.load()
    w, h = im.size
    out = Image.new("RGBA", (w, h))
    op = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            lum = 0.3 * r + 0.59 * g + 0.11 * b
            a = max(0.0, min(1.0, (lum - 10) / 120))
            if a <= 0:
                op[x, y] = (0, 0, 0, 0)
                continue
            # un-premultiply so the edges keep the cloud's colour instead of going black
            op[x, y] = (min(255, int(r / a)), min(255, int(g / a)), min(255, int(b / a)), int(a * 255))
    box = out.getbbox()
    if box:
        out = out.crop(box)
    ratio = 512 / out.width
    return out.resize((512, max(1, int(out.height * ratio))), Image.LANCZOS)


def main():
    model = pick_model()
    print("using", model)
    os.makedirs("site/clouds", exist_ok=True)
    made = 0
    for i, shape in enumerate(SHAPES, 1):
        body = {"contents": [{"parts": [{"text": PROMPT.format(shape=shape)}]}],
                "generationConfig": {"responseModalities": ["IMAGE"]}}
        r = requests.post(f"{BASE}/models/{model}:generateContent", headers=H, json=body, timeout=180)
        if r.status_code != 200:
            print(i, "error", r.status_code, r.text[:300])
            continue
        parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
        data = next((p["inlineData"]["data"] for p in parts if "inlineData" in p), None)
        if not data:
            print(i, "no image", str(parts)[:200])
            continue
        img = to_alpha(base64.b64decode(data))
        path = f"site/clouds/cloud{i:02d}.png"
        img.save(path, optimize=True)
        made += 1
        print(i, "saved", path, img.size)
    print("made", made)


if __name__ == "__main__":
    main()
