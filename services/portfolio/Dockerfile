FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app

COPY services/portfolio/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY libs ./libs
COPY services/portfolio/app ./app

EXPOSE 9003 50055
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "9003", "--workers", "1", "--no-access-log"]
