"""Writes one Dify tool per chosen DataXAPI endpoint from the live catalog.

    .venv/bin/python scripts/generate_tools.py [catalog.json]

Reads https://api.dataxapi.com/v1/catalog (free, no key) unless a saved copy is given. For each endpoint in
CHOSEN it writes tools/<name>.yaml (names, descriptions and parameters in Chinese and English, from the catalog)
and tools/<name>.py (the endpoint's ID), then the provider's tool list and the tool tables in both READMEs.
Run it again when the catalog or the prices change; it overwrites what it wrote and nothing else.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]

# The endpoints the most accounts called in the 30 days to 2026-11-20 (DataXAPI's own call records, internal
# accounts left out), in that order, then four for the platforms abroad. Everything else: find_endpoint and
# call_endpoint.
CHOSEN = [
    "xiaohongshu.notes.search",
    "douyin.videos.search",
    "wechat_mp.accounts.articles.list",
    "douyin.videos.comments.list",
    "douyin.videos.metrics",
    "douyin.videos.get",
    "douyin.users.videos.list",
    "wechat_mp.articles.get",
    "douyin.users.get",
    "xiaohongshu.notes.get",
    "douyin.users.search",
    "douyin.index.keywords.history",
    "douyin.trends.list",
    "wechat.posts.search",
    "wechat_channels.videos.search",
    "wechat.accounts.search",
    "wechat_channels.videos.get",
    "xiaohongshu.notes.comments.list",
    "wechat_channels.users.videos.list",
    "xiaohongshu.users.notes.list",
    "weibo.posts.search",
    "bilibili.videos.search",
    "xiaohongshu.users.get",
    "xiaohongshu.pgy.keywords.history",
    "wechat_mp.articles.metrics",
    "wechat_channels.videos.comments.list",
    "douyin.index.keywords.related",
    "zhihu.posts.search",
    "kuaishou.videos.search",
    "douyin.xingtu.creators.search",
    "tiktok.videos.search",
    "youtube.videos.transcript.get",
    "x.posts.search",
    "reddit.posts.search",
]
HAND_WRITTEN = ["tools/find_endpoint.yaml", "tools/call_endpoint.yaml"]
SKIP_PARAMS = {"view", "fields", "include"}  # the plugin always returns the standard view


def tool_name(endpoint: str) -> str:
    return endpoint.replace(".", "_")


def class_name(endpoint: str) -> str:
    return "".join(part.capitalize() for part in re.split(r"[._]", endpoint)) + "Tool"


def money(value: str) -> str:
    return "$" + value


def price_words(pricing: dict) -> tuple[str, str]:
    if pricing["per"] == "item":
        return (
            f"每条 {money(pricing['price'])}，一次最多 {money(pricing['max_charge'])}",
            f"{money(pricing['price'])} an item, at most {money(pricing['max_charge'])} a call",
        )
    return f"{money(pricing['price'])} 一次", f"{money(pricing['price'])} a call"


# Chinese names for the option values the chosen tools use; any other value shows as it is.
VALUE_ZH = {
    "relevance": "综合", "latest": "最新", "popular": "最热", "most_comments": "评论最多", "most_favorites": "收藏最多",
    "day": "一天内", "week": "一周内", "half_year": "半年内", "month": "一个月内", "year": "一年内",
    "video": "视频", "image": "图文", "articles": "文章", "videos": "视频", "images": "贴图",
    "hot": "最热", "new": "最新", "top": "最热", "all": "全部",
    "article": "公众号文章", "answer": "回答", "female": "女", "male": "男", "lowest_cpm": "千次播放成本最低",
    "under_1_min": "1 分钟以内", "1_to_5_min": "1 到 5 分钟", "over_5_min": "5 分钟以上",
    "hot_search": "热搜榜", "rising": "上升热点", "topics": "话题热榜", "searches": "热门搜索词", "music": "音乐榜",
}


def value_en(value: str) -> str:
    words = value.replace("_", " ")
    return words[:1].upper() + words[1:]


# Short field names for the form; id, url and anything not here take the first words of the endpoint's own doc.
LABELS = {
    "query": ("Search terms", "搜索词"), "sort": ("Sort", "排序"), "published_within": ("Published within", "发布时间"),
    "type": ("Type", "类型"), "keyword": ("Keyword", "关键词"), "keywords": ("Keywords (several)", "多个关键词"),
    "since": ("From (date)", "开始日期"), "until": ("To (date)", "结束日期"), "followers_min": ("Followers at least", "粉丝数不少于"),
    "followers_max": ("Followers at most", "粉丝数不多于"), "cpm_min": ("CPM at least", "千次播放成本下限"),
    "cpm_max": ("CPM at most", "千次播放成本上限"), "gender": ("Gender", "性别"), "duration": ("Duration", "视频时长"),
    "lang": ("Language", "语言"), "board": ("Board", "榜单"), "tab": ("Tab", "栏目"),
    "export_id": ("Search result video ID", "搜索结果里的作品编号"), "cursor": ("Next page cursor", "翻页游标"),
}


def short(text: str, seps: str) -> str:
    head = re.split(f"[{seps}]", text, maxsplit=1)[0].strip()
    head = re.sub(r"^The ", "", head)
    return head[:1].upper() + head[1:] if 0 < len(head) <= 40 else head[:40].rsplit(" ", 1)[0]


def param_decl(name: str, spec: dict, common: dict) -> dict:
    kind = (common.get(name) or {}).get("type", "string")
    doc = spec.get("doc") or {"zh": (common.get(name) or {}).get("zh", name), "en": (common.get(name) or {}).get("en", name)}
    example = spec.get("example")
    if isinstance(example, list):
        example = ",".join(map(str, example))
    zh, en = doc["zh"], doc["en"]
    if kind == "string[]":
        zh, en = zh + "。多个用英文逗号隔开", en + ". Several separated by commas"
    if example not in (None, ""):
        zh, en = f"{zh}。例：{example}", f"{en}. Example: {example}"
    if name == "cursor":
        zh = "翻页：填上一次返回里的 page.next_cursor。每一页单独计费"
        en = "Next page: the page.next_cursor of the last answer. Each page is charged on its own"
    decl: dict = {
        "name": name,
        "type": "number" if kind == "integer" else "string",
        "required": bool(spec.get("required")),
        "form": "llm",
        "label": {"en_US": LABELS[name][0], "zh_Hans": LABELS[name][1]}
        if name in LABELS
        else {"en_US": short(doc["en"], ",;:("), "zh_Hans": short(doc["zh"], "，；：（,(")},
        "human_description": {"en_US": en, "zh_Hans": zh},
        "llm_description": en,
    }
    if spec.get("values"):
        decl["type"] = "select"
        decl["options"] = [{"value": v, "label": {"en_US": value_en(v), "zh_Hans": VALUE_ZH.get(v, v)}} for v in spec["values"]]
        if spec.get("default"):
            decl["default"] = spec["default"]
    return decl


def record_schema(cap: dict, fields: dict, prefix: str = "") -> dict:
    """Mirror the standard response, applying the endpoint's nested field exclusions."""
    props = {}
    for name, spec in fields.items():
        key = prefix + name
        if key in cap.get("unavailable", {}) or spec.get("view") == "full":
            continue
        kind = spec["type"]
        field = {"type": "string" if kind in ("url", "datetime") else kind}
        if kind == "object":
            field = record_schema(cap, spec.get("fields", {}), key + ".")
        if spec.get("list"):
            field = {"type": "array", "items": field}
        # A present field can be null, for example a note with no title.
        field["type"] = [field["type"], "null"]
        field["description"] = cap.get("meaning", {}).get(key, {}).get("en") or spec["en"]
        props[name] = field
    return {"type": "object", "properties": props}


