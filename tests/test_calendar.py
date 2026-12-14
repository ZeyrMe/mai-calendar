from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from conftest import module


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("明晚八点半", "2026-11-28T20:30:00+08:00"),
        ("下周三 上午9点", "2026-12-02T09:00:00+08:00"),
        ("今晚12点", "2026-11-28T00:00:00+08:00"),
        ("凌晨12点", "2026-11-28T00:00:00+08:00"),
    ],
)
def test_chat_time_parsing(text, expected):
    from test_mai_calendar.dates import parse_time

    assert parse_time(text, datetime.fromisoformat("2026-11-27T10:00:00+08:00")) == expected


@pytest.mark.parametrize("text", ["今天25:00", "今天9:99", "今晚13点", "明天早上二十五点"])
def test_chat_time_rejects_invalid_clock_values(text):
    from test_mai_calendar.dates import parse_time

    with pytest.raises(ValueError):
        parse_time(text, datetime.fromisoformat("2026-11-27T10:00:00+08:00"))


@pytest.fixture
def plugin(tmp_path):
    instance = module.Plugin()
    instance.set_plugin_config({"plugin": {"config_version": "0.1.0"}})
    instance.store = module.StateFile(tmp_path / "calendar.json", module.initial_state())
    instance.zone = module.ZoneInfo("Asia/Shanghai")
    instance.config.events = [
        module.config_models.CalendarEntry(
            date="2026-12-01", title="纪念日", kind="countdown", reminder_days=5
        )
    ]
    instance.config.reminder_days = 5
    instance.config.workday_overrides = {"2026-11-28": True}
    return instance


def test_natural_day_and_workday_override(plugin):
    now = datetime.fromisoformat("2026-11-27T03:30:00+08:00")
    assert plugin.calendar_date(now) == date(2026, 11, 27)
    assert plugin.is_workday(date(2026, 11, 28))


def test_event_countdown_and_todo_ownership(plugin):
    plugin.manage("add", "self", "写报告", "2026-11-27T10:00:00+08:00", "2026-11-27T11:00:00+08:00")
    plugin.manage("add", "other", "提醒对方", "2026-11-27T12:00:00+08:00", "2026-11-27T13:00:00+08:00")
    context = plugin.day_context(date(2026, 11, 27))
    assert context["upcoming_events"][0]["days"] == 4
    assert context["todos_today"] == []
    assert len(plugin.todo_for_day(date(2026, 11, 27), include_other=False)) == 1


def test_manage_todo_lifecycle_and_invalid_empty_text(plugin):
    with pytest.raises(ValueError, match="不能为空"):
        plugin.manage("add", text="", start="2026-11-27T10:00:00+08:00", end="2026-11-27T11:00:00+08:00")
    row = plugin.manage(
        "add", text="买咖啡", start="2026-11-27T10:00:00+08:00", end="2026-11-27T11:00:00+08:00"
    )
    assert plugin.manage("complete", todo_id=row["id"])["status"] == "done"
    assert plugin.manage("list")["items"][0]["status"] == "done"


def test_todos_are_scoped_to_stream(plugin):
    plugin.manage(
        "add",
        text="当前会话",
        start="2026-11-27T10:00:00+08:00",
        end="2026-11-27T11:00:00+08:00",
        stream_id="s1",
    )
    plugin.manage(
        "add",
        text="另一个会话",
        start="2026-11-27T10:00:00+08:00",
        end="2026-11-27T11:00:00+08:00",
        stream_id="s2",
    )
    assert [row["text"] for row in plugin.todo_rows() if row["stream_id"] == "s1"] == ["当前会话"]


