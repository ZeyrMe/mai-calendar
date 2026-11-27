from types import SimpleNamespace

import pytest
from test_mai_calendar.holidays import HolidayStore
from test_mai_calendar.runtime import StateFile


@pytest.mark.asyncio
async def test_panel_snapshot_and_todo_actions(plugin_class, tmp_path):
    plugin = plugin_class()
    plugin.set_plugin_config({"plugin": {"config_version": "0.1.0"}})
    plugin.store = StateFile(tmp_path / "calendar.json", {"schema_version": 1, "todos": [], "reminded": {}})
    plugin.holidays = HolidayStore(tmp_path / "holidays")

    async def fake_get(*args, **kwargs):
        return False

    plugin._set_context(SimpleNamespace(api=SimpleNamespace(get=fake_get)))

    snap = await plugin.api_panel_snapshot(month="2026-11")
    assert snap["success"] is True
    data = snap["data"]
    assert data["ready"] is True
    assert data["month"] == "2026-11"
    assert len(data["days"]) == 30

    added = await plugin.api_panel_action(
        "add_todo",
        {
            "owner_type": "self",
            "text": "交周报",
            "start": "2099-05-01T10:00:00+08:00",
            "flexibility": "soft",
        },
    )
    assert added["success"] is True
    todo_id = added["data"]["todo"]["id"]

    completed = await plugin.api_panel_action("complete_todo", {"todo_id": todo_id})
    assert completed["success"] is True
    assert completed["data"]["todo"]["status"] == "done"

    cleaned = await plugin.api_panel_action("cleanup_todos", {})
    assert cleaned["success"] is True
    assert cleaned["data"]["removed"] == 1

    bad_month = await plugin.api_panel_snapshot(month="invalid")
    assert bad_month["success"] is False
