"""核对 AstrBot 展示的版本、实际指令回复、请求标识和更新日志。"""

import re
from pathlib import Path
from types import SimpleNamespace

from test_fxtwitter_api import api_module as api_module
from test_provider_initialization import plugin_module as plugin_module


ROOT = Path(__file__).resolve().parents[1]


async def test_plugin_version_matches_metadata(plugin_module, api_module):
    metadata = (ROOT / "metadata.yaml").read_text(encoding="utf-8")
    match = re.search(r"^version: +['\"]?(v\d+\.\d+\.\d+)['\"]? *$", metadata, re.M)
    assert match, "metadata.yaml 缺少插件版本号"
    version = match[1]

    plugin = plugin_module.MyTwitterPlugin(object(), {})
    event = SimpleNamespace(plain_result=str)
    replies = [text async for text in plugin.twitter_status(event)]
    assert replies[0].splitlines()[0] == f"我的推特 {version}"

    agent = api_module.FXTWITTER_REQUEST_HEADERS["User-Agent"]
    assert agent == f"AstrBot-My-Twitter/{version.removeprefix('v')}"

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    latest = re.search(r"^## (v\d+\.\d+\.\d+)\b", changelog, re.M)
    assert latest and latest[1] == version
