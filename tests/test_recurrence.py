import asyncio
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


@pytest.fixture
def chat():
    return {"stream_id": "group-a", "user_id": "1000", "group_id": "2000", "platform": "qq"}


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


async def test_repeated_proposals_keep_conversation_scope_and_are_confirmed_individually(calendar, chat):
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
    calendar.manage("add", "self", "临时会议", "2028-01-08 20:00", flexibility="locked")
    blocked = await calendar.manage_todo("confirm", todo_id=occurrences[1]["id"], **chat)
    assert not blocked["success"] and "刚性待办冲突" in blocked["error"]
    assert [row["agreement"] for row in calendar.todo_rows()[:2]] == ["confirmed", "proposed"]


@pytest.mark.parametrize(("owner", "flexibility"), [("mutual", "soft"), ("self", "locked")])
async def test_later_local_conflict_rejects_entire_chat_proposal(calendar, chat, owner, flexibility):
    existing = calendar.manage("add", owner, "已有安排", "2028-01-08 20:00", flexibility=flexibility)
    response = await calendar.manage_todo(
        "add", "mutual", "一起看剧", "2028-01-01 20:00", repeat="weekly", repeat_count=3, **chat
    )
    assert not response["success"] and "刚性待办冲突" in response["error"]
    assert calendar.todo_rows() == [existing]
    assert module.StateFile(calendar.store.path, module.initial_state()).data["todos"] == [existing]


async def test_repeated_chat_proposal_allows_soft_tasks_and_unconfirmed_agreements(calendar, chat):
    calendar.manage("add", "self", "阅读", "2028-01-01 20:00", flexibility="soft")
    calendar.manage("add", "mutual", "待定安排", "2028-01-08 20:00", agreement="proposed")
    proposal = await calendar.manage_todo(
        "add", "mutual", "一起看剧", "2028-01-01 20:00", repeat="weekly", repeat_count=2, **chat
    )
    assert proposal["success"] and len(proposal["data"]["occurrences"]) == 2
    assert [row["agreement"] for row in calendar.todo_rows()[2:]] == ["proposed", "proposed"]


async def test_single_chat_proposal_defers_local_conflict_check_until_confirmation(calendar, chat):
    calendar.manage("add", "mutual", "已有安排", "2028-01-08 20:00")
    proposal = await calendar.manage_todo("add", "mutual", "一起看剧", "2028-01-08 20:00", **chat)
    assert proposal["success"] and proposal["data"]["agreement"] == "proposed"
    blocked = await calendar.manage_todo("confirm", todo_id=proposal["data"]["id"], **chat)
    assert not blocked["success"] and "刚性待办冲突" in blocked["error"]
    assert calendar.todo_rows()[1]["agreement"] == "proposed"


@pytest.mark.parametrize("end", ["2028-01-08 20:00", "2028-01-08 19:00"])
async def test_panel_conflict_preview_rejects_nonpositive_intervals_without_day(calendar, end):
    response = await calendar.api_panel_action("check_conflict", {"start": "2028-01-08 20:00", "end": end})
    assert not response["success"] and "结束时间必须晚于开始时间" in response["error"]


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
    "failure",
    [TimeoutError(), RuntimeError(), module.result({}), module.result(None), module.result(error="停机")],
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
    calendar.manage("add", "other", "已结束", "2027-12-12 09:00", "2027-12-12 10:00")
    response = await calendar.api_panel_action("export_ical")
    data = response["data"]
    content = data["content"]
    assert data["count"] == 1 and data["filename"].endswith(".ics")
    assert content.startswith("BEGIN:VCALENDAR\r\n") and content.endswith("END:VCALENDAR\r\n")
    assert "DTSTART:20280117T070000Z" in content
    assert all(len(line.encode("utf-8")) <= 75 for line in content.split("\r\n"))
    assert content.count("\r\nEND:VEVENT\r\n") == 1
    assert r"\,\;\\\nEND:VEVENT" in content.replace("\r\n ", "")
    assert all(text not in content for text in ("尚待确认", "要保密", "没有时间", "已结束", "secret-stream"))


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


