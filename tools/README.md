# tools

`gen_doctypes.py` holds the DocType definitions in compact form and writes a tar stream.
It only needs the Python standard library; run it anywhere Python is available (the dev
machine has none, so it is run on the server) and extract into the repo root:

```bash
ssh sibbcs 'python3 -I -' < tools/gen_doctypes.py > /tmp/dt.tar
tar -x --skip-old-files -f /tmp/dt.tar          # creates missing controller stubs only
tar -x -f /tmp/dt.tar --wildcards '*.json'      # refreshes every DocType JSON
```

Bump `MODIFIED` in the script whenever a spec changes.