def strings(description: str) -> dict:
    return {"type": "array", "items": {"type": "string"}, "description": description}


def response_fields(cap: dict | None = None, catalog: dict | None = None) -> dict:
    props = {}
    if cap is None:
        # Call any endpoint has no fixed record type.
        props["data"] = {"type": "object", "description": "Data from the selected endpoint"}
    else:
        record = record_schema(cap, catalog["objects"][cap["object"]]["fields"] | catalog.get("common_fields", {}))
        fields = record["properties"]
        if cap["shape"] == "items":
            props["items"] = {"type": "array", "items": record}
            if "id" in fields:
                props["item_ids"] = strings("Non-empty IDs in result order. Iterate to process every ID.")
                props["first_id"] = {"type": "string", "description": "First available ID in result order, empty if none"}
            if "url" in fields:
                props["item_urls"] = strings("Non-empty links in result order. Iterate to process every link.")
        else:
            props["item"] = record
            if "id" in fields:
                props["item_id"] = {"type": "string", "description": "Record ID, empty if missing"}
            if "url" in fields:
                props["item_url"] = {"type": "string", "description": "Record link, empty if missing"}
            if "id" in fields.get("author", {}).get("properties", {}):
                props["author_id"] = {"type": "string", "description": "Author account ID, empty if missing"}
    if cap is None or "cursor" in cap.get("request_params", []):
        props["next_cursor"] = {"type": "string", "description": "Next page token, empty at the end"}
        props["has_more"] = {"type": "boolean", "description": "Whether a next page is available"}
    props["amount"] = {"type": "string", "description": "Charge in USD as a decimal string"}
    props["balance_after"] = {"type": "string", "description": "Remaining USD balance as a decimal string"}
    props["request_id"] = {"type": "string", "description": "DataXAPI request ID"}
    return props


