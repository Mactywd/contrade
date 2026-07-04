FROM python:3.12-slim

WORKDIR /app

RUN pip install poetry==1.8.3 && \
    poetry config virtualenvs.create false

COPY backend/pyproject.toml backend/poetry.lock* ./
RUN poetry install --no-root --no-dev

COPY backend/ ./
COPY data ./data

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
