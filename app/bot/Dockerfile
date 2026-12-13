FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir "aiogram~=3.22.0" "httpx~=0.27.0"
COPY __init__.py __main__.py ./app/bot/

USER 1000:1000
CMD ["python", "-m", "app.bot"]