def update_generic_tools(dumper: dict) -> None:
    generic = {
        "find_endpoint": {
            "matches": {"type": "array", "items": {"type": "object"}, "description": "Matching synchronous endpoints"},
            "endpoint_ids": strings("Matching endpoint IDs for Call any endpoint"),
        },
        "call_endpoint": response_fields(),
    }
    for name, fields in generic.items():
        path = ROOT / "tools" / f"{name}.yaml"
        header = path.read_text().split("\noutput_schema:", 1)[0].rstrip()
        schema = {"output_schema": {"type": "object", "properties": fields}}
        path.write_text(header + "\n" + yaml.safe_dump(schema, **dumper))


def tool_decl(cap: dict, common: dict) -> dict:
    zh_price, en_price = price_words(cap["pricing"])
    params = [param_decl(n, s, common) for n, s in cap["params"].items() if n not in SKIP_PARAMS]
    if "cursor" in cap.get("request_params", []):
        params.append(param_decl("cursor", {}, common))
    params.sort(key=lambda p: not p["required"])
    page = "One call returns one page; for more, call again with page.next_cursor as cursor (each page is its own charged call)." if "cursor" in cap.get("request_params", []) else "One call, one answer."
    return {
        "identity": {
            "name": tool_name(cap["id"]),
            "author": "dataxapi",
            "label": {"en_US": cap["name"]["en"], "zh_Hans": cap["name"]["zh"]},
        },
        "description": {
            "human": {
                "en_US": f"{cap['summary']['en']} {en_price}; errors are not charged. No sign-in to your own platform account.",
                "zh_Hans": f"{cap['summary']['zh']}{zh_price}，出错不收费。不用登录你自己的平台账号。",
            },
            "llm": f"DataXAPI endpoint {cap['id']}. {cap['summary']['en']} {page} {en_price}; errors are not charged.",
        },
        "parameters": params,
        "extra": {"python": {"source": f"tools/{tool_name(cap['id'])}.py"}},
    }


def tool_source(cap: dict, common: dict, outputs: dict) -> str:
    names = [n for n in cap["params"] if n not in SKIP_PARAMS]
    lists = sorted(n for n in names if (common.get(n) or {}).get("type") == "string[]")
    ints = sorted(n for n in names if (common.get(n) or {}).get("type") == "integer")
    return (
        f'"""{cap["name"]["en"]} ({cap["id"]}). Written by scripts/generate_tools.py."""\n\n'
        "# Import the module, not the class: Dify loads the one Tool subclass found in this file.\n"
        "from tools import base\n\n\n"
        f"class {class_name(cap['id'])}(base.EndpointTool):\n"
        f'    endpoint = "{cap["id"]}"\n'
        f"    output_names = {tuple(outputs)!r}\n"
        f"    list_params = frozenset({lists!r})\n"
        f"    integer_params = frozenset({ints!r})\n"
    )


