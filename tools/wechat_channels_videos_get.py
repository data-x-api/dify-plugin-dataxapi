"""WeChat Channels video detail (wechat_channels.videos.get). Written by scripts/generate_tools.py."""

# Import the module, not the class: Dify loads the one Tool subclass found in this file.
from tools import base


class WechatChannelsVideosGetTool(base.EndpointTool):
    endpoint = "wechat_channels.videos.get"
    output_names = ('item', 'item_id', 'author_id', 'amount', 'balance_after', 'request_id')
    list_params = frozenset([])
    integer_params = frozenset([])