@pytest.mark.parametrize("private", [False, True])
async def test_panel_recurrences_use_verified_chat_for_passive_and_active_reminders(calendar, private):
    stream = {"stream_id": "s", "platform": "qq", "user_id": "u", "group_id": "" if private else "g"}
    streams = [stream] if private else {"success": True, "streams": [stream]}
    calendar.ctx.chat = SimpleNamespace(get_all_streams=AsyncMock(return_value=streams))
    calendar.ctx.send = SimpleNamespace(text=AsyncMock(return_value=True))
    created = await calendar.api_panel_action(
        "add_todo",
        {
            "stream_id": "s",
            "group_id": "ignore",
            "creator_id": "ignore",
            "platform": "ignore",
            "owner_type": "other",
            "text": "取快递",
            "start": "明天 20:00",
            "end": "晚上9点",
            "repeat": "daily",
            "repeat_count": 2,
        },
    )
    assert created["success"]
    first, second = calendar.todo_rows()
    for row in first, second:
        assert row["platform"] == "qq" and row["stream_id"] == "s"
        assert row["group_id"] == stream["group_id"]
        assert row["creator_id"] == row["target_user_id"] == ("u" if private else "")
        assert row["start"][:10] == row["end"][:10] and row["end"][11:16] == "21:00"
    calendar.now = lambda: module.parse(first["start"])
    await calendar.remind_due()
    calendar.ctx.send.text.assert_not_awaited()
    assert "取快递" in calendar.hint("s") and "取快递" not in calendar.hint("other")
    calendar.config.native_reminder_enabled = True
    await calendar.remind_due()
    await calendar.remind_due()
    assert "取快递" not in calendar.hint("s")
    calendar.now = lambda: module.parse(second["start"])
    await calendar.remind_due()
    assert [call.args[1] for call in calendar.ctx.send.text.await_args_list] == ["s", "s"]
    assert len(calendar.store.data["reminded"]) == 2


@pytest.mark.parametrize("case", ["missing", "unknown", "scope", "mismatch", "timeout", "invalid"])
async def test_panel_rejects_unknown_or_mismatched_chat(calendar, case):
    lookup = AsyncMock(return_value=[{"stream_id": "s", "user_id": "u", "platform": "qq"}])
    calendar.ctx.chat = SimpleNamespace(get_all_streams=lookup)
    if case == "missing":
        lookup.return_value = []
    if case == "scope":
        calendar.config.scope.allow_private = False
    if case == "timeout":
        lookup.side_effect = TimeoutError()
    if case == "invalid":
        lookup.return_value[0]["chat_type"] = "group"
    response = await calendar.api_panel_action(
        "add_todo",
        {
            "text": "取快递",
            "stream_id": "other" if case == "unknown" else "s",
            "target_user_id": "other" if case == "mismatch" else "u",
        },
    )
    assert not response["success"] and not calendar.todo_rows()


async def test_send_failure_does_not_skip_other_streams_or_reused_ids(calendar):
    calendar.config.native_reminder_enabled = True
    calendar.ctx.send = SimpleNamespace(text=AsyncMock(side_effect=[RuntimeError(), True, True, True]))
    for stream in ("a", "b"):
        calendar.manage("add", "other", "交报告", "10:00", stream_id=stream, todo_id=f"one:{stream}")
    await calendar.remind_due()
    assert set(calendar.store.data["reminded"]) == {"one:b:1"}
    calendar.manage("complete", todo_id="one:b")
    calendar.cleanup_todos()
    added = calendar.manage("add", "other", "取餐", "10:00", stream_id="b", todo_id="one:b")
    assert added["revision"] == 2
    await calendar.remind_due()
    assert set(calendar.store.data["reminded"]) == {"one:a:1", "one:b:1", "one:b:2"}
    assert [call.args[1] for call in calendar.ctx.send.text.await_args_list] == ["a", "b", "a", "b"]


@pytest.mark.parametrize("change", ["cancel", "disable", "exclude", "delivered", "cancel_task"])
async def test_reminders_recheck_after_authorization_and_revoke_unused_grants(calendar, change):
    calendar.config.native_reminder_enabled = True
    todo = calendar.manage("add", "other", "交报告", "10:00", stream_id="s", group_id="g")
    key = f"{todo['id']}:1"

    async def call(name, **kwargs):
        if name.endswith("authorize_service_send"):
            if change == "cancel":
                calendar.manage("cancel", todo_id=todo["id"])
            elif change == "disable":
                calendar.config.enabled = False
                await calendar.on_config_update("self", {}, 1)
            elif change == "exclude":
                calendar.set_group_scope_override("qq", "g", "exclude")
            elif change == "delivered":
                await calendar.record_reminded(todo, {"message_id": "passive"}, calendar.now())
        return module.result({"grant_id": "once"})

    calendar.ctx.api.get.return_value = True
    calendar.ctx.api.call = AsyncMock(side_effect=call)
    calendar.ctx.send = SimpleNamespace(text=AsyncMock(return_value=True))
    if change == "cancel_task":
        calendar.ctx.send.text.side_effect = asyncio.CancelledError
        with pytest.raises(asyncio.CancelledError):
            await calendar.remind_due()
    else:
        await calendar.remind_due()
        calendar.ctx.send.text.assert_not_awaited()
    if change == "delivered":
        assert calendar.store.data["reminded"][key]["receipt"] == "passive"
    else:
        assert not calendar.store.data["reminded"]
    grant, revoke = calendar.ctx.api.call.await_args_list
    assert grant.args[0] == "zeyr.mai-day.authorize_service_send"
    assert revoke.args[0] == "zeyr.mai-day.revoke_service_send" and revoke.kwargs["grant_id"] == "once"
