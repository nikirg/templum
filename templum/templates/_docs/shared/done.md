## Definition of Done

The task is done when both pass:

```bash
uv run templum check
uv run pytest
```

`templum check` runs ruff, ty and the rules of this guide that can be checked: layers, private modules, SQL outside repositories, names used twice. What ruff and ty can fix it fixes itself: never do that by hand, run the command first. Fix the errors that are left, do not work around them. A `warning` fails nothing. `added but not written` and `not finished` name a service or integration with stubs or `TODO` left: finish it if it is part of your task, otherwise tell the engineer. Other warnings mark places that are often a sign of mixed layers, such as a call of `super()`. Look at such a place again; when it is right, end the line with `# templum: ok, <why it is needed>` and tell the engineer. Without a reason the warning stays; an error cannot be silenced.

Never report a task as done while one of them fails; if you cannot fix it, say so and show the output.
