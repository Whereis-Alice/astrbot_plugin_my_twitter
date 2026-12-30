"""推文里的链接从数据源到消息链应保留可复制的目标地址。"""

import copy
import types
from unittest.mock import AsyncMock

import httpx
import pytest

from test_fxtwitter_api import api_module as api_module
from test_media_lifecycle import (
    Image, Nodes, Plain, _delivery_settings, _message_settings, plugin_module as plugin_module,
)
from test_translation_recovery import Context, make_service


# 在实际文章地址上附加测试参数，检查转义和页面定位。
ARTICLE = "https://ci-en.dlsite.com/creator/2454/article/2082079"
LINK = ARTICLE + "?ref=a%2Fb&lang=ja#news"
SHORT = "https://t.co/KHfMf8900k"
DISPLAY = "ci-en.dlsite.com/creator/245…"


async def nitter_tweet(module, body):
    api = module.TwitterAPI(nitter_url="https://nitter.example")
    calls = []

    def respond(request):
        calls.append(str(request.url))
        return httpx.Response(200, text=f'<div class="main-tweet">{body}</div>')

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        api._client = client
        result = await api.get_tweet("artist", "123")
    assert calls == ["https://nitter.example/artist/status/123"]
    assert result["status"]
    return result


async def test_nitter_uses_href_and_keeps_line_breaks_mentions_and_tags(api_module):
    tweet = await nitter_tweet(api_module, (
        '<div class="tweet-content media-body">2026年もありがとうございました！<br>'
        '新作情報！ | 十角ゲームス'
        f'<a href="{LINK.replace("&", "&amp;")}">{DISPLAY}</a>'
        '<a href="/search?f=tweets&amp;q=%23Ci_en">#Ci_en</a>'
        '<a href="/artist" title="Artist">@artist</a>\n次の行</div>'
        f'<div class="card"><a class="card-container" href="{LINK}">preview</a></div>'
        '<div class="quote"><div class="quote-text">引用 '
        '<a href="https://example.org/details"><span>example.org/…</span></a>'
        '</div></div>'
    ))
    assert tweet["text"] == (
        f"2026年もありがとうございました！\n新作情報！ | 十角ゲームス {LINK} #Ci_en @artist\n次の行"
    )
    assert tweet["quote"]["text"] == "引用 https://example.org/details"


async def test_card_only_url_stays_with_its_own_tweet(api_module):
    tweet = await nitter_tweet(api_module, (
        '<div class="tweet-content media-body">news</div>'
        f'<div class="card"><a class="card-content-container" href="{LINK}">news</a></div>'
        '<div class="quote"><div class="quote-text">quote</div>'
        '<div class="card"><a class="card-container" href="/i/article/456">article</a>'
        '</div></div>'
    ))
    assert tweet["text"] == f"news\n{LINK}"
    assert tweet["quote"]["text"] == "quote\nhttps://x.com/i/article/456"


async def test_nitter_keeps_labeled_links_safe_and_does_not_guess_paths(api_module):
    tweet = await nitter_tweet(api_module, (
        '<div class="tweet-content media-body">'
        '<a href="/artist/status/42#m">x.com/artist/status…</a> '
        '<a href="https://nitter.example/t.co/KHfMf8900k">t.co/…</a> '
        '<a href="//example.net/news">example.net/…</a>\n'
        '<a href="javascript:alert(1)">label</a> '
        '<a href="https://[bad">broken</a> '
        '<a href="/unresolved">creator/245…</a> '
        '<a href="https://nitter.example/search?q=tag">#tag</a>'
        '</div>'
    ))
    assert tweet["text"] == (
        f"https://x.com/artist/status/42 {SHORT} https://example.net/news\n"
        "label broken creator/245… #tag"
    )


