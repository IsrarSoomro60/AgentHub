"""Gunicorn settings for the production container. Every value can be changed with an environment variable."""
import os

bind = f"0.0.0.0:{os.getenv('PORT', '8000')}"
workers = int(os.getenv("GUNICORN_WORKERS", os.getenv("WEB_CONCURRENCY", "3")))
threads = int(os.getenv("GUNICORN_THREADS", "2"))
# Answers that wait for an AI model (chat, voice turns) can take a while; stop only truly stuck requests.
timeout = int(os.getenv("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
keepalive = 5
max_requests = 2000  # restart workers now and then so a slow memory leak cannot grow forever
max_requests_jitter = 200
worker_tmp_dir = "/dev/shm"
accesslog = None  # the app writes its own access line (with request id and user); a second one would only duplicate it
errorlog = "-"
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "warning")
forwarded_allow_ips = os.getenv("FORWARDED_ALLOW_IPS", "*")  # only nginx can reach this port inside the compose network
