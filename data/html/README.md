# HTML reader for Luma

Read elements, attributes and text from UTF-8 pages with Luma 0.10.11 or
later. The package is written in Luma and has no native dependencies. The
tests run on Linux x86-64. The consumer also runs on Linux ARM64 under QEMU.

```sh
luma install html@0.1.0
```

## Read a table

```ts
import * as html from "html";

function main() {
    const page = "<table><tr title='Mon'><td>Time<td><b>09</b>:30</table>";
    const doc = html.parse(page);
    if (doc.isEmpty()) { panic("unreadable page"); }
    const row = html.first(doc, html.root(), "tr");
    println(html.text(doc, html.child(doc, row, "td", 1)));
    println(html.attr(doc, row, "title") ?? "");
}
```

This prints `09:30` and `Mon`. The [complete example](examples/table.lm)
also finds a token by checking the `name` of successive `meta` elements.

Treat the document as a read-only vector. It retains the input string and
stores nodes in document order. A successful parse always includes the
root at index 0, even for an empty page. An empty vector signals failure.
Element and attribute names match without regard to ASCII case.

| Function | Result |
| --- | --- |
| `root()` | The document root |
| `first(doc, parent, tag)` | First matching descendant, excluding the parent |
| `next(doc, parent, previous, tag)` | Next matching descendant after the previous index, including matches nested inside it |
| `child(doc, parent, tag, index)` | Zero-based match among direct children with that tag |
| `text(doc, node)` | Descendant text in order, or `""` for an invalid node |
| `attr(doc, node, name)` | First matching value, `""` for a boolean attribute or `null` if absent or invalid |

Searches return `-1` for a missing element or invalid index. Use `next`
to continue a search within the same parent. Text preserves whitespace,
including the contents of scripts and styles. It inserts no separators or
line breaks between tags.

## Reuse buffers

Initialize `let doc = html.parse("");` once. For each page, call
`html.read(page, doc)` to replace its contents. This returns `ok(nodeCount)`
or clears the vector and returns one of the following errors. Previous
node indices become invalid.

| Code | Reason |
| --- | --- |
| `-1` | Input exceeds 2 MiB (2,097,152 bytes) |
| `-2` | More than 64 nested elements, counting implied elements |
| `-3` | More than 131,072 nodes, including root, implied elements and text |
| `-4` | Invalid UTF-8 |

For repeated extraction, use `let out = Vec<u8>.new();` and call
`html.readText(doc, node, out)` or `html.readAttr(doc, node, name, out)`.
Both clear the vector and return `ok(byteCount)` with decoded UTF-8 bytes
and no trailing NUL. An invalid node returns `err(-1)`. An absent attribute
returns `err(-2)`. Either error leaves the output empty. These functions
use temporary storage and avoid allocating a new string for every field.
See the [buffer tests](tests/consumer.lm) for a working example.

### Read a response body

With [httpclient](../../network/httpclient/), use a response limit such as
`client.limits(3, 2097152)` with `getWithin`. Check the returned HTTP status
before processing the body. For an uncompressed UTF-8 response, convert the
body vector to a page with this helper. Reject embedded NUL bytes before
conversion because a Luma string ends at the first NUL.

```ts
function pageString(body: Vec<u8>): str? {
    if (body.len() > 2097152) { return null; }
    let page = StringBuilder.new();
    for (const i of 0..body.len()) {
        if (body[i] == 0) { return null; }
        page.appendByte(body[i]);
    }
    return page.toString();
}
```

Pass the non-null result to `html.read` for UTF-8 validation and parsing.

## Supported markup

- Start and end tags, void elements, quoted and unquoted attributes,
  comments and declarations. Comments and declarations are skipped.
- Implied `tbody` and `tr` inside tables. New cells, rows, sections,
  paragraphs, list items and options can close earlier ones. Common block
  starts also close an open paragraph.
- Raw text in `script` and `style`. In `title` and `textarea`, markup stays
  literal and character references are decoded.
- Semicolon-terminated decimal and hexadecimal references and the 252
  HTML 4 names plus `apos`, `AMP`, `LT`, `GT`, `QUOT`, `COPY` and `REG`.
  Names are case-sensitive and use binary search. Unknown names and
  incomplete references remain literal. Null, surrogates and out-of-range
  numeric values become U+FFFD.

Parsing is iterative. Each end tag examines at most 64 open elements.
Unmatched closing tags are ignored. An unfinished tag or comment at
the end of a page is dropped. Broken markup can produce a different tree
from a browser. The reader leaves misplaced table content in place and
does no script execution, resource loading, rendering or sanitization.
Treat extracted values as untrusted when writing them to another format.

## Test

Run `python3 data/html/tests/run.py` from the repository root. The script
installs the package into a fresh project and tests both debug and release
builds against the example, all named references, malformed inputs and
resource limits. Use `--catalog` after publication to check the catalog pin
and offline lockfile restoration.