@pytest.mark.asyncio
async def test_due_reminder_records_successful_receipt(plugin):
    plugin.store.data["todos"].append(
        {
            "id": "due",
            "owner_type": "other",
            "text": "提醒",
            "start": "2026-11-27T09:00:00+08:00",
            "end": "2026-11-27T10:00:00+08:00",
            "flexibility": "soft",
            "remind_days": 0,
            "status": "open",
            "note": "",
            "stream_id": "s",
            "target_user_id": "u",
            "creator_id": "c",
            "platform": "qq",
            "revision": 1,
        }
    )
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T09:00:00+08:00")
    plugin._set_context(
        SimpleNamespace(
            send=SimpleNamespace(
                text=AsyncMock(return_value={"success": True, "sent": True, "message_id": "r"})
            )
        )
    )
    plugin.config.native_reminder_enabled = True
    await plugin.remind_due()
    await plugin.remind_due()
    assert plugin.store.data["reminded"]["due:1"]["receipt"] == "r"
    assert plugin.store.data["reminded"]["due:1"]["status"] == "reminded_on_time"


@pytest.mark.asyncio
async def test_passive_reminder_matches_host_reply_target_and_stream(plugin, json_wrap):
    row = plugin.manage(
        "add",
        text="交报告",
        start="2026-11-27T09:00:00+08:00",
        end="2026-11-27T10:00:00+08:00",
        stream_id="s",
    )
    plugin.config.enabled = True
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T09:03:00+08:00")
    judge = AsyncMock(return_value={"success": True, "response": "[]"})
    plugin._set_context(SimpleNamespace(llm=SimpleNamespace(generate=judge)))
    key = f"{row['id']}:{row['revision']}"
    plugin.reminder_references["s"] = (plugin.now() + timedelta(minutes=5), "in-1", {key})
    sent = {
        "session_id": "s",
        "platform": "qq",
        "processed_plain_text": "诶对了，别忘记把报告提交哦。",
        "message_id": "out-1",
    }

    await plugin.after_send(message=sent, sent=True, reply_message_id="wrong")
    assert key not in plugin.store.data["reminded"]
    await plugin.after_send(message={**sent, "session_id": "other"}, sent=True, reply_message_id="in-1")
    assert key not in plugin.store.data["reminded"]
    judge.assert_not_awaited()
    await plugin.after_send(message=sent, sent=True, reply_message_id="in-1")
    assert key not in plugin.store.data["reminded"]
    judge.return_value = {"success": True, "response": json_wrap("[0]")}
    await plugin.after_send(message=sent, sent=True, reply_message_id="in-1")
    assert plugin.store.data["reminded"][key]["status"] == "reminded_on_time"


async def test_passive_reply_waits_for_final_target_and_delivered_matching_text(plugin):
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T09:03:00+08:00")
    judge = AsyncMock(return_value={"success": True, "response": "[]"})
    plugin._set_context(SimpleNamespace(llm=SimpleNamespace(generate=judge)))
    start = "2026-11-27T09:00:00+08:00"
    row = plugin.manage("add", "other", "交报告", start, stream_id="s")
    plugin.manage("add", "mutual", "等确认", start, stream_id="s", agreement="proposed")
    key = f"{row['id']}:{row['revision']}"
    args = {"chat_anlyze": "问起今天的报告"}
    request = {"session_id": "s", "reply_message_id": "", "reply_tool_args": args}
    output = await plugin.replyer(**request, request_type="maisaka.replyer")
    assert "交报告" in output["modified_kwargs"]["extra_prompt"]
    assert not plugin.reminder_references
    supplement = {**args, "reply_supplement": {}}
    await plugin.before_post_process(**{**request, "reply_message_id": "in-1"})
    await plugin.before_post_process(session_id="other", reply_message_id="in-1", reply_tool_args=supplement)
    await plugin.before_post_process(
        session_id="s", reply_message_id="in-1", reply_tool_args={**supplement, "chat_anlyze": "另一轮"}
    )
    assert not plugin.reminder_references
    plugin.manage("add", "other", "本次未提示", start, stream_id="s")
    await plugin.before_post_process(session_id="s", reply_message_id="in-1", reply_tool_args=supplement)
    assert plugin.reminder_references["s"][1:] == ("in-1", {key})
    assert not plugin.pending_replies
    sent = {"session_id": "s", "processed_plain_text": "记得提交报告", "message_id": "out-1"}
    await plugin.after_send(message=sent, sent=False, reply_message_id="in-1")
    await plugin.after_send(message=sent, sent=True, reply_message_id="")
    service = {**sent, "message_info": {"additional_config": {"service_output": True}}}
    await plugin.after_send(message=service, sent=True, reply_message_id="in-1")
    judge.assert_not_awaited()
    await plugin.after_send(message=sent, sent=True, reply_message_id="in-1")
    assert not plugin.store.data["reminded"]
    judge.return_value = {"success": True, "response": "[0]"}
    await plugin.after_send(message=sent, sent=True, reply_message_id="in-1")
    assert list(plugin.store.data["reminded"]) == [key]
    assert plugin.store.data["reminded"][key]["receipt"] == "out-1"


