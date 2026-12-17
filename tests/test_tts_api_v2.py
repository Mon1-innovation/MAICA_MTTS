import asyncio
import json
from io import BytesIO
from unittest.mock import Mock

import pytest

from maica.maica_utils import AiConnectionManager, FullSocketsContainer, G, MaicaInputWarning
from mtts.audio.tts_api_v2 import TTSRequestV2
from mtts.mtts_http import ShortConnHandler


def test_generate_query_decodes_json_content() -> None:
    query = ShortConnHandler._gt_m.model_validate(
        {
            "access_token": "token",
            "content": json.dumps({"text": "hello", "speed": 1.25}),
        }
    )

    assert query.content == {"text": "hello", "speed": 1.25}


def test_tts_request_validates_content_and_hashes_non_strings(monkeypatch) -> None:
    monkeypatch.setattr(G.T, "CENSOR_QUERY", "0")

    async def scenario() -> None:
        content = {"text": "hello", "speed": 1.25, "lossless": True}
        request = await TTSRequestV2.async_create(
            FullSocketsContainer(),
            content,
        )
        assert request.super.speed == 1.25
        assert request.super.lossless is True
        assert request.uq_hash
        assert content["text"] == "hello"

        with pytest.raises(MaicaInputWarning):
            TTSRequestV2(FullSocketsContainer(), {})

    asyncio.run(scenario())


def test_cache_separates_languages_for_identical_text(monkeypatch) -> None:
    monkeypatch.setattr(G.T, "CENSOR_QUERY", "0")

    async def scenario() -> None:
        fsc = FullSocketsContainer()
        requests = [
            await TTSRequestV2.async_create(fsc, {"text": "OK", "target_lang": lang})
            for lang in ("zh", "en", "auto")
        ]
        assert len({request.file_name for request in requests}) == 3

        default = await TTSRequestV2.async_create(fsc, {"text": "OK"})
        assert default.file_name == requests[0].file_name

    asyncio.run(scenario())


@pytest.mark.parametrize("lang", ["zh", "en", "auto"])
@pytest.mark.parametrize("prec_chr", ["", "speaker"])
def test_speech_uses_language_reference_unless_voice_is_precomputed(
    monkeypatch, lang, prec_chr
) -> None:
    suffix = lang.upper()
    monkeypatch.setattr(G.T, f"PREC_CHR_{suffix}", prec_chr)
    monkeypatch.setattr(G.T, f"REF_PATH_{suffix}", f"{lang}.wav")
    monkeypatch.setattr(G.T, f"REF_TEXT_{suffix}", f"{lang} reference")

    conn = Mock(spec=AiConnectionManager)
    conn.make_speech.return_value.content = b"audio"
    fsc = FullSocketsContainer()
    fsc.mtts_conn = conn
    request = TTSRequestV2(fsc, {"text": "OK", "target_lang": lang})
    asyncio.run(request._generate_speech())

    args = conn.make_speech.await_args.kwargs
    assert args["voice"] == (prec_chr or "default")
    assert args["extra_body"]["ref_audio"] == (None if prec_chr else f"{lang}.wav")
    assert args["extra_body"]["ref_text"] == (None if prec_chr else f"{lang} reference")


def test_no_cache_skips_cache_lookup(monkeypatch) -> None:
    monkeypatch.setattr(G.T, "CENSOR_QUERY", "0")

    async def scenario() -> None:
        request = await TTSRequestV2.async_create(
            FullSocketsContainer(),
            {"text": "hello", "no_cache": True},
        )

        async def fail_cache_lookup():
            raise AssertionError("cache lookup should be skipped")

        async def generate():
            return BytesIO(b"audio")

        request._get_cache = fail_cache_lookup
        request._gen_and_store = generate

        result = await request.tts()
        assert result.getvalue() == b"audio"

    asyncio.run(scenario())
