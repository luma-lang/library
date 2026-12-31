# HTTP GET for Luma

Use this synchronous client in a script or on a worker thread. Version 0.3.0
supports Linux x86-64 with the full Luma 0.10.11 compiler or later. Install a C linker,
libsoup 3 and a GIO TLS backend. On Ubuntu install `build-essential`,
`libsoup-3.0-dev` and `glib-networking`.

## Read a response

Run `luma install httpclient` in your project. Use
`luma install httpclient@0.3.0` to pin the first release with request headers.

Add these native libraries to `luma.toml`.

```toml
[dependencies.native]
libs = ["soup-3.0", "gio-2.0", "gobject-2.0", "glib-2.0"]
```

With a server listening locally, use this as `src/main.lm` and run
`luma run`. The [server example](../http/examples/server.lm) has a
matching endpoint.

```ts
import * as client from "httpclient";

function main() {
    let body = Vec<u8>.new();
    switch (client.get("http://127.0.0.1:8080/health", 3, 65536, body)) {
        case ok(status): {
            println(status);
            println(body.len());
        }
        case err(problem): println(client.errorName(problem));
    }
}
```

The last argument is a caller-owned byte vector. Each call clears it,
then reads the body in 4 KiB chunks. An error leaves it empty. The byte
limit can range from 0 to 16 MiB. A declared length above the limit
fails before the body is copied. Chunked replies use the same limit.
A response with a missing final chunk or broken transport may surface
as a transport error. The client checks the length of fixed-size replies.

A successful call returns the HTTP status, including redirects and errors
such as 404. Redirects and automatic content decoding are disabled. Each
call uses a new direct connection with normal certificate verification.
Use trusted URLs. No system proxy is used.

## Request headers

Add headers to the limits before the call. This sends a token with the
request from the example.

```ts
const policy = client.withHeader(client.limits(3, 65536), "X-Token", "secret");
client.getWithin("http://127.0.0.1:8080/health", policy, 5000, body)
```

`withHeader(policy, name, value)` returns a new policy and works with
`getWith` and `getWithin`. Names are case-insensitive. Setting `x-token`
replaces any earlier `X-Token` value in the new policy.

- A name is an HTTP token of up to 64 bytes. The value holds up to 4096
  bytes of printable ASCII, spaces and tabs.
- The policy can store 16 KiB of headers. Count each name and value plus
  two separator bytes per field. Replaced values no longer count.
- Leave `Host`, `Connection`, `Content-Length` and `Transfer-Encoding`
  to libsoup.

An invalid header or a policy over the limit makes every request with
that policy return `invalid` without connecting. Adding a valid header
later leaves the policy invalid. The library never prints header values.

## Timeouts and cancellation

The timeout of 1 to 3600 seconds applies to each socket operation.
A server sending a byte every second can keep a request alive for much
longer. To also limit the whole request, replace the call in the example
with this expression.

```ts
client.getWithin("http://127.0.0.1:8080/health", client.limits(3, 65536), 5000, body)
```

This allows three seconds per socket operation, 65536 response bytes and
5000 milliseconds in total. The total must be 1 to 3600000 milliseconds.
The monotonic clock starts before connecting and covers waiting for headers
and reading the body. Either timeout returns `timeout` and clears the body.
This call uses system certificate trust.

Each call starts one timer thread and uses a private GLib cancellation
token. Finishing early wakes and joins the timer immediately. Failure to
start the timer returns `transport` without sending the request. Cancellation
is cooperative. Scheduling, native operations that cannot be interrupted
and cleanup may delay return past the deadline.

The advanced `getWith(url, limits(seconds, bytes), ca, token, body)`
call borrows a GLib cancellation token. In an unsafe block, allocate
it with `newToken()` and call `freeToken(token)` exactly once after
the request and the cancelling thread both finish. Pass 0 to omit it.
Use an empty string for system trust or the absolute path of a trusted
PEM file for a private certificate authority. Never disable verification.

Use `errorName` to distinguish invalid arguments, cancellation, timeout,
certificate rejection, transport errors, oversized bodies and truncation.
The library never prints request URLs or response bodies.

## Test

Run `python3 network/httpclient/tests/run.py` from the repository root
with Python 3 and OpenSSL installed. The test installs a temporary consumer,
uses loopback servers and generates a temporary certificate. It exercises
debug and release builds without changing the system trust store.
The [deadline tests](tests/deadline.lm) include a server that never replies
during the deadline and one that sends a byte every 50 milliseconds.
The [header tests](tests/headers.lm) send, replace and refuse request
headers. Use `--catalog` to repeat the suite with the published package
and check that the lockfile works offline.
