FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY clanbot ./clanbot

# run as a normal user, not root
RUN useradd --create-home --uid 1000 bot
USER bot

CMD ["python", "-m", "clanbot"]
