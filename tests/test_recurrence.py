from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from conftest import module


@pytest.fixture
def calendar(tmp_path):
    plugin = module.Plugin()
    plugin.set_plugin_config({})
    plugin.store = module.StateFile(tmp_path / "calendar.json", module.initial_state())
    plugin.now = lambda: datetime.fromisoformat("2027-12-12T10:00:00+08:00")
    plugin._set_context(SimpleNamespace(api=SimpleNamespace(get=AsyncMock(return_value=None))))
    return plugin


async def test_monthly_repeat_keeps_original_day_across_february_and_has_separate_receipts(calendar):
    response = await calendar.api_panel_action(
        "add_todo", {"text": "交账单", "start": "2028-01-31 19:00", "repeat": "monthly", "repeat_count": 3}
    )
    assert response["success"]
    rows = calendar.todo_rows()
    assert len(response["data"]["todo"]["occurrences"]) == 3
    assert [row["start"][:10] for row in rows] == ["2028-01-31", "2028-02-29", "2028-03-31"]
    assert len({row["id"] for row in rows}) == 3
    await calendar.record_reminded(rows[0], True, module.parse(rows[0]["start"]))
    assert list(calendar.store.data["reminded"]) == [f"{rows[0]['id']}:1"]
    calendar.manage("complete", todo_id=rows[0]["id"])
    assert [row["status"] for row in calendar.todo_rows()] == ["done", "open", "open"]


@pytest.mark.parametrize("todo_id", ["config:example", 3])
async def test_tool_rejects_reserved_or_invalid_todo_ids_before_creating_a_series(calendar, todo_id):
    result = await calendar.manage_todo(
        "add",
        text="取餐",
        start="2028-01-01 12:00",
        todo_id=todo_id,
        repeat="daily",
        repeat_count=3,
        stream_id="group-a",
        user_id="1000",
        group_id="2000",
        platform="qq",
    )
    assert not result["success"] and "待办编号" in result["error"]
    assert not calendar.todo_rows()


async def test_config_sync_preserves_legacy_runtime_ids_and_skips_collisions(calendar, caplog):
    rows = calendar.draft_todos("other", "取餐", "2028-01-01 12:00", "", repeat="daily", repeat_count=3)
    for index, row in enumerate(rows):
        row["id"] = f"config:example:{index}"
    calendar.store_todos(rows)
    calendar.manage("add", text="取包裹", todo_id="existing")
    calendar.store = module.StateFile(calendar.store.path, module.initial_state())
    calendar.config.todos = [module.Todo(id="existing", text="冲突配置"), module.Todo(text="配置待办")]
    calendar.seed_todos()
    assert "已跳过" in caplog.text
    assert [row["text"] for row in calendar.todo_rows()] == ["取餐", "取餐", "取餐", "取包裹", "配置待办"]
    calendar.manage("complete", todo_id="config:example:0")
    calendar.config.todos = []
    await calendar.on_config_update("plugin", {}, 1)
    assert [row["status"] for row in calendar.todo_rows()] == ["done", "open", "open", "open"]
    assert not calendar.store.data["configured_todos"]


async def test_repeated_proposals_keep_conversation_scope_and_are_confirmed_individually(calendar):
    chat = {"stream_id": "group-a", "user_id": "1000", "group_id": "2000", "platform": "qq"}
    proposal = await calendar.manage_todo(
        "add", "mutual", "一起看剧", "2028-01-01 20:00", repeat="weekly", repeat_count=2, **chat
    )
    assert proposal["success"]
    occurrences = proposal["data"]["occurrences"]
    assert occurrences[1]["start"][:10] == "2028-01-08"
    assert (await calendar.manage_todo("confirm", todo_id=occurrences[0]["id"], **chat))["success"]
    assert [row["agreement"] for row in calendar.todo_rows()] == ["confirmed", "proposed"]
    assert len((await calendar.api_schedulable("2028-01-01", 9))["data"]["items"]) == 1
    other = await calendar.manage_todo("list", **{**chat, "stream_id": "group-b"})
    assert other["data"]["items"] == []


