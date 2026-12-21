"""gunicorn settings for server.py (used by the Dockerfile and Procfile)."""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
# The graph (~25k junctions) is loaded once and shared between workers (copy-on-write).
preload_app = True
# Each route request copies the graph 4 times (~1-2 s, ~150 MB peak), so keep the worker count small.
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "2"))
timeout = 120
graceful_timeout = 30
accesslog = "-"
errorlog = "-"
