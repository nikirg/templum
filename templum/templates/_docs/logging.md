## Logging

Use the standard `logging`: `logger = logging.getLogger(__name__)`.{% if kind == 'cli' %} What the person has to see is printed by the command with `typer.echo`.{% elif kind == 'lib' %} The app decides where the log goes: a library adds no handlers.{% endif %}
