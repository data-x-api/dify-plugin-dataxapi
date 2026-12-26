"""Check both the legacy response and the variables Dify can pass to later nodes."""

from pathlib import Path

import pytest
from dify_plugin.entities.tool import ToolConfiguration, ToolInvokeMessage

from tests.conftest import Recorder, error_body, ok_envelope
from tests.test_declarations import TOOLS
from tests.test_tools import JSON, TEXT, run, tool
from tools.client import summarize


def unpack(messages):
    assert messages[0].type == JSON
    assert all(m.type == ToolInvokeMessage.MessageType.VARIABLE for m in messages[1:])
    values = {m.message.variable_name: m.message.variable_value for m in messages[1:]}
    assert len(values) == len(messages) - 1
    return messages[0].message.json_object, values


@pytest.mark.parametrize("path", list(TOOLS))
def test_manifest_and_runtime_agree(path, monkeypatch):
    schema = ToolConfiguration.model_validate(TOOLS[path]).output_schema
    assert schema["type"] == "object"
    fields = schema["properties"]
    name = Path(path).stem
    params = {}
    envelope = ok_envelope(cursor="abc")
    if name == "find_endpoint":
        envelope["data"] = {"matches": [{"type": "capability", "id": "douyin.videos.get"}]}
        params = {"query": "video"}
    elif name == "call_endpoint":
        params = {"endpoint": "douyin.videos.search", "params": "{}"}
    elif "item" in fields:
        envelope["data"] = {"item": {"id": "001", "author": {"id": "abc"}}}
        envelope["page"] = None
    rec = Recorder((200, envelope))
    legacy, values = unpack(run(tool(name), params, rec, monkeypatch))
    assert len(rec.requests) == 1
    assert values.keys() == fields.keys()
    if name == "find_endpoint":
        assert values["endpoint_ids"] == ["douyin.videos.get"]
        assert legacy["matches"] == values["matches"] and legacy["next"]
    else:
        assert legacy == summarize(envelope)
        assert values["amount"] == "0.02" and values["balance_after"] == "9.98"
        assert values["request_id"] == envelope["request_id"]
    types = {"array": list, "string": str, "object": dict, "boolean": bool}
    for key, spec in fields.items():
        assert isinstance(values[key], types[spec["type"]])
        if spec["type"] == "array":
            assert all(isinstance(v, types[spec["items"]["type"]]) for v in values[key])


@pytest.mark.parametrize("platform", ["xiaohongshu_notes", "douyin_videos"])
def test_search_to_comments(platform, monkeypatch):
    rows = [{"id": "0001"}, {"id": None}, {}, {"id": "7694940173372575014"}, {"id": ""}]
    rec = Recorder((200, ok_envelope(rows, cursor="page2")), (200, ok_envelope([])))
    legacy, search = unpack(run(tool(platform + "_search"), {"query": "coffee"}, rec, monkeypatch))
    assert search["items"] == rows == legacy["data"]["items"]
    assert search["item_ids"] == ["0001", "7694940173372575014"]
    assert search["first_id"] == "0001"
    assert search["next_cursor"] == "page2" and search["has_more"] is True
    for current in search["item_ids"]:
        _, comments = unpack(run(tool(platform + "_comments_list"), {"id": current}, rec, monkeypatch))
        assert dict(rec.last.url.params) == {"id": current}
        assert comments["items"] == comments["item_ids"] == []
        assert comments["first_id"] == ""
        assert comments["has_more"] is False and comments["next_cursor"] == ""
        assert "item_urls" not in comments
    assert len(rec.requests) == 3


def test_articles_to_detail_and_author(monkeypatch):
    url = "https://example.com/article?a=1&b=2"
    detail = ok_envelope()
    detail["data"] = {"item": {"url": url, "author": {"id": "gh_1"}}}
    rec = Recorder((200, ok_envelope([{}, {"url": url}])), (200, detail))
    _, articles = unpack(run(tool("wechat_mp_accounts_articles_list"), {"id": "gh_1"}, rec, monkeypatch))
    assert articles["item_urls"] == [url]
    _, article = unpack(run(tool("wechat_mp_articles_get"), {"url": articles["item_urls"][0]}, rec, monkeypatch))
    assert rec.last.url.params["url"] == article["item_url"] == url
    assert article["author_id"] == "gh_1"


def test_list_and_detail_fields_follow_catalog():
    schema = TOOLS["tools/xiaohongshu_notes_search.yaml"]["output_schema"]["properties"]
    assert schema["item_ids"]["items"]["type"] == "string"
    fields = schema["items"]["items"]["properties"]
    assert fields["id"]["type"] == ["string", "null"]
    assert "likes" in fields["metrics"]["properties"]
    assert "views" not in fields["metrics"]["properties"]
    assert "item_id" in TOOLS["tools/douyin_videos_get.yaml"]["output_schema"]["properties"]
    for p in TOOLS["tools/xiaohongshu_notes_comments_list.yaml"]["parameters"]:
        assert ("page.next_cursor" in p["llm_description"]) == (p["name"] == "cursor")


def test_error_stays_a_single_text_message(monkeypatch):
    rec = Recorder((404, error_body("not_found", retry="no")))
    messages = run(tool("xiaohongshu_notes_get"), {"id": "missing"}, rec, monkeypatch)
    assert len(messages) == 1 and messages[0].type == TEXT
