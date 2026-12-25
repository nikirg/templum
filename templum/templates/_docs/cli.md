## What this project is

A command line tool on the `templum` runtime. All logic is in **services**; each service has a folder of its own with everything about it. Commands only call them.

```text
cli/<command>.py → service.py      options, messages, exit codes
service.py  → _repository.py, ...  private parts
service.py  → another service      through its public methods only
```

All rules below are **required** unless marked as a default.

{% include "_docs/verify.md" %}
---

## Project Structure

```text
app/
├── setup.py          creates and registers everything
├── config.py         settings
├── cli/
│   ├── main.py       every command, one per line
│   └── hello.py      one command per module
├── integrations/<name>/   ways to outside systems
└── services/<name>/
    ├── schemas.py        models the service takes and returns
    ├── exceptions.py     errors of the service
    ├── service.py        logic
    ├── _repository.py    queries of its own to our data: Postgres, Qdrant, ClickHouse, Redis, S3
    ├── _<part>.py        any other private part
    └── <part>/           a subservice, with the same files
migrations/           changes of the database schema, if there is one
tests/
```

* A service has only the files it needs.
* A module with a leading underscore is private: only its own folder imports it.
* `app/` itself holds only `setup.py` and `config.py`. What several parts use belongs to one of them: a model to the service whose data it is, and an integration takes plain values or models of its own.

---

## Commands

```python
def import_claims(
    file: Path = typer.Argument(..., help="A CSV file of claims."),
) -> None:
    """Import claims from FILE."""
    try:
        count = asyncio.run(_import(file))
    except WrongFile as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Imported: {count}")


async def _import(file: Path) -> int:
    async with AppSetup(Config()) as setup:
        return await setup.get(ClaimService).import_file(file)
```

* A command is a function in its own module of `app/cli/`, listed in `app/cli/main.py`: `app.command()(import_claims)`.
* It validates its options, calls one service, and turns errors into messages and exit codes. No logic.
* The setup is created inside the command, so that `--help` needs no settings.
