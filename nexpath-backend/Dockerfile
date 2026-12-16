FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY nexpath-backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY nexpath-backend/app ./app
COPY nexpath-backend/alembic ./alembic
COPY nexpath-backend/alembic.ini ./alembic.ini
COPY nexpath-backend/start.sh ./start.sh
RUN chmod +x ./start.sh
COPY nexpath.html /nexpath.html

USER 10001:10001
EXPOSE 8000
CMD ["sh", "./start.sh"]
