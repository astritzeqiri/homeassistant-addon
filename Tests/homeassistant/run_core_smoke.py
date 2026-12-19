"""Exercise the connection contract inside a disposable Home Assistant Core container."""

import asyncio
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from aiohttp import ClientSession, ClientWSTimeout
from homeassistant import bootstrap, loader
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.core import HomeAssistant

CLIENT_ID = "https://app.example.org/oauth/client.json"


async def open_socket(client, base, access_token):
    socket = await client.ws_connect(f"{base}/api/websocket", timeout=ClientWSTimeout(ws_close=10))
    assert (await socket.receive_json(timeout=10))["type"] == "auth_required"
    await socket.send_json({"type": "auth", "access_token": access_token})
    assert (await socket.receive_json(timeout=10))["type"] == "auth_ok"
    return socket


async def command(socket, request_id, message_type, **fields):
    await socket.send_json({"id": request_id, "type": message_type, **fields})
    result = await socket.receive_json(timeout=10)
    assert result["id"] == request_id
    return result


async def test_core(config_path):
    hass = HomeAssistant(str(config_path))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    try:
        result = await bootstrap.async_from_config_dict(
            {"http": {"server_host": "127.0.0.1", "server_port": 8123}, "api": {}, "auth": {}, "websocket_api": {}},
            hass,
        )
        assert result is hass
        await hass.async_start()
        flow = await hass.config_entries.flow.async_init("home_live_activities", context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()

        user = await hass.auth.async_create_user("Fixture user", group_ids=[GROUP_ID_USER])
        outsider = await hass.auth.async_create_user("Other fixture", group_ids=[GROUP_ID_USER])
        refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
        outsider_refresh = await hass.auth.async_create_refresh_token(outsider, CLIENT_ID)
        outsider_access = hass.auth.async_create_access_token(outsider_refresh)
        base = "http://127.0.0.1:8123"

        async with ClientSession() as client:
            async with client.get(f"{base}/.well-known/oauth-authorization-server") as response:
                assert response.status == 200
                assert "S256" in (await response.json())["code_challenge_methods_supported"]
            fields = {"grant_type": "refresh_token", "client_id": CLIENT_ID, "refresh_token": refresh.token}
            async with client.post(f"{base}/auth/token", data=fields) as response:
                assert response.status == 200
                access = (await response.json())["access_token"]
            async with client.get(f"{base}/api/config", headers={"Authorization": f"Bearer {access}"}) as response:
                assert response.status == 200
                assert {"version", "time_zone", "location_name"} <= (await response.json()).keys()

            reference = await open_socket(client, base, access)
            candidate = await open_socket(client, "http://localhost:8123", access)
            unrelated = await open_socket(client, base, outsider_access)
            assert (await command(candidate, 1, "auth/current_user"))["result"]["id"] == user.id
            proof = (await command(reference, 1, "home_live_activities/create_endpoint_proof"))["result"]
            proof_id = proof["proof_id"]
            assert not (await command(unrelated, 1, "home_live_activities/consume_endpoint_proof", proof_id=proof_id))["success"]
            consumed = await command(candidate, 2, "home_live_activities/consume_endpoint_proof", proof_id=proof_id)
            assert consumed["result"]["value"] == proof["value"]
            assert not (await command(candidate, 3, "home_live_activities/consume_endpoint_proof", proof_id=proof_id))["success"]

            entity_id = "sensor.phase_two_fixture"
            hass.states.async_set(entity_id, "12", {"friendly_name": "Fixture", "old": True})
            subscribed = await command(candidate, 4, "subscribe_entities", entity_ids=[entity_id])
            assert subscribed["success"]
            snapshot = await candidate.receive_json(timeout=10)
            assert snapshot["event"]["a"][entity_id]["s"] == "12"
            hass.states.async_set(entity_id, "16", {"friendly_name": "Fixture", "unit": "min"})
            delta = (await candidate.receive_json(timeout=10))["event"]["c"][entity_id]
            assert delta["+"]["s"] == "16" and delta["-"]["a"] == ["old"]
            hass.states.async_remove(entity_id)
            assert (await candidate.receive_json(timeout=10))["event"]["r"] == [entity_id]
            for socket in (reference, candidate, unrelated):
                await socket.close()

            async with client.post(f"{base}/auth/revoke", data={"token": refresh.token}) as response:
                assert response.status == 200
            async with client.post(f"{base}/auth/token", data=fields) as response:
                assert response.status == 400
                assert (await response.json())["error"] == "invalid_grant"
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    with TemporaryDirectory() as working:
        path = Path(working)
        copytree("/verification-integration", path / "custom_components/home_live_activities", ignore=lambda _, paths: [name for name in paths if name == "__pycache__"])
        asyncio.run(test_core(path))
        print("Core OAuth metadata, refresh/revocation, authenticated REST, endpoint proof and state streaming passed.")
