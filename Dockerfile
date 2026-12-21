FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    UBT_DATA=data_ub_full

WORKDIR /app
COPY requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt

# Only what the website needs: the Python modules, the calendar files, the 3D template, the web UI and one graph.
COPY *.py city3d_template.html holidays.csv school_breaks.csv ./
COPY web ./web
COPY data_ub_full ./data_ub_full

RUN useradd --create-home --uid 10001 web && chown -R web /app
USER web

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz', timeout=4)"
CMD ["gunicorn", "-c", "gunicorn.conf.py", "server:app"]
