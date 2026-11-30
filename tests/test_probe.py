import asyncio

from app.services.probe import simulate_device_probe


def test_simulated_probe():
    result = asyncio.run(simulate_device_probe("device-1"))

    assert result == {
        "device_id": "device-1",
        "reachable": True,
        "simulated": True,
    }
