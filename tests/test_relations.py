import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from notion_mirror.models import LinkContext, RenderContext
from notion_mirror.renderers.common import get_page_relations, resolve_page_relations


class RelationsTests(unittest.TestCase):
    def make_context(self, relation_provider) -> RenderContext:
        return RenderContext(
            lookup={},
            link_context=LinkContext(local_by_page_id={}, notes_by_slug={}, future_by_page_id={}),
            block_children_provider=lambda _block_id: [],
            relation_property_provider=relation_provider,
        )

    def test_relation_property_fetches_full_paginated_items(self) -> None:
        page = {
            "id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "properties": {
                "프로젝트": {
                    "type": "relation",
                    "id": "proj-relation",
                    "has_more": True,
                    "relation": [{"id": "0" * 32}] * 25,
                }
            },
        }
        full_relations = [{"id": f"{index:032x}"} for index in range(30)]
        provider = Mock(return_value=full_relations)

        relations = get_page_relations(page, "프로젝트", self.make_context(provider))

        self.assertEqual(relations, full_relations)
        provider.assert_called_once_with("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "proj-relation")

    def test_resolve_page_relations_uses_lookup_targets(self) -> None:
        page = {
            "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            "properties": {
                "노트": {
                    "type": "relation",
                    "has_more": False,
                    "relation": [{"id": "cccccccccccccccccccccccccccccccc"}],
                }
            },
        }
        context = RenderContext(
            lookup={
                "cccccccccccccccccccccccccccccccc": {
                    "title": "연결 노트",
                    "target": "mirror/notes/linked-note",
                }
            },
            link_context=LinkContext(local_by_page_id={}, notes_by_slug={}, future_by_page_id={}),
            block_children_provider=lambda _block_id: [],
            relation_property_provider=lambda _page_id, _property_id: [],
        )
        reference_ids: set[str] = set()

        links = resolve_page_relations(page, "노트", context, reference_ids=reference_ids)

        self.assertEqual(links, ["[[mirror/notes/linked-note|연결 노트]]"])
        self.assertEqual(reference_ids, {"cccccccccccccccccccccccccccccccc"})

    def test_resolve_page_relations_sanitizes_obsidian_alias_reserved_chars(self) -> None:
        page = {
            "id": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            "properties": {
                "노트": {
                    "type": "relation",
                    "has_more": False,
                    "relation": [{"id": "cccccccccccccccccccccccccccccccc"}],
                }
            },
        }
        context = RenderContext(
            lookup={
                "cccccccccccccccccccccccccccccccc": {
                    "title": '(1) SF 단편 영화 "R\'ha" | [Presented] by DUST',
                    "target": "mirror/notes/linked-note",
                }
            },
            link_context=LinkContext(local_by_page_id={}, notes_by_slug={}, future_by_page_id={}),
            block_children_provider=lambda _block_id: [],
            relation_property_provider=lambda _page_id, _property_id: [],
        )

        links = resolve_page_relations(page, "노트", context)

        self.assertEqual(
            links,
            ['[[mirror/notes/linked-note|(1) SF 단편 영화 "R\'ha" ｜ ［Presented］ by DUST]]'],
        )


if __name__ == "__main__":
    unittest.main()
