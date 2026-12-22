"""Entities in several databases: runs stay in one, references between
databases are checked at write, owned entities follow after commit."""

import asyncio
from datetime import timedelta

import pytest

from templum import (
    Author,
    DomainEntity,
    EntityHandler,
    EntityService,
    ExpiringMemoryDatabase,
    MemoryDatabase,
    MemoryRunOutputStore,
    OwnedBy,
    Ref,
    ReferenceViolation,
    Repository,
    Retention,
    RunContext,
    RunService,
)

USER = Author(user_id="u-1")


class Chat(DomainEntity):
    title: str


class Typing(DomainEntity, retention=Retention(keep=timedelta(seconds=10))):
    chat_id: OwnedBy[Chat]
    user: str


class Pulse(DomainEntity, retention=Retention(keep=timedelta(milliseconds=50))):
    user: str


class Presence(DomainEntity, retention=Retention(keep=timedelta(minutes=5))):
    chat_id: Ref[Chat] | None = None


class Message(DomainEntity):
    chat_id: OwnedBy[Chat]


class Reaction(DomainEntity, retention=Retention(keep=timedelta(minutes=1))):
    message_id: OwnedBy[Message]


def services() -> tuple[
    RunService, EntityService[Chat], EntityService[Typing], EntityService[Presence]
]:
    main = MemoryDatabase()
    hot = ExpiringMemoryDatabase()
    runs = RunService(main, MemoryRunOutputStore())
    return (
        runs,
        EntityService(Repository(Chat, main, runs)),
        EntityService(Repository(Typing, hot, runs)),
        EntityService(Repository(Presence, hot, runs)),
    )


@pytest.mark.asyncio
async def test_a_reference_to_another_database_is_checked_at_write() -> None:
    _, chats, typing, presence = services()
    chat = (await chats.create(Chat(title="ops"), USER)).item

    await typing.create(Typing(chat_id=chat.id, user="ann"), USER)
    with pytest.raises(ReferenceViolation):
        await typing.create(Typing(chat_id=Chat(title="x").id, user="ann"), USER)
    online = (await presence.create(Presence(), USER)).item
    with pytest.raises(ReferenceViolation):
        await presence.update_fields(online.id, {"chat_id": Chat(title="x").id}, USER)

    assert await typing.count() == 1


@pytest.mark.asyncio
async def test_rows_expire_by_themselves() -> None:
    runs = RunService(MemoryDatabase(), MemoryRunOutputStore())
    pulses = EntityService(Repository(Pulse, ExpiringMemoryDatabase(), runs))
    await pulses.create(Pulse(user="ann"), USER)
    await asyncio.sleep(0.06)

    assert await pulses.count() == 0


@pytest.mark.asyncio
async def test_owned_entities_in_another_database_go_after_the_owner() -> None:
    _, chats, typing, _ = services()
    chat = (await chats.create(Chat(title="ops"), USER)).item
    other = (await chats.create(Chat(title="dev"), USER)).item
    for user in ("ann", "bob"):
        await typing.create(Typing(chat_id=chat.id, user=user), USER)
    await typing.create(Typing(chat_id=other.id, user="ann"), USER)

    await chats.delete(chat.id, USER)

    assert [t.chat_id for t in await typing.find()] == [other.id]


@pytest.mark.asyncio
async def test_owned_entities_go_after_the_commit_of_an_outer_transaction() -> None:
    _, chats, typing, _ = services()
    chat = (await chats.create(Chat(title="ops"), USER)).item
    await typing.create(Typing(chat_id=chat.id, user="ann"), USER)

    async with chats.transaction():
        await chats.delete(chat.id, USER)
        assert await typing.count() == 1
    for _ in range(100):
        if await typing.count() == 0:
            break
        await asyncio.sleep(0.001)

    assert await typing.count() == 0


@pytest.mark.asyncio
async def test_entities_the_database_deletes_take_theirs_along() -> None:
    main = MemoryDatabase()
    runs = RunService(main, MemoryRunOutputStore())
    chats = EntityService(Repository(Chat, main, runs))
    messages = EntityService(Repository(Message, main, runs))
    reactions = EntityService(Repository(Reaction, ExpiringMemoryDatabase(), runs))

    class SeeMessage(EntityHandler[Message, None], on_created=True):
        async def run(self, entity_snapshot: Message, context: RunContext) -> None:
            pass

    messages.register_handlers(background_handler=SeeMessage())
    chat = (await chats.create(Chat(title="ops"), USER)).item
    message = (await messages.create(Message(chat_id=chat.id), USER)).item
    await reactions.create(Reaction(message_id=message.id), USER)
    await runs.run_until_queue_empty()
    await runs.stop()
    assert (await runs.get_processing("message", message.id)).handlers != {}

    await chats.delete(chat.id, USER)

    assert await messages.count() == 0
    assert await reactions.count() == 0
    assert (await runs.get_processing("message", message.id)).handlers == {}


@pytest.mark.asyncio
async def test_a_failed_write_starts_no_runs() -> None:
    runs, chats, typing, _ = services()
    seen: list[str] = []

    class SeeTyping(EntityHandler[Typing, None], on_created=True):
        async def run(self, entity_snapshot: Typing, context: RunContext) -> None:
            seen.append(entity_snapshot.user)

    typing.register_handlers(background_handler=SeeTyping())
    chat = (await chats.create(Chat(title="ops"), USER)).item

    await typing.create(Typing(chat_id=chat.id, user="ann"), USER)
    with pytest.raises(ValueError):
        async with typing.transaction():
            await typing.create(Typing(chat_id=chat.id, user="bob"), USER)
            raise ValueError
    await runs.run_until_queue_empty()
    await runs.stop()

    assert seen == ["ann"]


def test_references_the_databases_cannot_keep_are_refused() -> None:
    main = MemoryDatabase()
    hot = ExpiringMemoryDatabase()
    runs = RunService(main, MemoryRunOutputStore())
    Repository(Presence, hot, runs)

    class Visit(DomainEntity):
        presence_id: Ref[Presence]

    class Draft(DomainEntity):
        chat_id: OwnedBy[Chat]

    with pytest.raises(TypeError, match="would outlive it"):
        Repository(Visit, main, runs)
    Repository(Draft, hot, runs)
    with pytest.raises(TypeError, match="give Draft a retention"):
        Repository(Chat, main, runs)


def test_runs_need_a_serializable_database() -> None:
    with pytest.raises(TypeError, match="serializable"):
        RunService(ExpiringMemoryDatabase(), MemoryRunOutputStore())


def test_a_database_that_expires_rows_takes_only_simple_retention() -> None:
    runs = RunService(MemoryDatabase(), MemoryRunOutputStore())

    class Closed(
        DomainEntity,
        retention=Retention(keep=timedelta(1), where={"status": "closed"}),
    ):
        status: str

    with pytest.raises(TypeError, match="without where"):
        Repository(Closed, ExpiringMemoryDatabase(), runs)
