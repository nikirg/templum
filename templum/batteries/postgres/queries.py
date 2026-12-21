from typing import Literal

from llmcast import BaseTemplate


# A statement is the docstring of its template: names are quoted in it, values
# go in as numbered parameters ($1, $2…) in the order the template lists them.
class LockName(BaseTemplate):
    """SELECT pg_advisory_xact_lock(hashtext($1))"""


class CreateRowTable(BaseTemplate):
    """CREATE TABLE IF NOT EXISTS "{{ table | replace('"', '""') }}" (
        id text PRIMARY KEY,
        position bigserial,
        data jsonb NOT NULL
    )"""

    table: str


class CreateRowIndex(BaseTemplate):
    """CREATE INDEX IF NOT EXISTS "{{ (table ~ '_data') | replace('"', '""') }}"
    ON "{{ table | replace('"', '""') }}" USING gin (data jsonb_path_ops)"""

    table: str


class SelectRow(BaseTemplate):
    """SELECT data FROM "{{ table | replace('"', '""') }}" WHERE id = $1"""

    table: str


class InsertRow(BaseTemplate):
    """INSERT INTO "{{ table | replace('"', '""') }}" (id, data)
    VALUES ($1, $2::jsonb)
    ON CONFLICT (id) DO NOTHING
    RETURNING true"""

    table: str


class ReplaceRow(BaseTemplate):
    """INSERT INTO "{{ table | replace('"', '""') }}" (id, data)
    VALUES ($1, $2::jsonb)
    ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data"""

    table: str


class DeleteRow(BaseTemplate):
    """DELETE FROM "{{ table | replace('"', '""') }}" WHERE id = $1"""

    table: str


# How a field of ``where`` is matched: "contains" takes the field nested in a
# document (equality for a scalar, uses the GIN index); "equals" takes the path
# and the value (a list or an object, where containment is not equality).
type FieldMatch = Literal["contains", "equals"]


class FindRows(BaseTemplate):
    """SELECT data FROM "{{ table | replace('"', '""') }}"
    {%- set parameter = namespace(number=0) %}
    {%- for match in matches %}
    {{ "WHERE" if loop.first else "AND" }}
    {%- if match == "contains" %}{% set parameter.number = parameter.number + 1 %}
        data @> ${{ parameter.number }}::jsonb
    {%- else %}{% set parameter.number = parameter.number + 2 %}
        data #> ${{ parameter.number - 1 }} = ${{ parameter.number }}::jsonb
    {%- endif %}
    {%- endfor %}
    ORDER BY
    {%- if order_by %}{% set parameter.number = parameter.number + 1 %}
    {%- set field = "data #> $" ~ parameter.number %}
    {%- set direction = " DESC" if descending else "" %}
        CASE WHEN jsonb_typeof({{ field }}) = 'string'
            THEN ({{ field }} #>> '{}') COLLATE "C" END{{ direction }},
        {{ field }}{{ direction }},
    {%- endif %}
        position
    {%- if limit %}{% set parameter.number = parameter.number + 1 %}
    LIMIT ${{ parameter.number }}
    {%- endif %}
    {%- if offset %}{% set parameter.number = parameter.number + 1 %}
    OFFSET ${{ parameter.number }}
    {%- endif %}"""

    table: str
    matches: list[FieldMatch]
    order_by: bool
    descending: bool
    limit: bool
    offset: bool


class CreateOutputTable(BaseTemplate):
    """CREATE TABLE IF NOT EXISTS "{{ table | replace('"', '""') }}" (
        position bigserial PRIMARY KEY,
        run_id uuid NOT NULL,
        item jsonb NOT NULL
    )"""

    table: str


class CreateOutputIndex(BaseTemplate):
    """CREATE INDEX IF NOT EXISTS "{{ (table ~ '_run_id') | replace('"', '""') }}"
    ON "{{ table | replace('"', '""') }}" (run_id, position)"""

    table: str


class AppendOutput(BaseTemplate):
    """INSERT INTO "{{ table | replace('"', '""') }}" (run_id, item)
    VALUES ($1, $2::jsonb)"""

    table: str


class ReadOutput(BaseTemplate):
    """SELECT item FROM "{{ table | replace('"', '""') }}"
    WHERE run_id = $1
    ORDER BY position
    OFFSET $2"""

    table: str
