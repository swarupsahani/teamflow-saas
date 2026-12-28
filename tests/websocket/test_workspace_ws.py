"""WebSocket tests with Channels WebsocketCommunicator verifying JWT auth & tenant isolation."""

from __future__ import annotations

import sys
import types

import pytest
from channels.layers import get_channel_layer
from channels.routing import URLRouter

from apps.notifications.routing import websocket_urlpatterns
from apps.notifications.services import tenant_group_name
from apps.notifications.ws_auth import JWTAuthMiddleware


def _ws_app():
    return JWTAuthMiddleware(URLRouter(websocket_urlpatterns))


def _make_communicator(application, path: str):
    # `channels.testing.__init__` eagerly imports `daphne.testing` even though
    # `WebsocketCommunicator` does not use Daphne (we serve ASGI via Gunicorn + Uvicorn).
    if "daphne.testing" not in sys.modules:
        daphne_mod = types.ModuleType("daphne")
        daphne_testing_mod = types.ModuleType("daphne.testing")
        daphne_testing_mod.DaphneProcess = object
        sys.modules.setdefault("daphne", daphne_mod)
        sys.modules["daphne.testing"] = daphne_testing_mod
    from channels.testing import WebsocketCommunicator

    return WebsocketCommunicator(application, path)


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_websocket_rejects_unauthenticated_client():
    communicator = _make_communicator(_ws_app(), "/ws/workspace/")
    connected, _subprotocol = await communicator.connect()
    assert connected is False


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_websocket_isolates_events_per_tenant(tenant_a, tenant_b):
    comm_a = _make_communicator(_ws_app(), f"/ws/workspace/?token={tenant_a['access_token']}")
    comm_b = _make_communicator(_ws_app(), f"/ws/workspace/?token={tenant_b['access_token']}")

    ok_a, _ = await comm_a.connect()
    ok_b, _ = await comm_b.connect()
    assert ok_a is True and ok_b is True

    welcome_a = await comm_a.receive_json_from()
    welcome_b = await comm_b.receive_json_from()
    assert welcome_a["data"]["tenant_id"] == str(tenant_a["tenant"].id)
    assert welcome_b["data"]["tenant_id"] == str(tenant_b["tenant"].id)

    # Broadcast ONLY to Tenant A using the active async event loop
    channel_layer = get_channel_layer()
    await channel_layer.group_send(
        tenant_group_name(tenant_a["tenant"].id),
        {"type": "workspace.event", "event": "task.created", "data": {"title": "Isolated Task"}},
    )

    msg_a = await comm_a.receive_json_from()
    assert msg_a["event"] == "task.created"
    assert msg_a["data"]["title"] == "Isolated Task"

    # Tenant B must receive nothing
    assert await comm_b.receive_nothing(timeout=0.2) is True

    await comm_a.disconnect()
    await comm_b.disconnect()
