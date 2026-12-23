FROM python:3.13-slim AS builder
WORKDIR /sfmshop
COPY requirements.txt requirements.txt
RUN pip install --no-cache-dir --upgrade --user -r requirements.txt

FROM python:3.13-slim
WORKDIR /sfmshop
COPY --from=builder /root/.local /root/.local
COPY src/ ./src/
COPY alembic.ini .
COPY migrations/ ./migrations/
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PATH=/root/.local/bin:$PATH
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]