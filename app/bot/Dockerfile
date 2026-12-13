FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir "aiogram~=3.32.0" "httpx~=0.27.0" \
    "markdown-it-py~=4.0" "mdit-py-plugins~=0.5.0" "Pillow~=12.0"
COPY *.py ./app/bot/

USER 1000:1000
CMD ["python", "-m", "app.bot"]
