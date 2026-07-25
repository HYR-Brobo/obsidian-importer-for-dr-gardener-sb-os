import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.notion_client import NotionClient


class FakeResponse:
    def json(self):
        return {"results": [], "has_more": False, "next_cursor": None}


class NotionClientQueryTests(unittest.TestCase):
    def test_live_query_omits_false_in_trash_body_field(self) -> None:
        client = NotionClient("secret")
        bodies = []

        def fake_request(_method, _url, *, json_body=None, **_kwargs):
            bodies.append(json_body)
            return FakeResponse()

        client.notion_request = fake_request

        client.query_data_source_filtered("data-source", in_trash=False)

        self.assertEqual(bodies, [{"page_size": 100}])

    def test_trash_query_sends_true_in_trash_body_field(self) -> None:
        client = NotionClient("secret")
        bodies = []

        def fake_request(_method, _url, *, json_body=None, **_kwargs):
            bodies.append(json_body)
            return FakeResponse()

        client.notion_request = fake_request

        client.query_data_source_filtered("data-source", in_trash=True, live_only=False)

        self.assertEqual(bodies, [{"in_trash": True, "page_size": 100}])


if __name__ == "__main__":
    unittest.main()
