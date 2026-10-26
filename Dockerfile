# Supply the reviewed linux/amd64 manifest digest; no mutable default is accepted.
ARG PYTHON_BASE
FROM ${PYTHON_BASE}
ARG APP_REVISION=local
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_REVISION=${APP_REVISION}
WORKDIR /srv
COPY requirements.lock .
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.lock \
    && groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home app
COPY app ./app
COPY gunicorn.conf.py .
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health/ready', timeout=3)"]
CMD ["gunicorn", "--no-control-socket", "--config", "gunicorn.conf.py", "app.wsgi:application"]
