## Integrations

The code of a project is of two kinds. A **service** is business logic: it decides. An **integration** is the way to something outside of the process, such as a payer portal, a model or a mail server: it decides nothing. `ClaimService` knows when to submit a claim and what a refusal means, `PayerPortalClient` knows how to say it to the portal.

With one implementation, as most are:

```text
{{ package }}/integrations/<name>/
├── client.py         <Name>Client: one method for each call
├── schemas.py        what is sent and what comes back
├── exceptions.py     <Name>Unavailable and other errors
└── config.py         address, token, timeout
```

With several, what services see is outside of `impl/`, and what it is done with is inside:

```text
{{ package }}/integrations/connectors/
├── base.py           the interface
├── schemas.py
├── exceptions.py
├── registry.py       finds the implementation, when it is chosen while the app runs
└── impl/
    ├── s3.py
    └── sharepoint/   a folder when one file is not enough
```

* Start with `uv run templum add integration <name>`, and fill in its stubs in the same way as those of a service.
* It is named after what it is for, not after the product behind it: `external_search`, with `impl/mediawiki.py`.
* An interface is written only when there is a second implementation. A fake of the tests is not one: it inherits the client.
* {% if kind != 'lib' %}Only `{{ package }}/setup.py`{% else %}Only the app that uses the library{% endif %} and the `registry.py` of the folder import from `impl/`. `templum check` refuses the rest.
* It has no router, no repository and no rights, and it knows no service.
* Nothing of the outside system leaves it: no HTTP statuses, no raw answers, no errors of its library.
* The setup creates and registers it and passes it to services. A connection is opened in `init` and closed in `dispose`.
* Every request has a timeout.
* What works inside the process, such as a parser of files, is no integration but a part of the service that uses it. With several implementations it has the same shape: `base.py` and `impl/`.
* Fakes are in `tests/fakes/`, never in `{{ package }}/`.

The batteries of templum are laid out in the same way: `templum.batteries.services` and `templum.batteries.integrations`.

```python
from templum.batteries.integrations.connections.postgres import PostgresPool
from templum.batteries.integrations.object_storage.impl.s3 import S3ObjectStorage
from templum.batteries.integrations.queues.impl.postgres import PostgresQueue
from templum.batteries.integrations.repositories.impl.postgres import PostgresRepository
from templum.batteries.services.users import UserService
```
