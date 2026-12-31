# HTTP for Luma

Serve a local tool, a test endpoint or a small API on `127.0.0.1`.
Use the full Luma compiler 0.10.11 or later. The package has no native
dependencies.

## Try it

From this repository's root, run `luma network/http/examples/server.lm`.
To use the package in a new project, run

```sh
luma new hello
cd hello
luma install http
```

Put this in `src/main.lm` and run `luma run`.

```typescript
import { serve, text, json, notFound } from "http";
import * as os from "os";

const code = serve(8080, (req) => {
    if (req.path == "/") { return text("Hello, Luma!\n"); }
    if (req.path == "/health") { return json("{\"ok\":true}\n"); }
    if (req.method == "POST" && req.path == "/echo") { return text(req.body); }
    return notFound();
});
println("Could not serve on 127.0.0.1:8080. Check the port and try again.");
os.exit(code);
```

Try these requests in another terminal. Stop the server with Ctrl+C.

```sh
curl http://127.0.0.1:8080/
curl -I http://127.0.0.1:8080/health
curl --data 'สวัสดี 🌙' http://127.0.0.1:8080/echo
```

## Write a handler

Use a named import and pass the handler directly to `serve` so Luma can
infer the type of `req`. For `GET /search?q=red%20shoes HTTP/1.1`, the
handler receives these fields.

| Field | Value |
| --- | --- |
| `req.method` | `"GET"`, `"HEAD"`, `"POST"` or, from 0.2.0, `"OPTIONS"` |
| `req.path` | `"/search"` |
| `req.query` | `"q=red%20shoes"`, or `""` if absent |
| `req.body` | UTF-8 text for POST, otherwise `""` |

Version 0.2.0 adds `header`. Import it and call `header(req, "x-token")`
for the value of a request header, or `""` if the request has none. The
name matches in any letter case, and spaces and tabs around the value are
removed. Repeated fields are joined with `", "`. A value with bytes
outside printable ASCII reads as `""`. Run `luma install http@0.2.0` to
pin the release that introduced request and response headers.

```typescript
if (header(req, "authorization") != "Bearer " + token) {
    return withStatus(401, text("Unauthorized\n"));
}
```

The path and query preserve percent escapes. Routes match the conditions
you write. Check the method before performing any work specific to POST.
HEAD runs the handler and returns the headers and content length without
writing a body.

Version 0.2.0 also passes OPTIONS to the handler. Version 0.1.0 answered
it with 405. A browser sends OPTIONS as a preflight before a cross-origin
request that has an `Authorization` header, and continues only if the
reply allows the origin, the method and the header. A handler that routes
on the path alone answers OPTIONS like a GET, so check the method where
that matters. Set `origin` to the origin your application allows and
include `Access-Control-Allow-Origin` on the actual GET response too.
Return an empty `text("")` for the preflight.

```typescript
if (req.method == "OPTIONS" && req.path == "/api") {
    const allowed = withHeader(text(""), "Access-Control-Allow-Origin", origin);
    return withHeader(withHeader(allowed, "Access-Control-Allow-Methods", "GET"),
        "Access-Control-Allow-Headers", "Authorization");
}
```

- `text(body)` returns UTF-8 plain text with status 200.
- `json(body)` sends an already serialized JSON string with status 200.
  It sets the content type. Use the [JSON package](../../data/json/)
  to quote user-supplied strings.
- `notFound()` replies with status 404 and a short message.
- Import `withStatus` to change a response code, for example
  `return withStatus(201, json("{\"id\":42}"));`. Supported codes are
  200, 201, 202, 400, 401, 403, 404, 405, 408, 409, 411, 413, 415, 417,
  422, 429, 431, 500 and 503. Other codes produce a 500 status.
- Version 0.2.0 adds `withHeader`. Import it to add a response header,
  for example
  `return withHeader(text("ok\n"), "Access-Control-Allow-Origin", origin);`.
  Call it again for another header or to repeat a name. A name is an
  HTTP token of up to 64 bytes and a value holds up to 4,096 bytes of
  printable ASCII, spaces and tabs. The headers that one response adds
  can total 8,192 bytes. The server writes `Connection`, `Content-Length`,
  `Content-Type`, `Transfer-Encoding` and `Allow` itself. A header outside
  these rules turns the whole response into a 500, so text from a client
  cannot start a header line of its own.

## Request limits

The server accepts one connection at a time and closes it after one response.
Anyone on the machine can reach it. Use it with trusted local clients.
There is no TLS, persistent connection or streaming support, and no
authentication other than what a handler checks.

- HTTP/1.0 and HTTP/1.1 requests need a path beginning with `/` and CRLF
  line endings. HTTP/1.1 requires one nonempty Host field. Headers including
  the request line and final blank line can total up to 8,192 bytes.
- POST requires one decimal Content-Length, from 0 through 65,536 bytes.
  GET, HEAD and OPTIONS accept no body, and the server does not accept
  `OPTIONS *`. Invalid UTF-8, NUL bytes, repeated lengths,
  transfer codings and Expect headers are rejected.
- `serve` gives the client five seconds to send the complete request.
  Import `serveWithTimeout` and call `serveWithTimeout(8080, 1500, (req) => text(req.path))`
  for 1.5 seconds instead. Handler time and blocking writes have no deadline.
- Both functions return 2 for an invalid port or timeout and 1 if listening
  or accepting fails. Valid ports are 1–65535 and valid timeouts are
  1–2147483647 milliseconds.

## Test

Run `python3 network/http/tests/run.py` from the library checkout with
`luma` on PATH. This installs the local package and checks debug and release
applications through loopback sockets. The tests cover fragmentation, UTF-8,
size limits, deadlines, startup errors and memory use on Linux. A
[second program](tests/headers.lm) reads request headers, adds response
headers and answers OPTIONS. Add `--catalog` to run the same tests with
the published release.

Version 0.1.0 was tested on Linux x86-64, Linux ARM64 under QEMU and
Windows x86-64 under Wine, and its macOS ARM64 and x86-64 examples were
cross-compiled on Linux. The 0.2.0 header and OPTIONS tests ran on Linux
x86-64 and Linux ARM64 under QEMU. The same program cross-compiled for
Windows x86-64, macOS x86-64 and macOS ARM64.