@pytest.mark.parametrize(
    "request_type, target, delay",
    [("plugin.replyer", "in-1", 0), ("maisaka.replyer", "", 0), ("maisaka.replyer", "in-1", 6)],
)
async def test_passive_reply_ignores_plugin_missing_target_and_expired_requests(
    plugin, request_type, target, delay
):
    now = datetime.fromisoformat("2026-11-27T09:03:00+08:00")
    plugin.now = lambda: now
    plugin.manage("add", "other", "交报告", "2026-11-27T09:00:00+08:00", stream_id="s")
    args = {"chat_anlyze": "问起报告"}
    await plugin.replyer(session_id="s", request_type=request_type, reply_message_id="", reply_tool_args=args)
    now += timedelta(minutes=delay)
    await plugin.before_post_process(
        session_id="s", reply_message_id=target, reply_tool_args={**args, "reply_supplement": {}}
    )
    assert not plugin.reminder_references
    assert not plugin.pending_replies


@pytest.mark.parametrize("field", ["response", "text"])
async def test_reminder_model_indices_remain_filtered(plugin, json_wrap, field):
    plugin._set_context(
        SimpleNamespace(
            llm=SimpleNamespace(
                generate=AsyncMock(
                    return_value={"success": True, field: json_wrap('[1, 0, 1, true, -1, 2, "0", 0.0]')}
                )
            )
        )
    )
    assert await plugin.match_reminders([{"text": "交报告"}, {"text": "买咖啡"}], "记得办") == [1, 0]


@pytest.mark.parametrize(
    "response",
    [
        {"success": False, "response": "```json\n[0]\n```"},
        {"success": True, "response": "```json\n[0]"},
        {"success": True, "response": "```json\n[0]\n```\n解释"},
        {"success": True, "response": "说明：\n```json\n[0]\n```"},
        {"success": True, "response": "```json\n[0,]\n```"},
        {"success": True, "response": '```json\n{"index": 0}\n```'},
    ],
)
async def test_invalid_reminder_model_output_returns_no_matches(plugin, response):
    plugin._set_context(SimpleNamespace(llm=SimpleNamespace(generate=AsyncMock(return_value=response))))
    assert await plugin.match_reminders([{"text": "交报告"}], "记得提交") == []


async def test_conversation_can_confirm_its_own_agreement_and_admin_mode_lists_command(plugin):
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T09:03:00+08:00")
    plugin._set_context(SimpleNamespace(api=SimpleNamespace(get=AsyncMock(return_value=None))))
    chat = {"stream_id": "s", "group_id": "g", "user_id": "u", "platform": "qq"}
    first = await plugin.manage_todo("add", "mutual", "打游戏", in_days=1, at_time="20:00", **chat)
    key = first["data"]["id"]
    assert first["data"]["agreement"] == "proposed"
    assert not (await plugin.manage_todo("confirm", todo_id=key, **{**chat, "user_id": "v"}))["success"]
    assert not (await plugin.manage_todo("confirm", todo_id=key, **{**chat, "stream_id": "x"}))["success"]
    assert (await plugin.manage_todo("confirm", todo_id=key, **chat))["data"]["agreement"] == "confirmed"
    plugin.config.require_admin_confirm = True
    second = await plugin.manage_todo("add", "mutual", "看电影", in_days=1, at_time="22:00", **chat)
    key = second["data"]["id"]
    assert second["data"]["confirmation_command"] == f"/待办 确认 {key}"
    assert not (await plugin.manage_todo("confirm", todo_id=key, **chat))["success"]


