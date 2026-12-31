FROM python:3.12-slim

# OpenCV, which the text reader uses, needs these two libraries.
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Get the OCR models while the image is built, so the container starts without internet.
RUN python -c "from rapidocr import RapidOCR; RapidOCR()"
COPY . .

# The app does not run as root. Only /data can be written.
RUN useradd --create-home app && mkdir -p /data && chown app /data
USER app
ENV DATA_DIR=/data
VOLUME /data
EXPOSE 9301
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9301/api/health', timeout=5)"
CMD ["python", "main.py", "--host", "0.0.0.0", "--no-browser"]
