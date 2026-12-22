from typing import Literal

from llmcast import BaseTemplate
from pydantic import BaseModel, Field


# A statement is the docstring of its template: names are quoted in it, values
# go in as numbered parameters ($1, $2…) in the order the template lists them.
class SelectRow(BaseTemplate):
    """SELECT {% for column in columns %}"{{ column | replace('"', '""') }}"{{ ", " if not loop.last }}{% endfor %}
    FROM "{{ table | replace('"', '""') }}" WHERE id = $1"""

    table: str
    columns: list[str]


class InsertRow(BaseTemplate):
    """INSERT INTO "{{ table | replace('"', '""') }}"
    ({% for column in columns %}"{{ column | replace('"', '""') }}"{{ ", " if not loop.last }}{% endfor %})
    VALUES ({% for column in columns %}${{ loop.index }}{{ ", " if not loop.last }}{% endfor %})
    ON CONFLICT (id) DO NOTHING
    RETURNING true"""

    table: str
    columns: list[str]


class ReplaceRow(BaseTemplate):
    """INSERT INTO "{{ table | replace('"', '""') }}"
    ({% for column in columns %}"{{ column | replace('"', '""') }}"{{ ", " if not loop.last }}{% endfor %})
    VALUES ({% for column in columns %}${{ loop.index }}{{ ", " if not loop.last }}{% endfor %})
    ON CONFLICT (id) DO UPDATE SET
    {%- for column in columns if column != "id" %}
        "{{ column | replace('"', '""') }}" = EXCLUDED."{{ column | replace('"', '""') }}"{{ "," if not loop.last }}
    {%- else %}
        id = EXCLUDED.id
    {%- endfor %}"""

    table: str
    columns: list[str]


class DeleteRow(BaseTemplate):
    """DELETE FROM "{{ table | replace('"', '""') }}" WHERE id = $1"""

    table: str


class DeleteRows(BaseTemplate):
    """DELETE FROM "{{ table | replace('"', '""') }}" WHERE id = ANY($1::{{ id_type }}[])"""

    table: str
    id_type: str


class ValueLocation(BaseModel):
    """A column, or with ``path`` (the number of its parameter) a value
    inside a json column."""

    column: str
    path: int | None = None
    text: bool = False  # a text column: ordered byte by byte, as Python does


# How a field of ``where`` is matched, ``value`` being the number of its
# parameter: "equals", "is_null", "any" (one of a list) and "before" (less
# than; null never is) for any column; "holds" for an array column holding
# the value; "contains" for a json column
# containing the value (nested along a path; uses the gin index); "json_null",
# "json_equals" and "json_any" for a value at ``location.path``.
type Match = Literal[
    "equals",
    "is_null",
    "any",
    "before",
    "holds",
    "contains",
    "json_null",
    "json_equals",
    "json_any",
]


class Condition(BaseModel):
    location: ValueLocation
    match: Match
    value: int | None = None
    type: str = ""  # the Postgres type of the column, for "any" and "holds"


class FindRows(BaseTemplate):
    """
    {%- macro place(location) -%}
    "{{ location.column | replace('"', '""') }}"{% if location.path %} #> ${{ location.path }}{% endif %}
    {%- endmacro -%}
    SELECT
    {%- if select == "rows" %} {% for column in columns %}"{{ column | replace('"', '""') }}"{{ ", " if not loop.last }}{% endfor %}
    {%- elif select == "count" %} count(*)
    {%- else %} {{ place(group_by) }} AS value, count(*) AS n
    {%- endif %}
    FROM "{{ table | replace('"', '""') }}"
    {%- for condition in conditions %}
    {{ "WHERE" if loop.first else "AND" }}
    {%- set location = place(condition.location) %}
    {%- if condition.match == "equals" %} {{ location }} = ${{ condition.value }}
    {%- elif condition.match == "is_null" %} {{ location }} IS NULL
    {%- elif condition.match == "before" %} {{ location }} < ${{ condition.value }}
    {%- elif condition.match == "any" %} {{ location }} = ANY(${{ condition.value }}::{{ condition.type }}[])
    {%- elif condition.match == "holds" %} {{ location }} @> ARRAY[${{ condition.value }}::{{ condition.type }}]
    {%- elif condition.match == "contains" %} {{ location }} @> ${{ condition.value }}::jsonb
    {%- elif condition.match == "json_null" %} coalesce({{ location }}, 'null'::jsonb) = 'null'::jsonb
    {%- elif condition.match == "json_equals" %} {{ location }} = ${{ condition.value }}::jsonb
    {%- else %} {{ location }} = ANY(${{ condition.value }}::jsonb[])
    {%- endif %}
    {%- endfor %}
    {%- if select == "count_by" %}
    GROUP BY 1
    {%- elif select == "rows" %}
    ORDER BY
    {%- if order_by %}
    {%- set order = place(order_by) %}
    {%- set direction = " DESC" if descending else "" %}
    {%- if order_by.path %}
        CASE WHEN jsonb_typeof({{ order }}) = 'string'
            THEN ({{ order }} #>> '{}') COLLATE "C" END{{ direction }},
        {{ order }}{{ direction }},
    {%- elif order_by.text %}
        {{ order }} COLLATE "C"{{ direction }},
    {%- else %}
        {{ order }}{{ direction }},
    {%- endif %}
    {%- endif %}
        id
    {%- if limit %}
    LIMIT ${{ limit }}
    {%- endif %}
    {%- if offset %}
    OFFSET ${{ offset }}
    {%- endif %}
    {%- endif %}"""

    table: str
    conditions: list[Condition]
    columns: list[str] = Field(default_factory=list)  # selected rows
    select: Literal["rows", "count", "count_by"] = "rows"
    group_by: ValueLocation | None = None
    order_by: ValueLocation | None = None
    descending: bool = False
    limit: int | None = None  # the number of the parameter
    offset: int | None = None  # the number of the parameter


class FindConstraint(BaseTemplate):
    """SELECT true FROM pg_constraint WHERE conname = $1"""


class AppendOutput(BaseTemplate):
    """INSERT INTO "{{ table | replace('"', '""') }}" (run_id, item)
    VALUES ($1, $2)"""

    table: str


class DeleteOutput(BaseTemplate):
    """DELETE FROM "{{ table | replace('"', '""') }}" WHERE run_id = ANY($1::uuid[])"""

    table: str


class ReadOutput(BaseTemplate):
    """SELECT item FROM "{{ table | replace('"', '""') }}"
    WHERE run_id = $1
    ORDER BY position
    OFFSET $2"""

    table: str
