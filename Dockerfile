# HMCards: one Python stage, no frontend build (server-rendered pages).
FROM docker.io/library/python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# The base image is rebuilt on its own schedule; take the distribution's fixes now.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
# Exact versions: a range resolves to whatever PyPI serves on build day.
# pip is a build tool; the app never runs it, so it leaves the image.
RUN pip install --no-cache-dir -r requirements.txt && pip install --no-cache-dir --no-deps rapidocr==3.9.2 \
    && pip uninstall -y pip

# The text models (hmcards/reader.py): PP-OCRv5 mobile detector and recogniser (Latin, Japanese and
# Chinese script in one), and the line classifier, from RapidOCR's v3.9.2 release and checked against
# the SHA256 that release lists. In the image, so the app never downloads one at run time. The server
# stalls now and then, so each file gets ten tries.
RUN python - <<'PY'
import hashlib, http.client, os, time, urllib.request
base = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.9.2/onnx/"
files = {
    "det.onnx": ("PP-OCRv5/det/ch_PP-OCRv5_det_mobile.onnx",
                 "4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae"),
    "rec.onnx": ("PP-OCRv5/rec/ch_PP-OCRv5_rec_mobile.onnx",
                 "5825fc7ebf84ae7a412be049820b4d86d77620f204a041697b0494669b1742c5"),
    "cls.onnx": ("PP-OCRv4/cls/ch_ppocr_mobile_v2.0_cls_mobile.onnx",
                 "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"),
}
os.makedirs("/app/models")
for name, (path, sha) in files.items():
    for attempt in range(1, 11):
        try:
            data = urllib.request.urlopen(base + path, timeout=30).read()
            break
        except (OSError, http.client.HTTPException) as e:
            print(f"{name}: try {attempt} failed: {e}", flush=True)
            if attempt == 10:
                raise
            time.sleep(3 * attempt)
    got = hashlib.sha256(data).hexdigest()
    assert got == sha, f"{name}: {got} is not the pinned {sha}"
    open(os.path.join("/app/models", name), "wb").write(data)
PY

COPY hmcards/ ./hmcards/
COPY VERSION LICENSE THIRD-PARTY.md ./
# A broken source fails the build, not the pod.
RUN python -m compileall -q hmcards/ && python -c "import hmcards.main, cv2, rapidocr, onnxruntime"

# onnxruntime's official builds report usage to Microsoft; read once, when the library loads.
# OpenBLAS otherwise starts a thread per core of the host, not of the container's share.
ENV HMCARDS_DATA=/data ORT_DISABLE_TELEMETRY=1 OPENBLAS_NUM_THREADS=1
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "hmcards.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
