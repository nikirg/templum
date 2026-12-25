## How to verify your work

Wrote a feature or a function? Run the check, then the tests:

```bash
uv run templum check
uv run pytest
```

The check comes first: it takes about a second, fixes what ruff and ty can fix, and names what is wrong with the layers. There is no need to run it after every small edit.
