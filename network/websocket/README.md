# WebSocket for Luma

Use [libsoup 3](https://libsoup.gnome.org/libsoup-3.0/) from a Luma
program that runs a GLib or GTK main loop. This experimental binding
supports a loopback listener and asynchronous `ws://` and `wss://` clients.
It runs on Linux x86-64 with the full Luma compiler 0.10.10 or later.

The catalog release `luma install websocket@0.1.0` exchanges text
messages. Steps 5 to 12 below describe 0.2.0. To use it, put this
checkout next to your project and run
`luma install --path ../library/network/websocket` from the project.
Add the native libraries listed in the example to your application
manifest.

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
5. For a binary message, call `readBytes(kind, bytes, out)` inside the
   message callback with a `Vec<u8>` that you own. It clears the vector,
   copies the payload and returns true. The payload can be empty or
   contain NULs. A text message returns false and leaves the vector empty.
   `sendBytes(connection, data)` sends a `Vec<u8>` or byte array of up to
   4096 bytes as one binary message. Its result has the same meaning as
   for `sendText`. Incoming binary messages share the 4096-byte limit.
   Reading them needs GLib 2.70 or later.
6. To negotiate a subprotocol, call `listenLocalWith(port, path, origin,
   protocols, callback, data)` and `connectAsyncWith(session, url, origin,
   protocols, callback, data)`. Pass a comma-separated list without spaces,
   such as `"binary,base64"`, of up to 256 bytes. Names are case-sensitive
   and must be unique. An invalid list returns
   zero or false. The listener selects its first entry that the client
   offers and rejects a client whose offers all differ. A client that
   offers nothing still connects. The client fails if the server selects
   a name outside the list and still connects if the server selects none.
   `protocol(connection)` returns an owned copy of the selected name or
   an empty string. Check it before exchanging messages.
7. Each connection limits messages in both directions to 4096 bytes.
   `setLimit(connection, bytes)` changes that to between 1 and 16777216
   bytes and returns false for another value. `sendText` and `sendBytes`
   then accept messages up to the new limit. In the message callback,
   read them with `readTextFrom(connection, kind, bytes)` and
   `readBytesFrom(connection, kind, bytes, out)`. `readText` and
   `readBytes` keep the 4096-byte limit. Even a one-byte data limit
   allows ping, pong and close frames of up to 125 bytes.
   With libsoup 3.8 or later, the binding also sets the limit on the
   complete incoming message. Older versions check individual frames
   and may buffer an oversized fragmented message before the readers
   reject it.
8. To accept connections from other hosts, create a server with
   `newServer(path, origin, protocols, callback, data)` and call
   `listenOn(server, address, port)`. The arguments of `newServer` have
   the same meaning as for `listenLocalWith`. Pass one numeric IPv4 or
   IPv6 address, such as `"0.0.0.0"` for every IPv4 interface. A host
   name returns false. Release the server if listening fails. This
   listener has no TLS, and a peer other than a browser can send any
   origin. Put it behind a reverse proxy that terminates TLS, and
   authenticate each peer in your own protocol before trusting it.
9. For a server with a private certificate authority, create the session
   with `newSessionWith(ca)`. Pass the absolute path of a PEM file. It
   replaces system trust for that session. A relative path or a file
   that cannot be loaded returns zero. An empty string keeps system
   trust. Verification stays on in both cases.
10. `closeWith(connection, code, reason)` closes with 1000 or an
    application code from 3000 to 4999. The reason holds up to 123 bytes
    of UTF-8 and can be empty. Another code, a longer reason or a
    connection that is not open returns false. In the closed callback,
    `closeCode(connection)` returns the code that the peer sent, or 1005
    if its close frame held none. `closeReason(connection)` returns an
    owned copy of the peer's reason.
11. Inside the server callback, `requestQuery(message)` returns an owned
    copy of the query from the request URI, without the question mark.
    GLib normalizes the query. For example, `?q=%61%2f` becomes `q=a%2F`.
    Use a different source if you need the exact bytes sent by the peer.
    A missing query returns an empty string. The request message is
    valid only inside the callback.
12. Listeners accept no message compression, and clients offer none.
    This keeps compressed frames from expanding past the frame limit
    on older versions of libsoup.

The binding does not provide authentication, delivery acknowledgments,
persistent queues or a TLS server. Refer to the [server callback](https://libsoup.gnome.org/libsoup-3.0/callback.ServerWebsocketCallback.html)
and [message lifetime](https://libsoup.gnome.org/libsoup-3.0/signal.WebsocketConnection.message.html)
for the native contracts.

## Test

With Python 3, the Python `websockets` package and OpenSSL installed, run
`python3 network/websocket/tests/run.py` from the repository root.
By default, tests use loopback sockets and a temporary certificate.
Pass `--external-listeners` only on an isolated network to test binding
all IPv4 interfaces and, when available, a non-loopback address.

The tests exercise
origin matching, certificate rejection and explicit trust, fragmented
messages, binary data, embedded NULs and size limits. A [second program](tests/binary.lm)
echoes binary messages between two Luma peers and exchanges them with a
Python peer over TLS. A [third](tests/protocol.lm) checks subprotocol
selection with both kinds of peer. A [fourth](tests/limit.lm) exchanges
messages at the default and a raised limit, including oversized frames
and messages split into frames. A [fifth](tests/listen.lm) listens on
chosen addresses and checks which ones a client can reach. A
[sixth](tests/trust.lm) connects with a private certificate file, and a
[seventh](tests/close.lm) sends and receives close codes and reasons.
An [eighth](tests/query.lm) reads the query of the upgrade request, and
a [ninth](tests/plain.lm) meets peers that offer compression.
Add `--catalog` to run only the checks for the published 0.1.0 package.
