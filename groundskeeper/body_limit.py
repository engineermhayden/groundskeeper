"""Apply the workstation's HTTP body limit before Django parses multipart data."""
MAX_BODY = 200 * 1024 * 1024


def limit_body(app):
    async def http(scope, receive, send):
        received = 0
        exceeded = False

        async def limited_receive():
            nonlocal received, exceeded
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY:
                exceeded = True
                # Django closes its spooled request file on a disconnect.
                return {"type": "http.disconnect"}
            return message

        length = dict(scope.get("headers", [])).get(b"content-length", b"0")
        if not length.isdigit() or int(length) > MAX_BODY:
            exceeded = True
        else:
            await app(scope, limited_receive, send)
        if exceeded:
            await send({"type": "http.response.start", "status": 413, "headers": []})
            await send({"type": "http.response.body", "body": b"Upload exceeds 200 MiB."})
    return http