def test_fx_two_identical_display_urls_are_distinct_and_never_guess_if_ambiguous(api_module):
    other = LINK.replace("2082079", "1234567")
    status = {
        "type": "status", "id": "123", "text": f"{DISPLAY} {DISPLAY}",
        "raw_text": {"facets": [
            {"type": "url", "original": SHORT, "display": DISPLAY, "replacement": LINK},
            {"type": "url", "original": SHORT + "2", "display": DISPLAY, "replacement": other},
        ]},
    }
    api = api_module.TwitterAPI(provider="fxtwitter")
    assert api._adapt_fxtwitter_status(status)["text"] == f"{LINK} {other}"
    status["text"] = DISPLAY
    assert api._adapt_fxtwitter_status(status)["text"] == DISPLAY
    status["text"] = f"{SHORT}2 {SHORT} {SHORT}20"
    assert api._adapt_fxtwitter_status(status)["text"] == f"{other} {LINK} {SHORT}20"


def test_fx_raw_fallback_keeps_urls_but_not_media_or_malformed_metadata(api_module):
    status = {
        "type": "status", "id": "123",
        "raw_text": {"text": f"news {SHORT} https://t.co/photo", "facets": [
            None, {"type": "mention", "original": "news"},
            {"type": "url", "original": SHORT, "replacement": LINK},
            {"type": "media", "original": "https://t.co/photo"},
        ]},
    }
    api = api_module.TwitterAPI(provider="fxtwitter")
    assert api._adapt_fxtwitter_status(status)["text"] == f"news {LINK}"
    status["raw_text"]["facets"][2]["replacement"] = "javascript:alert(1)"
    assert api._adapt_fxtwitter_status(status)["text"] == f"news {SHORT}"
    status["text"] = "news"
    status["raw_text"] = "invalid"
    assert api._adapt_fxtwitter_status(status)["text"] == "news"


@pytest.mark.parametrize("text", ["", "news"])
def test_fx_recovers_only_missing_web_links_from_raw_text(api_module, text):
    status = {
        "type": "status", "id": "123", "text": text,
        "raw_text": {"text": f"{text} {SHORT} https://t.co/photo", "facets": [
            {"type": "url", "original": SHORT, "replacement": LINK},
            {"type": "media", "original": "https://t.co/photo"},
            {"type": "url", "original": "https://t.co/absent", "replacement": "https://wrong.test"},
        ]},
    }
    api = api_module.TwitterAPI(provider="fxtwitter")
    assert api._adapt_fxtwitter_status(status)["text"] == f"{text}\n{LINK}".strip()
    status["raw_text"]["facets"] = []
    assert api._adapt_fxtwitter_status(status)["text"] == text


@pytest.mark.parametrize("value", [SHORT, DISPLAY, LINK])
def test_fx_expands_only_the_original_link_once_in_body_and_quote(api_module, value):
    api = api_module.TwitterAPI(provider="fxtwitter")
    status = {
        "id": "123", "type": "status", "text": f"新作 {value} #Ci_en",
        "card": {"url": LINK},
        "raw_text": {"text": f"新作 {SHORT} #Ci_en", "facets": [
            {"type": "url", "original": SHORT, "display": DISPLAY, "replacement": LINK},
            {"type": "media", "original": "https://t.co/photo",
             "replacement": "https://x.com/artist/status/123/photo/1"},
        ]},
        "quote": {"type": "status", "id": "124", "text": f"quote {SHORT}",
                  "entities": {"urls": [{"url": SHORT, "expanded_url": LINK}]}},
    }
    original = copy.deepcopy(status)
    tweet = api._adapt_fxtwitter_status(status)
    assert tweet["text"] == f"新作 {LINK} #Ci_en"
    assert tweet["quote"]["text"] == f"quote {LINK}"
    assert status == original


