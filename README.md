# Luma libraries

[Install Luma](https://luma-lang.org/learn/get-started/) · [Package guide](https://luma-lang.org/learn/libraries/) · [Release catalog](catalog/)

This repository contains networking, data and database packages for Luma.
Each package has its own releases, examples and tests.

## Getting started

With Git and the full Luma compiler 0.10.11 or later, create a project
and install the HTTP server package.

```sh
luma new hello
cd hello
luma install http
```

Copy the [server example](network/http/README.md#try-it) into `src/main.lm` and run
`luma run`. In another terminal, run `curl http://127.0.0.1:8080/health`.
You should see `{"ok":true}`.

To choose a release, use `luma install http@0.2.0`. Commit `luma.toml` and
`luma.lock` so others can restore the same sources with `luma install --locked`.
For local changes, use `luma install --path ../library/network/http` with a
checkout named `library` next to your project.

## Packages

Follow the package links for platform support, native dependencies and examples.

| Package | What it does | Native dependencies |
| --- | --- | --- |
| [http](network/http/) | Serves local requests or handles concurrent clients on a chosen Linux IPv4 address | None |
| [httpclient](network/httpclient/) | Sends GET and binary POST requests with headers, deadlines and response limits | libsoup 3, GLib and a GIO TLS backend |
| [websocket](network/websocket/) | Sends and receives text and binary messages asynchronously | libsoup 3 and GLib |
| [json](data/json/) | Validates JSON, reads typed values and quotes strings | None |
| [csv](data/csv/) | Validates RFC 4180 CSV, reads cells by index or header and quotes fields | None |
| [html](data/html/) | Reads elements, attributes and text from UTF-8 HTML pages | None |
| [toml](data/toml/) | Validates TOML v1.0.0 documents, reads typed values and quotes strings | None |
| [sqlite](database/sqlite/) | Reads rows and runs transactions with bound values | SQLite 3 |
| [postgresql](database/postgresql/) | Runs parameterized queries, transactions and migrations | libpq |
| [orm](database/orm/) | Maps Luma records to PostgreSQL tables | libpq, plus Python 3.11 or later for code generation |

For a database example, try the [SQLite tutorial](https://luma-lang.org/learn/libraries/#git)
and its [player count application](examples/player-count/), or the
[PostgreSQL task list](examples/orm-tasks/).

## Contributing

Run the tests for the package you changed from the repository root. For
example, `python3 network/http/tests/run.py` builds a temporary project and
checks the server in debug and release builds.

For a new package, include a versioned `luma.toml`, source, a working example
and tests. Document the platforms you tested and any native libraries users
need. Once the release has merged, [add its commit to the catalog](catalog/).
Check the catalog against the full Git history with Python 3.11 or later
by running `python3 tests/catalog.py`.

## License

[MIT](LICENSE)
