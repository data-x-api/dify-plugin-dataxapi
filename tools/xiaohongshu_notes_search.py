"""Xiaohongshu note search (xiaohongshu.notes.search). Written by scripts/generate_tools.py."""

# Import the module, not the class: Dify loads the one Tool subclass found in this file.
from tools import base


class XiaohongshuNotesSearchTool(base.EndpointTool):
    endpoint = "xiaohongshu.notes.search"
    output_names = ('items', 'item_ids', 'first_id', 'item_urls', 'next_cursor', 'has_more', 'amount', 'balance_after', 'request_id')
    list_params = frozenset([])
    integer_params = frozenset([])
