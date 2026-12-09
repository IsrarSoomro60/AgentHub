"""Response headers that keep API answers out of shared caches and stop browsers treating them as pages."""

PERMISSIONS_POLICY = "camera=(), geolocation=(), payment=(), microphone=(self)"  # the voice test page needs the microphone
API_CSP = "default-src 'none'; frame-ancestors 'none'"


class ApiHeadersMiddleware:
    """
    /api/v1/ answers carry people's data: they are never stored by browsers or proxies (`no-store`) unless the view says
    otherwise (the public widget settings are cacheable on purpose), and an answer can never be run as a page (CSP).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        if request.path.startswith("/api/v1/"):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("Content-Security-Policy", API_CSP)  # nothing under /api/v1/ is a page
        return response
