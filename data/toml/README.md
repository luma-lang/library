# TOML for Luma

Read TOML v1.0.0 documents and quote UTF-8 strings with Luma 0.10.11 or later.
The package has no native dependencies. Tested on Windows x86-64 with
`luma 0.11.0`.

```sh
luma install toml@0.1.0
```

## Read a package manifest

```ts
import * as toml from "toml";

function packageName(doc: str): Result<str, i64> {
    const pkg = toml.get(doc, "package")?;
    const raw = toml.get(pkg, "name")?;
    return toml.asString(raw);
}

const doc = "[package]\nname = " + toml.quote("demo") + "\n";
switch (packageName(doc)) {
    case ok(name): println(name);
    case err(code): println(code);
}
```

## API

| Function | Result |
| --- | --- |
| `valid(doc)` | `true` for a valid TOML v1.0.0 document |
| `get(doc, key)` | Raw TOML value at a key in a document or inline table |
| `at(arr, index)` | Raw TOML value at a zero-based array position |
| `asString(raw)` | Decoded string (basic, literal, and multiline forms) |
| `asInt(raw)` | Signed 64-bit integer (decimal, `0x`, `0o`, `0b`, underscores) |
| `asBool(raw)` | Boolean (`true` or `false`) |
| `readString(doc, key, bytes)` | Decodes a string value into a caller-owned `Vec<u8>` |
| `quote(text)` | Quoted and escaped TOML basic string |
| `appendQuoted(bytes, text)` | Appends a quoted TOML basic string to a `Vec<u8>` |

The accessors return a Luma `Result`. Code `-1` means invalid TOML syntax,
duplicate keys or invalid table redefinition, a type mismatch, or an integer
outside the signed 64-bit range. Code `-2` means a missing key or an
out-of-range array index. Floats and RFC 3339 date/time values are validated
and returned as raw tokens.

Tables and `[table]` sections are returned by `get` and `at` as canonical
inline tables (`{ ... }`), and arrays or `[[array_of_tables]]` sections are
returned as canonical arrays (`[ ... ]`), so nested values can be read by
chaining `get` and `at`.

For frequent callbacks, use `readString(doc, key, bytes)` with a mutable
`Vec<u8>`. It clears the vector, decodes a string member into it without a
trailing NUL, and returns `ok(byteCount)`. Use `appendQuoted(bytes, text)` to
append a quoted string without clearing existing bytes.

Each lookup validates and scans the entire input. Use this API for small
documents and bound the input size in your application. The parser accepts up
to 64 nested containers and rejects malformed UTF-8, unpaired surrogates, and
NUL bytes or `\u0000` escapes because Luma strings are NUL-terminated.

## Tests

Run unit tests directly with Luma:

```sh
luma test data/toml/tests/toml_test.lm
```

Run the integration suite from the repository root to compare debug and
release builds with Python's `tomllib`:

```sh
python3 data/toml/tests/run.py
```