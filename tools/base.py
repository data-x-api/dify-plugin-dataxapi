"""Shared invoke logic for every DataXAPI tool."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any, ClassVar

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from tools.client import DataXAPIClient, DataXAPIError, summarize


class InputError(ValueError):
    """The tool's input cannot become a request; nothing was sent or charged."""


def strings(rows: list, key: str) -> list[str]:
    """Project a column for Dify Iteration without coercing missing IDs into strings."""
    return [
        row[key] for row in rows
        if isinstance(row, dict) and isinstance(row.get(key), str) and row[key].strip()
    ]


def workflow_outputs(result: dict, names: tuple[str, ...]) -> dict:
    data = result.get("data") or {}
    page = result.get("page") or {}
    billing = result.get("billing") or {}
    outputs = {
        "amount": billing.get("amount") or "",
        "balance_after": billing.get("balance_after") or "",
        "request_id": result.get("request_id") or "",
    }
    if "next_cursor" in names:
        outputs["next_cursor"] = page.get("next_cursor") or ""
        outputs["has_more"] = bool(page.get("has_more"))
    if "data" in names:
        outputs["data"] = data
    if "items" in names:
        rows = data.get("items") or []
        outputs["items"] = rows
        if "item_ids" in names:
            outputs["item_ids"] = ids = strings(rows, "id")
            outputs["first_id"] = ids[0] if ids else ""
        if "item_urls" in names:
            outputs["item_urls"] = strings(rows, "url")
    if "item" in names:
        item = data.get("item") or {}
        outputs["item"] = item
        if "item_id" in names:
            outputs["item_id"] = item.get("id") or ""
        if "item_url" in names:
            outputs["item_url"] = item.get("url") or ""
        if "author_id" in names:
            outputs["author_id"] = (item.get("author") or {}).get("id") or ""
    return outputs


class DataXAPITool(Tool):
    output_names: ClassVar[tuple[str, ...]] = ("data", "next_cursor", "has_more", "amount", "balance_after", "request_id")
    # Tests swap this for an httpx.MockTransport.
    transport = None

    def client(self) -> DataXAPIClient:
        return DataXAPIClient(
            self.runtime.credentials.get("api_key", ""), transport=self.transport
        )

    def route(self, tool_parameters: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError

    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        try:
            endpoint, params = self.route(tool_parameters)
            envelope = self.client().call(endpoint, params)
        except InputError as exc:
            yield self.create_text_message(f"Invalid input: {exc} Nothing was charged. 输入不对：没有发出请求，不收费。")
            return
        except DataXAPIError as exc:
            yield self.create_text_message(exc.describe())
            return
        result = summarize(envelope)
        yield self.create_json_message(result)
        for name, value in workflow_outputs(result, self.output_names).items():
            yield self.create_variable_message(name, value)


class EndpointTool(DataXAPITool):
    """One DataXAPI endpoint. The generated tool files set the route, parameters and output names."""

    endpoint: ClassVar[str] = ""
    # Parameters the endpoint takes as a list; the form gives them comma-separated.
    list_params: ClassVar[frozenset[str]] = frozenset()
    integer_params: ClassVar[frozenset[str]] = frozenset()

    def route(self, tool_parameters: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        params: dict[str, Any] = {}
        for name, value in tool_parameters.items():
            if value is None or (isinstance(value, str) and not value.strip()):
                continue
            if name in self.list_params:
                items = value if isinstance(value, list) else [v.strip() for v in str(value).replace("，", ",").split(",")]
                items = [str(v).strip() for v in items if str(v).strip()]
                if items:
                    params[name] = items
            elif name in self.integer_params:
                try:
                    params[name] = int(float(value))
                except (TypeError, ValueError):
                    raise InputError(f"'{name}' must be a whole number.") from None
            elif isinstance(value, str):
                params[name] = value.strip()
            else:
                params[name] = value
        return self.endpoint, params
