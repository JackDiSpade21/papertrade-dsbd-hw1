FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app

COPY services/orders/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY libs ./libs
COPY services/orders/app ./app

EXPOSE 9004
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "9004", "--workers", "1", "--no-access-log"]
