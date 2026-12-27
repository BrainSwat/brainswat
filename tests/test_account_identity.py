"""Whose account an agent uses (F94): cut on its computer, sent only to a Broker that takes it, told to the operator alone."""

import asyncio
import json

import httpx
import pytest
from jsonschema import ValidationError

from ma_core.config import BrokerConfig, WorkerConfig, utc_now_iso
from ma_core.schemas import SchemaValidationError
from ma_core.serve import create_unified_app
from ma_worker.adapters.account import account_result, identity_from
from ma_worker.adapters.mock_adapter import MockAdapter
from ma_worker.daemon import WorkerDaemon
from ma_worker.joined_worker import JoinedWorker
from ma_worker.slots import Slots

WHOSE = identity_from(email="rita@example.com", plan="plus", organization="Example Ltd")


@pytest.mark.parametrize(("address", "shown"), [
    ("rita@example.com", "r***@example.com"), (" r@mail.example.com ", "r***@mail.example.com"),
    ("a@b@example.com", None), ("rita", None), ("rita <rita@example.com>", None), ("@example.com", None), (None, None),
])
def test_an_address_is_cut_or_left_out(address, shown):
    assert identity_from(email=address).get("email") == shown


def test_the_broker_refuses_a_whole_address(tmp_path):
    app = create_unified_app(BrokerConfig(data_dir=tmp_path), auto_seed_project=False, start_local_worker=False)
    account = account_result("claude auth status", "subscription", identity={"email": "rita@example.com"})
    try:
        with pytest.raises((SchemaValidationError, ValidationError)):
            app.state.scheduler.register_worker({
                "schema_version": "1.0", "node_id": "node-a", "host_os": "linux", "reported_at": utc_now_iso(),
                "executors": [{"agent_id": "a", "executor_type": "mock", "adapter_mode": "cli_exec", "health": "READY",
                               "capabilities": [], "max_concurrency": 1, "current_load": 0, "account": account}],
            })
    finally:
        app.state.storage.close()


def _daemon(tmp_path, transport, kind=WorkerDaemon, **more):
    config = WorkerConfig(node_id="node-a", local_root=tmp_path / "worker", broker_url="http://localhost")
    worker = kind(config, transport=transport, **more)
    adapter = MockAdapter("agent-a")
    worker.adapters = {"agent-a": adapter}
    worker._accounts[adapter] = account_result("claude auth status", "subscription", identity=WHOSE)
    worker._next_account_probe[adapter] = float("inf")
    return worker


@pytest.fixture(autouse=True)
def _no_scan(monkeypatch):
    monkeypatch.setattr("ma_worker.daemon.discover_host_tools", lambda: [])
    monkeypatch.setattr("ma_worker.daemon.discover_verification_programs", lambda env: None)


def test_it_reaches_the_operator_and_no_planner(tmp_path):
    app = create_unified_app(BrokerConfig(data_dir=tmp_path / "broker"), auto_seed_project=False, start_local_worker=False)
    transport = httpx.ASGITransport(app=app)
    worker = _daemon(tmp_path, transport)

    async def exercise():
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            read = lambda path: client.get(path)  # noqa: E731
            await worker.register_node()  # it does not know yet what this Broker takes
            assert "identity" not in (await read("/api/live/nodes")).json()["nodes"][0]["executors"][0]["account"]
            assert worker._reregister_due
            await worker.register_node()
            assert (await read("/api/live/nodes")).json()["nodes"][0]["executors"][0]["account"]["identity"] == WHOSE
            planner = await read("/api/v1/brain/workers")
            assert planner.json()["workers"][0]["executors"][0]["account"]["auth_mode"] == "subscription"
            assert "example" not in planner.text.lower()

    try:
        asyncio.run(exercise())
        events = app.state.storage.query_all("SELECT * FROM events")
        assert events and "example.com" not in json.dumps([dict(row) for row in events], default=str)
    finally:
        app.state.storage.close()


@pytest.mark.parametrize("kind", ["older Broker", "another computer's Broker"])
def test_it_stays_on_the_computer(tmp_path, kind):
    sent = []

    def answer(request):
        sent.append(json.loads(request.content))
        accepts = {"accepts": ["account.identity"]} if kind != "older Broker" else {}
        return httpx.Response(200, json={"registered": True, **accepts})

    joined = dict(kind=JoinedWorker, slots=Slots(), on_link=lambda state, reason: None) if kind != "older Broker" else {}
    worker = _daemon(tmp_path, httpx.MockTransport(answer), **joined)

    async def exercise():
        await worker.register_node()
        await worker.register_node()

    asyncio.run(exercise())
    assert len(sent) == 2 and "example.com" not in json.dumps(sent)
    assert all(registration["executors"][0]["account"]["auth_mode"] == "subscription" for registration in sent)
