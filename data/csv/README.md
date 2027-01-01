# CSV for Luma

Validate, read and quote RFC 4180 CSV data with Luma 0.10.11 or later.
The package has no native dependencies. Tested on Windows x86-64 with
`luma 0.11.0`.

```sh
luma install csv@0.1.0
```

## Read a cell by header name

```ts
import * as csv from "csv";

const doc = "id,name,city\r\n1,\"Alice, A.\",Bangkok\r\n";
const col = csv.findHeader(doc, "name", 44);
if (col >= 0) {
    let out = Vec<u8>.new();
    if (csv.appendCell(out, doc, 1, col, 44)) {
        println(out.len());
    }
}
println(csv.quote("Hello, \"world\""));
```

## API

| Function | Result |
| --- | --- |
| `stripBom(s)` | Removes a leading UTF-8 BOM (`EF BB BF`) if present |
| `validDelim(delim)` | `true` for nonzero ASCII byte delimiters other than `"`, `\n`, `\r` |
| `validate(input)` | `true` for valid comma-delimited RFC 4180 CSV |
| `validateLine(input, delim)` | `0` if valid, `-1` for invalid delimiter, or 1-based error line |
| `countRows(input, delim)` | Logical row count, or `-1` on malformed input or invalid delimiter |
| `countCols(input, row, delim)` | Field count in a 0-based row, or `-1` on error or out of bounds |
| `findHeader(input, name, delim)` | 0-based column index matching `name` in row 0, or `-1` |
| `appendCell(out, input, row, col, delim)` | Appends decoded cell bytes into `out`; returns `true` if found |
| `quote(value)` | Minimally quotes a comma-delimited field |
| `quoteField(value, delim)` | Minimally quotes a field for a custom delimiter |
| `appendQuoted(out, value, delim)` | Appends a minimally quoted field into a caller-owned `Vec<u8>` |

`appendCell` and `appendQuoted` write directly into caller-owned `Vec<u8>`
buffers without replacing existing contents, avoiding per-field string
allocations.

Readers skip a UTF-8 BOM at the start of a document. Both writers quote
fields beginning with U+FEFF so the first field keeps that character.

Each lookup validates and scans the input from the start. Use this API for
small documents and bound the input size in your application.

## Tests

Run unit tests directly with Luma:

```sh
luma test data/csv/tests/csv_test.lm
```

Run the integration suite from the repository root to compare debug and
release builds with Python's `csv` module:

```sh
python3 data/csv/tests/run.py
```
