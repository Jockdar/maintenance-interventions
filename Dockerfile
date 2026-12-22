FROM python:3.12-slim

WORKDIR /code
ENV PYTHONPATH=/code PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt

COPY . .

# ";" and not "&&": the application starts even if MongoDB initialization fails.
# "exec" makes Uvicorn the main process, so the container stops when it stops.
CMD ["sh", "-c", "python scripts/init_mongo.py; exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