@pytest.mark.parametrize("count", [0, 1, 13, True, "3"])
async def test_repeat_requires_bounded_integer_count(calendar, count):
    response = await calendar.api_panel_action(
        "add_todo", {"text": "休息", "start": "2028-01-01 13:00", "repeat": "daily", "repeat_count": count}
    )
    assert not response["success"]
    assert not calendar.todo_rows()


async def test_later_local_conflict_never_partially_persists_a_series(calendar):
    calendar.manage("add", "mutual", "已有约定", "2028-01-03 19:00")
    response = await calendar.api_panel_action(
        "add_todo", {"text": "开会", "start": "2028-01-01 19:00", "repeat": "daily", "repeat_count": 3}
    )
    assert not response["success"] and "冲突" in response["error"]
    assert [row["text"] for row in calendar.todo_rows()] == ["已有约定"]
    assert len(module.StateFile(calendar.store.path, module.initial_state()).data["todos"]) == 1


@pytest.mark.parametrize(
    "failure", [TimeoutError(), RuntimeError(), module.result({}), module.result(error="停机")]
)
async def test_registered_schedule_failure_blocks_write_and_sends_calendar_context(calendar, failure):
    calendar.ctx.api.get.return_value = True
    calendar.ctx.api.call = AsyncMock(side_effect=[failure])
    response = await calendar.api_panel_action("add_todo", {"text": "开会", "start": "2028-01-17 15:00"})
    assert not response["success"] and "档期" in response["error"]
    assert not calendar.todo_rows()
    context = calendar.ctx.api.call.await_args.kwargs["calendar_contexts"]
    assert set(context) == {"2028-01-16", "2028-01-17"}
    assert set(context["2028-01-17"]) == {"valid", "is_workday"}


async def test_ical_folds_and_escapes_utf8_and_excludes_unconfirmed_or_private_notes(calendar):
    title = "一起吃火锅🍜" * 12 + ",;\\\r\nEND:VEVENT"
    calendar.manage("add", "self", title, "2028-01-17 15:00", stream_id="secret-stream")
    calendar.manage("add", "mutual", "尚待确认", "2028-02-02 15:00", agreement="proposed")
    calendar.manage("add", "care_note", "要保密", "2028-01-03 19:00")
    calendar.manage("add", "other", "没有时间")
    response = await calendar.api_panel_action("export_ical")
    data = response["data"]
    content = data["content"]
    assert data["count"] == 1 and data["filename"].endswith(".ics")
    assert content.startswith("BEGIN:VCALENDAR\r\n") and content.endswith("END:VCALENDAR\r\n")
    assert "DTSTART:20280117T070000Z" in content
    assert all(len(line.encode("utf-8")) <= 75 for line in content.split("\r\n"))
    assert content.count("\r\nEND:VEVENT\r\n") == 1
    assert r"\,\;\\\nEND:VEVENT" in content.replace("\r\n ", "")
    assert all(text not in content for text in ("尚待确认", "要保密", "没有时间", "secret-stream"))


def test_todo_cache_validates_once_and_invalidates_after_each_mutation(calendar, monkeypatch):
    added = calendar.manage("add", text="喝水", start="2028-01-17 15:00")
    validate = Mock(wraps=module.Todo.model_validate)
    monkeypatch.setattr(module.Todo, "model_validate", validate)
    calendar.todo_rows()[0]["text"] = "临时修改"
    assert calendar.todo_rows()[0]["text"] == "喝水" and validate.call_count == 1
    calendar.manage("complete", todo_id=added["id"])
    assert calendar.todo_rows()[0]["status"] == "done" and validate.call_count == 2
    calendar.cleanup_todos()
    assert calendar.todo_rows() == []