CJK = re.compile(r"\s*[（(][^)）]*[\u4e00-\u9fff][^)）]*[)）]|[\u4e00-\u9fff]+")


def english(text: str) -> str:
    """The English README must hold no Chinese: drop Chinese names in brackets, then any left."""
    return re.sub(r"\s{2,}", " ", CJK.sub("", text)).strip()


def table(caps: list[dict], lang: str, data: dict) -> str:
    rows = []
    if lang == "zh":
        rows.append("| 工具 | 拿到什么 | 价格 |\n|---|---|---|")
        for c in caps:
            rows.append(f"| {c['name']['zh']} | {c['summary']['zh']} | {price_words(c['pricing'])[0]} |")
        rows.append("| 找接口 | 用一句话描述要的数据，列出能用的接口、价格和参数 | 免费 |")
        rows.append("| 调用任意接口 | 按接口编号和参数调用同步接口 | 按该接口的价格 |")
    else:
        rows.append("| Tool | What it returns | Price |\n|---|---|---|")
        for c in caps:
            rows.append(f"| {english(c['name']['en'])} | {english(c['summary']['en'])} | {price_words(c['pricing'])[1]} |")
        rows.append("| Find an endpoint | Endpoints for a need described in plain words, with price and parameters | free |")
        rows.append("| Call any endpoint | A synchronous endpoint by ID | that endpoint's price |")
    rows.append("")
    if lang == "zh":
        rows.append("通用调用支持同步接口，比如搜索商品或读取应用评价。请先查[接口目录和单价](https://dataxapi.com/zh/apis/?ref=dify)。AI 回答等异步任务请用 [MCP](https://dataxapi.com/zh/mcp/?ref=dify) 报价和下单。")
    else:
        rows.append("Use Call for synchronous requests such as product searches and app reviews. Check the [catalog and unit prices](https://dataxapi.com/apis/?ref=dify) first. For asynchronous jobs such as AI answers, use [MCP](https://dataxapi.com/mcp/?ref=dify) to get a quote and place a job.")
    return "\n".join(rows)


def replace_between(path: Path, text: str) -> None:
    body = path.read_text()
    start, end = "<!-- tools:start -->", "<!-- tools:end -->"
    if start not in body:
        raise SystemExit(f"{path} has no {start} marker")
    before, rest = body.split(start, 1)
    _, after = rest.split(end, 1)
    path.write_text(f"{before}{start}\n{text}\n{end}{after}")


def main() -> None:
    if len(sys.argv) > 1:
        catalog = json.loads(Path(sys.argv[1]).read_text())
    else:
        with urllib.request.urlopen("https://api.dataxapi.com/v1/catalog", timeout=60) as r:
            catalog = json.load(r)
    data = catalog["data"]
    caps = {c["id"]: c for c in data["capabilities"]}
    missing = [e for e in CHOSEN if e not in caps]
    if missing:
        raise SystemExit(f"not in the catalog: {missing}")
    common = data["params"]
    chosen = [caps[e] for e in CHOSEN]
    dumper = dict(allow_unicode=True, sort_keys=False, width=1000)
    update_generic_tools(dumper)
    for cap in chosen:
        name = tool_name(cap["id"])
        outputs = response_fields(cap, data)
        decl = tool_decl(cap, common)
        decl["output_schema"] = {"type": "object", "properties": outputs}
        (ROOT / "tools" / f"{name}.yaml").write_text(yaml.safe_dump(decl, **dumper))
        (ROOT / "tools" / f"{name}.py").write_text(tool_source(cap, common, outputs))
    provider_path = ROOT / "provider" / "dataxapi.yaml"
    provider = yaml.safe_load(provider_path.read_text())
    provider["tools"] = [f"tools/{tool_name(e)}.yaml" for e in CHOSEN] + HAND_WRITTEN
    provider_path.write_text(yaml.safe_dump(provider, **dumper))
    replace_between(ROOT / "README.md", table(chosen, "en", data))
    replace_between(ROOT / "readme" / "README_zh_Hans.md", table(chosen, "zh", data))
    print(f"{len(chosen)} endpoint tools from catalog {data['revision']}, price book {data['prices']['version']}")


if __name__ == "__main__":
    main()
