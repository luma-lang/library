# WebSocket for Luma

Use [libsoup 3](https://libsoup.gnome.org/libsoup-3.0/) from a Luma
program that runs a GLib or GTK main loop. This experimental binding
supports a loopback listener and asynchronous `ws://` and `wss://` clients.
It runs on Linux x86-64 with the full Luma compiler 0.10.10 or later.

In an existing project, use `luma install websocket@0.1.0` and add the
native libraries listed in the example to your application manifest.

## Build the echo example

Install Git, a C linker, libsoup 3 and GLib development files.
On Ubuntu install `git build-essential libsoup-3.0-dev glib-networking`.
From the library repository root, run

```sh
luma new webchat
cp network/websocket/tests/echo.lm webchat/src/main.lm
cd webchat
luma install --path ../network/websocket
printf '\n[dependencies.native]\nlibs = ["soup-3.0", "gio-2.0", "gobject-2.0", "glib-2.0"]\n' >> luma.toml
luma run -- local 9141 ws://127.0.0.1:9141/echo http://luma.invalid
```

The [example](tests/echo.lm) opens a local listener, connects to it,
sends a Thai greeting with an emoji, checks the reply and prints
`echo ok`. Use a free port. Change only the last argument to
`http://other.invalid` to see the server reject a different origin.
A local process can supply any origin. Use this listener only for
local development with trusted peers.

## Connection lifetime

Import the package with `import * as ws from "websocket";`. Its calls are
unsafe. Use `export "C"` functions for callbacks and pass their addresses
with `fnPtr`. The final `data` argument must stay valid for all callbacks.
Run these operations on a single GLib main context.

1. `listenLocal(port, path, origin, callback, data)` returns an owned
   server or zero. The callback gets the server, request, path, borrowed
   connection and data. The path matches a prefix. Check it for exact
   routing. Use `retain` before keeping the connection after the callback.
2. `newSession()` returns an owned client session with a ten-second socket
   timeout and direct connections. The client skips system proxies.
   `connectAsync(session, url, origin, callback, data)` reports whether
   it started. In the callback call `finish(session, result)` once to
   obtain an owned connection or zero. The client disables redirects
   and leaves TLS verification to the system backend.
3. `watch(connection, message, closed, data)` installs the two callbacks.
   Read `readText(kind, bytes)` inside the message callback. The returned
   text is borrowed for this callback only. An empty string means the
   payload was empty, binary, invalid UTF-8, contained a NUL or exceeded
   the 4096-byte text limit. The transport can close on oversize frames.
4. `sendText(connection, text)` checks the same text limits. A true result
   means that libsoup accepted the message for sending. It does not
   confirm delivery. Keep application queues bounded. Use `closeSocket`
   to request a normal close. Call `release` once per owned reference,
   including each retained connection in the closed callback.

The binding does not provide authentication, delivery acknowledgments,
persistent queues or a TLS server. Refer to the [server callback](https://libsoup.gnome.org/libsoup-3.0/callback.ServerWebsocketCallback.html)
and [message lifetime](https://libsoup.gnome.org/libsoup-3.0/signal.WebsocketConnection.message.html)
for the native contracts.

## Test

With Python 3, the Python `websockets` package and OpenSSL installed, run
`python3 network/websocket/tests/run.py` from the repository root.
The tests use loopback sockets and a temporary certificate. They exercise
origin matching, certificate rejection and explicit trust, fragmented
messages, binary data, embedded NULs and size limits.