@pytest.mark.parametrize("source", ["nitter", "fxtwitter"])
async def test_jukkaku_article_and_distinct_original_hashtags(api_module, plugin_module, source):
    if source == "nitter":
        tweet = await nitter_tweet(api_module, (
            '<div class="tweet-content media-body">新作情報！'
            f'<a href="{ARTICLE}">{DISPLAY}</a>'
            '<a href="/search?q=%23Ci_en">#Ci_en</a>'
            '<a href="/search?q=%23シエン">#シエン</a></div>'
        ))
    else:
        api = api_module.TwitterAPI(provider="fxtwitter")
        tweet = api._adapt_fxtwitter_status({
            "type": "status", "id": "2137873849819754662",
            "text": f"新作情報！ {ARTICLE} #Ci_en #シエン",
            "card": {"url": ARTICLE},
            "raw_text": {"text": f"新作情報！ {SHORT} #Ci_en #シエン", "facets": [
                {"type": "url", "original": SHORT, "replacement": ARTICLE,
                 "display": "ci-en.dlsite.com/creator/2454/a…"},
                {"type": "hashtag", "original": "Ci_en"},
                {"type": "hashtag", "original": "シエン"},
            ]},
        })
    context = Context()
    prompts = []

    async def translate(**kwargs):
        prompt = kwargs["prompt"]
        prompts.append(prompt)
        response = prompt.replace("情報", "情报").replace("#シエン", "#Ci_en").replace(" ", "")
        return types.SimpleNamespace(completion_text=response)

    context.llm_generate = translate
    service = make_service(plugin_module, context)
    text, model = await service.maybe_translate(tweet, "group")
    assert text == f"新作情报！ {ARTICLE} #Ci_en #シエン"
    assert model and "#" not in prompts[0] and "https://" not in prompts[0]


