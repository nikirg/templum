## Background work

* Background work is a `BackgroundLoop` of the service. Never use `asyncio.create_task` for it: such a task dies silently on its first error.
* The function sleeps when there is nothing to do.
* Work that must not be lost goes through a queue, a private `PostgresQueue(pool, Message)` of the service: `push` in the transaction with the data, `ack` after the work. Work that may take longer than `hidden_for` calls `heartbeat` meanwhile. For another broker inherit `BaseQueue`.
* Long work that a person waits for, cancels, retries or looks through is a task, not a message (`templum.batteries.services.tasks`). Every kind of work has a model `IndexDocument` that says what to work on, a `TaskService[IndexDocument]` and a table and a queue `index_document_tasks`. A method of the service the work belongs to does it, `async def index(self, task: Task[IndexDocument]) -> None`: no class of a task service or of a handler is written.
* A service adds a task with `await self._index_document_task_service.add(Task(body=IndexDocument(...)))`, in the transaction with the data.
* That method returns when done and raises when failed. A cancel stops it with `asyncio.CancelledError`: never swallow it. After a restart or a crash it runs again from the start.
* In the setup create `TaskService[IndexDocument](PostgresRepository(pool, Task[IndexDocument]), PostgresQueue(pool, Task[IndexDocument]), concurrency=2)`, each part in a variable of its own, before the services that add tasks, call `index_document_task_service.register(document_service.index)` once the service exists, and register it in the setup after them. A service takes it as `TaskService[IndexDocument]`, and a route asks for it so: `DependencyInjector.provide(TaskService[IndexDocument])`.{% if kind == 'web' %} It checks no rights: the router of the service checks whose task it is.{% endif %}
* Tasks by status or by user are queries of the project: an `IndexDocumentTaskRepository(PostgresRepository[Task[IndexDocument]])` with its own SQL.
* A queue and a Redis store are named after the title of their model, like a table. One model is one queue and one store: for a second one make another model. Before renaming a message let its queue run empty: messages under the old name are read by nobody. `uv run templum check` finds names used twice.
* A message may come twice: processing it again must do no harm.
* IO only. A computation of more than a few milliseconds goes to `asyncio.to_thread` or a separate process.
* Every process runs its own loops. What only one may do at a time takes a lock (`BaseLocks`).
* Work on a schedule is a `BaseScheduledTask` given to `SchedulerService`: it calls a service and holds no logic itself. Long work it pushes to a queue.
