FROM python:3.13-slim

WORKDIR /sfmshop

ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

COPY requirements.txt requirements.txt

RUN pip install --no-cache-dir --upgrade -r requirements.txt

COPY src/ ./src/
COPY alembic.ini .
COPY migrations/ ./migrations/

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]