"""src/utils/http.py — kodlama tespiti ve politika testleri (ağsız)."""

from __future__ import annotations

import httpx
import pytest

from src.utils.http import (
    HttpConfig,
    PoliteClient,
    ResponseInfo,
    decode_body,
    detect_encoding,
)


class TestDetectEncoding:
    def test_utf8(self) -> None:
        body = "Çankaya / İstanbul".encode("utf-8")
        assert detect_encoding(body) == "utf-8"

    def test_windows_1254(self) -> None:
        body = "İl Özel İdaresi Kanunu".encode("windows-1254")
        enc = detect_encoding(body)
        assert enc in ("windows-1254", "iso-8859-9")
        assert "İl Özel İdaresi Kanunu" == body.decode(enc)

    def test_declared_charset_wins(self) -> None:
        body = "Mülki İdare".encode("windows-1254")
        assert detect_encoding(body, "windows-1254") == "windows-1254"

    def test_meta_hint(self) -> None:
        body = b'<meta charset="windows-1254">' + "Şişli".encode("windows-1254")
        assert detect_encoding(body) == "windows-1254"

    def test_empty_body(self) -> None:
        assert detect_encoding(b"") == "utf-8"

    def test_decode_body_replaces_invalid(self) -> None:
        # UTF-8'e uymayan bayt, hata vermek yerine değiştirilir.
        text = decode_body(b"\xff\xfeabc", "utf-8")
        assert "abc" in text


class TestHttpConfig:
    def test_defaults(self) -> None:
        cfg = HttpConfig()
        assert cfg.polite_delay_seconds == 1.5
        assert cfg.encoding == "utf-8"

    def test_from_mapping_ignores_unknown(self) -> None:
        cfg = HttpConfig.from_mapping(
            {"polite_delay_seconds": 2.0, "unknown_key": 1, "timeout_seconds": 30}
        )
        assert cfg.polite_delay_seconds == 2.0
        assert cfg.timeout_seconds == 30

    def test_from_none(self) -> None:
        assert HttpConfig.from_mapping(None).polite_delay_seconds == 1.5


class TestResponseInfo:
    def test_ok(self) -> None:
        assert ResponseInfo(url="x", status_code=200).ok

    def test_not_ok_on_error(self) -> None:
        assert not ResponseInfo(url="x", status_code=200, error="boom").ok

    def test_not_ok_on_404(self) -> None:
        assert not ResponseInfo(url="x", status_code=404).ok

    def test_redirected(self) -> None:
        info = ResponseInfo(url="a", final_url="b", redirect_chain=["a"])
        assert info.redirected

    def test_to_dict(self) -> None:
        payload = ResponseInfo(url="a", status_code=200).to_dict()
        assert payload["url"] == "a"
        assert "body" not in payload
        assert ResponseInfo(url="a").to_dict(include_body=True)["body"] == b""


class TestPoliteClientNoNetwork:
    """Ağa çıkmadan istemci davranışını sınar (mock transport)."""

    def test_throttle_enforced(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import time as _time

        slept: list[float] = []
        monkeypatch.setattr("time.sleep", lambda s: slept.append(s))
        client = PoliteClient(HttpConfig(polite_delay_seconds=1.5, timeout_seconds=5))
        client._last_request_at = _time.monotonic()
        client._throttle()
        client.close()
        assert slept and slept[0] > 0

    def test_no_throttle_when_disabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        slept: list[float] = []
        monkeypatch.setattr("time.sleep", lambda s: slept.append(s))
        client = PoliteClient(HttpConfig(polite_delay_seconds=0))
        client._throttle()
        client.close()
        assert slept == []

    def test_error_is_captured_not_raised(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client = PoliteClient(HttpConfig(polite_delay_seconds=0, max_retries=1))

        def boom(*_a: object, **_k: object) -> None:
            raise httpx.ConnectError("bağlantı yok")

        monkeypatch.setattr(client._client, "get", boom)
        info = client.get("https://example.invalid/")
        client.close()
        assert info.error is not None
        assert not info.ok
