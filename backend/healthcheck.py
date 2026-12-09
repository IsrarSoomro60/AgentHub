"""Container health check: asks the app's own health endpoint (database + cache) and exits 1 unless it answers 200."""
import os
import sys
import urllib.request

hosts = [h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",") if h.strip() and not h.strip().startswith("*")]
host = (hosts[0] if hosts else "localhost").lstrip(".")
request = urllib.request.Request("http://127.0.0.1:8000/api/v1/health/", headers={"Host": host})
try:
    sys.exit(0 if urllib.request.urlopen(request, timeout=4).status == 200 else 1)
except Exception:
    sys.exit(1)
