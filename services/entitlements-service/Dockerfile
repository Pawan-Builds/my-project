FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/packages/platform-common
WORKDIR /app
COPY services/entitlements-service/requirements.txt ./requirements.txt
COPY packages/platform-common /packages/platform-common
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir /packages/platform-common \
    && useradd --create-home --uid 10001 appuser
COPY services/entitlements-service/app ./app
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
