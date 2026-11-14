FROM python:3.12-slim
WORKDIR /app
COPY worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app /app/backend/app
COPY worker/app /app/worker/app
ENV PYTHONPATH=/app/backend
CMD ["python", "/app/worker/app/main.py"]