@pytest.mark.asyncio
async def test_week_query_returns_seven_consecutive_days(plugin):
    plugin.calendar_date = lambda: date(2026, 11, 27)
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T09:00:00+08:00")
    response = await plugin.query_calendar(range="week")
    assert response["success"]
    assert [row["date"] for row in response["data"]["days"]] == [
        "2026-11-27",
        "2026-11-28",
        "2026-11-29",
        "2026-11-30",
        "2026-12-01",
        "2026-12-02",
        "2026-12-03",
    ]


@pytest.mark.asyncio
async def test_api_cannot_modify_another_stream_even_as_admin(plugin):
    plugin.config.admins = [module.config_models.Admin(user_id="admin")]
    row = plugin.manage("add", text="原安排", stream_id="s1")
    response = await plugin.api_manage(
        "cancel", todo_id=row["id"], stream_id="s2", creator_id="admin", platform="qq"
    )
    assert not response["success"]
    assert plugin.todo_rows()[0]["status"] == "open"


@pytest.mark.asyncio
async def test_public_api_rejects_caller_supplied_identity(plugin):
    response = await plugin.api_manage(
        "add",
        owner_type="mutual",
        text="伪造身份创建",
        start="2026-11-27T12:00:00+08:00",
        stream_id="s",
        creator_id="admin",
        platform="qq",
    )
    assert not response["success"]
    assert plugin.todo_rows() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("owner", ["self", "mutual"])
async def test_force_commands_need_admin_but_natural_agreements_are_allowed(plugin, owner):
    plugin._set_context(SimpleNamespace(send=SimpleNamespace(text=AsyncMock())))
    message = {"platform": "qq", "session_id": "s", "message_info": {"user_info": {"user_id": "user"}}}
    command = await plugin.todo_add(
        message=message,
        stream_id="s",
        matched_groups={
            "owner": owner,
            "start": "2026-11-27T10:00:00+08:00",
            "end": "2026-11-27T11:00:00+08:00",
            "text": "安排",
        },
    )
    tool = await plugin.manage_todo("add", owner_type=owner, text="安排", message=message)
    api = await plugin.api_manage(
        "add", owner_type=owner, text="安排", stream_id="s", creator_id="user", platform="qq"
    )
    assert command[0] is False and tool["success"]
    assert not api["success"]
    assert tool["data"]["agreement"] == ("proposed" if owner == "mutual" else "confirmed")
    plugin.ctx.send.text.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_natural_time_command_requires_confirmation(plugin):
    plugin.config.admins = [module.config_models.Admin(user_id="admin")]
    plugin.config.natural_command_model = "small"
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T10:00:00+08:00")
    llm = SimpleNamespace(generate=AsyncMock(return_value={"response": "2026-11-28 20:00"}))
    send = SimpleNamespace(text=AsyncMock(return_value={"success": True, "sent": True}))
    plugin._set_context(SimpleNamespace(llm=llm, send=send))
    message = {
        "platform": "qq",
        "session_id": "s",
        "message_info": {"user_info": {"user_id": "admin"}},
    }
    response = await plugin.todo_add_natural(
        message=message,
        stream_id="s",
        matched_groups={"owner": "mutual", "when": "明晚八点", "text": "一起吃饭"},
    )
    row = plugin.todo_rows()[0]
    assert response[0] and row["agreement"] == "proposed"
    llm.generate.assert_not_awaited()
    plugin.store.data["todos"][0]["remind_days"] = 1
    assert not plugin.day_context(stream_id="s")["todo_reminders"]
    confirmed = await plugin.todo_confirm(message=message, stream_id="s", matched_groups={"id": row["id"]})
    assert confirmed[0] and plugin.todo_rows()[0]["agreement"] == "confirmed"
    assert plugin.day_context(stream_id="s")["todo_reminders"][0]["id"] == row["id"]


