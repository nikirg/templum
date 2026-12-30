import pytest

from templum import BaseService, DependencySetup


class Recorded(BaseService):
    def __init__(self, name: str, calls: list[str], fails_on: str = "") -> None:
        self._name = name
        self._calls = calls
        self._fails_on = fails_on

    async def init(self) -> None:
        self._record("init")

    async def dispose(self) -> None:
        self._record("dispose")

    def _record(self, call: str) -> None:
        if call == self._fails_on:
            raise OSError(f"{self._name} cannot {call}")
        self._calls.append(f"{call} {self._name}")


class Pool(Recorded): ...


class Service(Recorded): ...


class Bot(Recorded): ...


class AppSetup(DependencySetup):
    def __init__(self, *dependencies: BaseService) -> None:
        for dependency in dependencies:
            self.register(dependency)


@pytest.mark.asyncio
async def test_dependencies_are_disposed_in_the_reverse_order_of_init() -> None:
    calls: list[str] = []
    setup = AppSetup(Pool("pool", calls), Service("service", calls))

    await setup.init()
    await setup.dispose()

    assert calls == ["init pool", "init service", "dispose service", "dispose pool"]


@pytest.mark.asyncio
async def test_failed_init_disposes_only_what_was_initialized() -> None:
    calls: list[str] = []
    setup = AppSetup(
        Pool("pool", calls),
        Service("service", calls, fails_on="init"),
        Bot("bot", calls),
    )

    with pytest.raises(OSError, match="service cannot init"):
        await setup.init()

    assert calls == ["init pool", "dispose pool"]


@pytest.mark.asyncio
async def test_failed_dispose_does_not_leave_the_rest_open() -> None:
    calls: list[str] = []
    setup = AppSetup(Pool("pool", calls), Service("service", calls, fails_on="dispose"))
    await setup.init()

    with pytest.raises(ExceptionGroup) as raised:
        await setup.dispose()

    assert [str(error) for error in raised.value.exceptions] == [
        "service cannot dispose"
    ]
    assert calls[-1] == "dispose pool"


def test_dependency_is_found_only_under_the_type_it_is_registered_as() -> None:
    pool = Pool("pool", [])
    setup = AppSetup()
    setup.register(pool, as_type=Recorded)

    assert setup.get(Recorded) is pool
    with pytest.raises(LookupError, match="Pool is not registered in AppSetup"):
        setup.get(Pool)


def test_register_refuses_a_second_dependency_of_the_type() -> None:
    with pytest.raises(ValueError, match="Pool is already registered"):
        AppSetup(Pool("first", []), Pool("second", []))


def test_register_refuses_a_type_the_dependency_does_not_have() -> None:
    with pytest.raises(TypeError, match="Pool is not a Service"):
        AppSetup().register(Pool("pool", []), as_type=Service)


def test_setups_do_not_share_dependencies() -> None:
    AppSetup(Pool("pool", []))

    with pytest.raises(LookupError):
        AppSetup().get(Pool)


@pytest.mark.asyncio
async def test_setup_runs_everything_inside_async_with() -> None:
    calls: list[str] = []

    with pytest.raises(OSError, match="failed"):
        async with AppSetup(Pool("pool", calls)) as setup:
            calls.append("work")
            assert setup.get(Pool)
            raise OSError("failed")

    assert calls == ["init pool", "work", "dispose pool"]


class Store[T](BaseService):
    """A generic service: one is made for each kind of what it keeps."""


class Note: ...


class Photo: ...


def test_generic_services_are_told_apart_by_what_they_are_made_of() -> None:
    notes, photos = Store[Note](), Store[Photo]()
    setup = AppSetup(notes, photos)

    assert setup.get(Store[Note]) is notes
    assert setup.get(Store[Photo]) is photos
    with pytest.raises(ValueError, match=r"Store\[Note\] is already registered"):
        setup.register(Store[Note]())
    with pytest.raises(LookupError, match=r"Store\[int\] is not registered"):
        setup.get(Store[int])


def test_a_generic_service_is_found_by_its_class_when_it_is_the_only_one() -> None:
    notes = Store[Note]()
    setup = AppSetup(notes)

    assert setup.get(Store) is notes
    setup.register(Store[Photo]())
    with pytest.raises(LookupError, match="Store is registered 2 times"):
        setup.get(Store)


def test_a_generic_service_made_without_its_parameters_is_known_by_its_class() -> None:
    store = Store()
    setup = AppSetup(store)

    assert setup.get(Store) is store
    with pytest.raises(ValueError, match="Store is already registered"):
        setup.register(Store())