def test_fx_card_link_with_no_url_entity(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    status = {"type": "status", "id": "123", "text": "news", "card": {"url": ARTICLE}}
    assert api._adapt_fxtwitter_status(status)["text"] == f"news\n{ARTICLE}"


@pytest.mark.parametrize("mode", ["text", "screenshot", "fallback"])
async def test_translation_keeps_urls_out_of_model_and_restores_them(plugin_module, mode):
    context = Context()
    prompts, cards = [], []

    async def generate(**kwargs):
        prompt = kwargs["prompt"]
        prompts.append(prompt)
        return types.SimpleNamespace(completion_text=prompt.replace("news", "新闻").replace(" ", ""))

    async def render(template, data, options):
        cards.append(data["tweet"])
        if mode == "fallback":
            raise RuntimeError("no renderer")
        return "https://example.org/card.png"

    context.llm_generate = generate
    service = make_service(plugin_module, context, text_render_mode=(
        "text" if mode == "text" else "screenshot"
    ), pre_download_media=False)
    service.html_render = render
    tweet = {"text": f"news {LINK} #Ci_en", "username": "artist",
             "quote": {"username": "author", "text": f"news {SHORT}"}}
    text, model = await service.maybe_translate(tweet, "session")
    assert len(prompts) == 2 and all("https://" not in prompt for prompt in prompts)
    chain = await service.build_message_chain(
        "artist", tweet, translated_text=text, translate_model=model,
    )
    plain = "".join(component.text for component in chain if isinstance(component, Plain))
    if mode != "text":
        assert cards[0]["text"] == f"新闻 {LINK} #Ci_en"
        assert cards[0]["quote"]["text"] == f"新闻 {SHORT}"
    if mode == "screenshot":
        assert isinstance(chain[0], Image)
    else:
        assert f"新闻 {LINK} #Ci_en" in plain
    assert plain.count(LINK) == plain.count(SHORT) == 1
    assert "URL_" not in plain


async def test_screenshot_hides_body_links_with_hidden_media_text(plugin_module):
    service = plugin_module.TweetMessageService(
        object(), object(), None, _message_settings(
            plugin_module, no_text=True, send_media_separately=False,
        ),
    )
    assert await service.build_message_chain(
        "artist", {"text": LINK, "images": ["https://example.org/photo.png"]},
    ) == []


@pytest.mark.parametrize("include_post", [False, True])
async def test_screenshot_deduplicates_urls_and_respects_post_link_setting(plugin_module, include_post):
    async def render(*args, **kwargs):
        return "https://example.org/card.png"

    service = plugin_module.TweetMessageService(
        object(), object(), render, _message_settings(
            plugin_module, include_tweet_link=include_post, pre_download_media=False,
        ),
    )
    chain = await service.build_message_chain("artist", {
        "tweet_id": "123", "text": f"{LINK} {LINK} https://{DISPLAY} https://example.org/...",
        "quote": {"text": f"{SHORT} {LINK}"},
    })
    plain = "".join(part.text for part in chain if isinstance(part, Plain))
    assert plain.strip().splitlines() == (
        [LINK, SHORT] + (["https://x.com/artist/status/123"] if include_post else [])
    )


@pytest.mark.parametrize("answer", [
    "译文 [[URL_1]] [[URL_1]]", "译文 [[URL_99]]", "译文 https://example.org/wrong",
    "译文 [[url_1]]", "译文 [[URL 1]]",
])
async def test_damaged_or_fabricated_translation_links_keep_original(plugin_module, answer):
    context = Context()

    async def generate(**kwargs):
        return types.SimpleNamespace(completion_text=answer)

    context.llm_generate = generate
    service = make_service(plugin_module, context)
    text = f"news {LINK}"
    assert await service.translate_text(text, "session") == (text, None)


async def test_missing_translation_link_is_appended_and_link_only_quote_skips_llm(plugin_module):
    context = Context()
    context.block = False
    service = make_service(plugin_module, context)
    tweet = {"text": f"news {LINK}", "quote": {"text": SHORT}}
    assert await service.maybe_translate(tweet, "session") == (f"译文\n{LINK}", "model")
    assert len(context.calls) == 1
    assert await service.maybe_translate({"text": f"{LINK}\n{SHORT}"}, "session") == (None, None)
    assert len(context.calls) == 1


@pytest.mark.parametrize("transport", ["plain", "node", "collective"])
async def test_nitter_link_survives_subscription_delivery(api_module, plugin_module, transport):
    tweet = await nitter_tweet(api_module, (
        '<div class="tweet-content media-body">新作情報！ | 十角ゲームス'
        f'<a href="{LINK}">{DISPLAY}</a><a href="/search?q=%23Ci_en">#Ci_en</a></div>'
    ))
    subscriptions = types.SimpleNamespace(
        get_all=AsyncMock(return_value={"artist": {"subscribers": {"group": {"status": True}}}}),
        get_retweet_seen=AsyncMock(return_value={}),
    )
    context = Context()
    context.send_message = AsyncMock(return_value=True)

    async def translate(**kwargs):
        return types.SimpleNamespace(completion_text=kwargs["prompt"].replace("新作情報", "新作情报"))

    context.llm_generate = translate
    messages = make_service(plugin_module, context, text_render_mode="text", include_tweet_link=True)
    delivery = plugin_module.TweetDeliveryService(
        context, subscriptions, messages, _delivery_settings(
            plugin_module, use_node=transport != "plain", collective_forward=transport == "collective",
        ),
    )
    result = await delivery.push_to_subscribers("artist", tweet)
    if transport == "collective":
        context.send_message.assert_not_awaited()
        result = await delivery.flush_collected()
    context.send_message.assert_awaited_once()
    parts = context.send_message.await_args.args[1].chain
    if isinstance(parts[0], Nodes):
        parts = [part for node in parts[0].nodes for part in node.content]
    text = "".join(part.text for part in parts if isinstance(part, Plain))
    assert f"新作情报！ | 十角ゲームス {LINK} #Ci_en" in text
    assert text.count(LINK) == 1 and DISPLAY not in text
    assert text.endswith("https://x.com/artist/status/123")
    assert LINK in result.recent_deliveries[0].record["text"]
