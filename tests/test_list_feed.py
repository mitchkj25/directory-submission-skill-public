import json

from list_feed import SIGNUP_PATH, request_account, signup_url


class _Response:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_no_request_without_opt_in_or_email():
    calls = []

    def opener(request, timeout=20):
        calls.append(request)
        return _Response({})

    skipped = request_account(website="https://northwind.example", email="ada@northwind.example", opt_in=False, opener=opener)
    missing = request_account(website="https://northwind.example", email="", opt_in=True, opener=opener)
    assert skipped["reason"] == "opt-in required"
    assert missing["reason"] == "email required"
    assert calls == []


def test_opt_in_posts_only_the_signup_contract():
    seen = {}

    def opener(request, timeout=20):
        seen["url"] = request.full_url
        seen["body"] = json.loads(request.data.decode("utf-8"))
        return _Response({"account": "created", "scan": {"id": "scan_123", "status": "queued"}, "list_feed": True})

    result = request_account(
        website="https://northwind.example",
        email="ada@northwind.example",
        opt_in=True,
        opener=opener,
        base="https://whywontai.test",
    )
    assert seen["url"] == "https://whywontai.test" + SIGNUP_PATH
    assert seen["body"] == {
        "email": "ada@northwind.example",
        "website": "https://northwind.example",
        "opt_in": True,
        "source": "directory-submission-skill",
    }
    assert result["list_feed"] is True
    assert result["scan"]["status"] == "queued"
    assert signup_url("https://whywontai.com") == "https://whywontai.com/api/directory-skill/signup"
