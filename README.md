# Luma libraries

Each directory with a library manifest is a separate package. Install a release from the [catalog](catalog/), choose a Git repository or use a local checkout with the [full Luma compiler](https://luma.mindhas403.dev/learn/get-started/).

| Package | What it does | Requirements |
| --- | --- | --- |
| [http](network/http/) | Serves GET, HEAD, OPTIONS and POST on loopback with request and response headers | Full Luma 0.10.11 or later, no native dependencies |
| [httpclient](network/httpclient/) | Sends GET requests with custom headers, response limits, deadlines and cancellation | Linux x86-64, Luma 0.10.11 or later, libsoup 3 and GLib |
| [json](data/json/) | Validates JSON, reads typed values and quotes strings | Linux x86-64 and ARM64 tested, Luma 0.10.11 or later |
| [postgresql](database/postgresql/) | Runs parameterized transactions and reads typed rows through libpq | Experimental. Local path install, Linux x86-64, Luma 0.10.11 or later, a C linker and libpq |
| [orm](database/orm/) | Maps records to PostgreSQL with generated Luma types and bound parameters | Linux x86-64, Luma 0.10.11 or later and libpq. Model generation uses Python 3.11 or later |
| [sqlite](database/sqlite/) | Reads typed rows or commits a batch of statements with bound values | Experimental. Linux x86-64, Luma 0.10.7 or later, a C linker and SQLite 3 |
| [websocket](network/websocket/) | Exchanges text and binary messages with asynchronous clients and listeners | Experimental. Linux x86-64, Luma 0.10.10 or later, libsoup 3 and GLib 2.70 or later |

## Run a local HTTP server

From the library checkout, run `luma network/http/examples/server.lm`. In a second terminal, try the health check and send a message.

```sh
curl http://127.0.0.1:8080/health
curl --data 'hello' http://127.0.0.1:8080/echo
```

The [example](network/http/examples/server.lm) handles one client at a time. See the [HTTP package](network/http/) for request limits and how to use it in a project.

## Try the SQLite example

On Ubuntu, install `build-essential`, `libsqlite3-dev` and `sqlite3`. With `luma` on your PATH, run these commands in a new directory.

```sh
git clone https://github.com/luma-lang/library.git
cd library/examples/player-count
sqlite3 players.db 'CREATE TABLE players(score INTEGER); INSERT INTO players VALUES (950), (1000), (1200);'
luma run -- players.db
```

The example prints `2`, the number of players with a score of at least 1,000. See [the source](examples/player-count/src/main.lm) and [its manifest](examples/player-count/luma.toml).

## Use a package in your project

With Git and the full Luma compiler (0.10.9 or later) on your PATH, run this in the directory containing your application’s `luma.toml`.

```sh
luma install sqlite
```

This installs the default release. To choose a specific version, run `luma install sqlite@0.2.0`. For a team repository use `luma install --git URL --tag TAG` or `luma install --git URL --branch BRANCH`. Add `--subdir DIR` when the package lives below the repository root.

Luma records the exact Git commit. Repeat the original command to pick up a new release or branch tip. To choose the commit yourself, use `--rev`. This form also works with Luma 0.10.8.

```sh
luma install --git https://github.com/luma-lang/library.git --rev 0d2638d980882664dd64733ca8ceaef738aecb2c --subdir database/sqlite
```

Commit `luma.toml` and `luma.lock`. A teammate can run `luma install --locked` to restore the same sources. For an offline check of an existing cache, run `luma install --locked --offline`.

For local development or Luma 0.10.7, put the `library` checkout next to your project and use a path instead.

```sh
luma install --path ../library/database/sqlite
```

A local install records a path in your application's `luma.toml`. Changes in the checkout are visible on the next build. For SQLite, [declare the native dependency](database/sqlite/#installation) in the application manifest.

## Contributing a package

Choose a directory such as `database/sqlite`. Give the package its own `luma.toml`, version, source, usage example and tests. State which platforms you tested and list any native dependencies. Keep native calls inside the package so callers can use ordinary Luma types. After merging a release, [add its commit to the catalog](catalog/).

To test the SQLite package on Linux x86-64, run `python3 database/sqlite/tests/run.py` from this directory. It installs the package into a temporary project, creates a database and checks debug and release builds. With Luma 0.10.8 or later, add `--git` to test a pinned checkout of the current commit. With Luma 0.10.9 or later and Python 3.11 or later, use `--catalog` to test both named installs against the published catalog.

[Package guide](https://luma.mindhas403.dev/learn/libraries/) · [Compiler](https://github.com/luma-lang/luma) · [MIT license](LICENSE)