@pytest.mark.asyncio
async def test_admin_natural_time_command_rejects_uncertain_output(plugin):
    plugin.config.admins = [module.config_models.Admin(user_id="admin")]
    plugin.config.natural_command_model = "small"
    llm = SimpleNamespace(generate=AsyncMock(return_value={"response": "明晚八点左右"}))
    plugin._set_context(SimpleNamespace(llm=llm))
    response = await plugin.todo_add_natural(
        message={"platform": "qq", "session_id": "s", "user_id": "admin"},
        stream_id="s",
        matched_groups={"owner": "mutual", "when": "明晚", "text": "约饭"},
    )
    assert not response[0] and plugin.todo_rows() == []


@pytest.mark.asyncio
async def test_admin_command_records_creator_and_sends_confirmation(plugin):
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T09:30:00+08:00")
    plugin.config.admins = [module.config_models.Admin(user_id="admin")]
    plugin._set_context(SimpleNamespace(send=SimpleNamespace(text=AsyncMock(return_value=True))))
    response = await plugin.todo_add(
        message={"platform": "qq", "message_info": {"user_info": {"user_id": "admin"}}},
        stream_id="s",
        matched_groups={
            "owner": "self",
            "start": "2026-11-27T10:00:00+08:00",
            "end": "2026-11-27T11:00:00+08:00",
            "text": "安排",
        },
    )
    assert response[0]
    assert plugin.todo_rows()[0]["creator_id"] == "admin"
    plugin.ctx.send.text.assert_awaited_once_with(
        "待办已记录：安排", "s", service_output=True, service_grant_id=""
    )


def test_templates_reject_attribute_access(plugin):
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T10:00:00+08:00")
    plugin.config.hint_template = "{items.__class__}"
    plugin.calendar_date = lambda: date(2026, 11, 27)
    with pytest.raises(ValueError, match="模板"):
        plugin.hint()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response", [True, {"sent": True, "message_id": "receipt"}, {"sent": False, "message_id": None}]
)
async def test_reminder_uses_sdk_send_result_and_only_retries_failures(plugin, response):
    plugin.config.native_reminder_enabled = True
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T12:00:00+08:00")
    row = plugin.manage(
        "add", text="到期", start="2026-11-27T10:00:00+08:00", end="2026-11-27T11:00:00+08:00", stream_id="s"
    )
    reply = AsyncMock(return_value={"success": True, "text": "嘿，手上的事该办啦！"})
    plugin._set_context(
        SimpleNamespace(
            send=SimpleNamespace(text=AsyncMock(return_value=response)),
            maisaka=SimpleNamespace(reply=SimpleNamespace(generate=reply)),
        )
    )
    await plugin.remind_due()
    await plugin.remind_due()
    assert plugin.ctx.send.text.await_count == (1 if response is True or response["sent"] else 2)
    assert plugin.ctx.send.text.await_args.args[0] == "嘿，手上的事该办啦！"
    assert (f"{row['id']}:1" in plugin.store.data["reminded"]) == (response is True or response["sent"])


def test_legacy_workday_map_roundtrips_as_editable_entries(plugin):
    stored = plugin.config.model_dump(mode="python")
    assert stored["workday_overrides"] == [{"date": "2026-11-28", "is_workday": True}]
    plugin.set_plugin_config(stored)
    assert plugin.is_workday(date(2026, 11, 28))


def test_care_note_precedes_holiday_but_due_todo_stays_first(plugin):
    plugin.now = lambda: datetime.fromisoformat("2026-11-27T12:00:00+08:00")
    plugin.day_context = lambda **kwargs: {
        "date": "2026-11-27",
        "events_today": [{"title": "节日"}],
        "upcoming_events": [],
        "todo_reminders": [],
    }
    base = {
        "owner_type": "care_note",
        "status": "open",
        "stream_id": "s",
        "start": plugin.now().isoformat(),
        "end": (plugin.now() + timedelta(hours=1)).isoformat(),
        "revision": 1,
    }
    care = {**base, "id": "care", "text": "惦记朋友"}
    due = {**base, "id": "due", "owner_type": "self", "text": "到点事项"}
    plugin.store.data["todos"] = [care, due]
    plugin.reminder_status = lambda row, now: ("due", 0) if row["id"] == "due" else ("", 0)
    text = plugin.hint("s")
    assert text.index("到点事项") < text.index("惦记朋友") < text.index("节日")
