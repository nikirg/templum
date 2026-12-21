from uuid import uuid4

import pytest
from pydantic import ValidationError

from templum import Author, DomainEntity


class Claim(DomainEntity):
    claim_id: str
    patient_name: str


def test_entity_field_on_class_yields_field_name() -> None:
    assert Claim.patient_name == "patient_name"


@pytest.mark.parametrize("name", ["missing"])
def test_unknown_class_attribute_still_raises(name: str) -> None:
    with pytest.raises(AttributeError):
        getattr(Claim, name)


def test_entity_instance_keeps_field_values() -> None:
    claim = Claim(claim_id="c-1", patient_name="Ann")

    assert claim.patient_name == "Ann"


def test_author_of_run() -> None:
    run_id = uuid4()

    author = Author.of_run(run_id, "CheckNewClaim")

    assert author.run_id == run_id
    assert author.handler_class == "CheckNewClaim"


@pytest.mark.parametrize(
    "origins",
    [{}, {"user_id": "u-1", "trigger": "nightly"}],
    ids=["none", "two"],
)
def test_author_requires_exactly_one_origin(origins: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        Author.model_validate(origins)


def test_a_field_cannot_hide_the_entity_name() -> None:
    with pytest.raises(TypeError, match="entity_name"):

        class Subscription(DomainEntity):
            entity_name: str
