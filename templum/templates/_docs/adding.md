## Adding a service

First decide whether it is a service or a part of one (see Subservices). Start with `uv run templum add service <name>`, or `<main>/<name>` for a part{% if kind == 'web' %} (`--no-router` when it has no HTTP){% endif %}. It makes the files with stubs and hints; follow the hints, then replace the docstring of each file with one line about what is in it. Fill in every `TODO`.

1. `{{ package }}/services/<name>/`: `schemas.py`, `exceptions.py`, `service.py`{% if kind != 'lib' %}, a migration if it stores data,{% else %},{% endif %} and `_repository.py` if it has queries of its own.
{% if kind == 'web' %}2. `router.py`, with the rights at its top.
3. Create it in `{{ package }}/setup.py` and register it, or pass a part to its main service; add the router in `{{ package }}/api.py`.
4. Tests.
{%- elif kind == 'cli' %}2. Create it in `{{ package }}/setup.py` and register it, or pass a part to its main service.
3. A command in `{{ package }}/cli/` that calls it.
4. Tests.
{%- else %}2. A line in the README: how an app creates it and what it needs.
3. Tests.
{%- endif %}
