import pytest

from templum import CurrentSettings, fixed_settings


@pytest.mark.asyncio
async def test_fixed_settings_stay_the_same() -> None:
    get_limit: CurrentSettings[int] = fixed_settings(3)

    assert await get_limit() == 3
