## Testing

* Repositories, queues and services over them are tested on the real storage, Postgres or another: it is their queries that have to be right. Every query returning a model has a test.
* Outside systems are replaced by fakes passed to `__init__`.
{% if kind == 'web' %}* Every route with rights has a test that another user is refused.
{% elif kind == 'cli' %}* Commands are tested with `typer.testing.CliRunner`: options, messages, exit codes. The logic is tested on the services.
{% endif %}* Loops are tested by what they do in the end, not by calling private methods.
