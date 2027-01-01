# The planning and captioning half of `clips/short`; the game itself runs in deadlock-renderer.
# Built from the repository's root, for the site's own typeface.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir boon-deadlock==0.21.0 zstandard fonttools brotli opencv-python-headless==5.1.0.95 pillow==13.0.0
COPY app/static/barlow-700.woff2 /tmp/
RUN mkdir -p /usr/share/fonts/shorts && python -c "from fontTools.ttLib import TTFont; f = TTFont('/tmp/barlow-700.woff2'); f.flavor = None; f.save('/usr/share/fonts/shorts/barlow-700.ttf')"
COPY clips/shorts /srv/shorts
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "-m", "shorts"]
