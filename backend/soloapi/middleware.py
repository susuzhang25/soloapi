import uuid


class RequestTraceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming_trace = (
            request.headers.get("X-Trace-ID", "")
            or request.META.get("HTTP_X_TRACE_ID", "")
        ).strip()
        request.trace_id = incoming_trace or uuid.uuid4().hex

        response = self.get_response(request)
        response["X-Trace-ID"] = request.trace_id
        return response
