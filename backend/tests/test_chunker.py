from app.rag.chunker import chunk_segments
from app.rag.parser import ParsedSegment


def test_chunking_preserves_page_and_order() -> None:
    content = "第一段。" * 200
    chunks = chunk_segments([ParsedSegment(content, page_no=3, section="测试")])
    assert len(chunks) > 1
    assert all(chunk.page_no == 3 for chunk in chunks)
    assert [chunk.chunk_no for chunk in chunks] == list(range(1, len(chunks) + 1))
