from app.rag.bm25 import BM25Index, tokenize


def test_chinese_bigram_tokenizer() -> None:
    assert "安全" in tokenize("安全间隔期")
    assert "间隔" in tokenize("安全间隔期")
    assert "pd20090123" in tokenize("PD20090123")


def test_bm25_ranks_matching_document_first() -> None:
    index = BM25Index(
        [
            "安全间隔期不足时不得直接放行。",
            "合格证签发需要检测记录。",
            "检测结果不合格时必须复测。",
        ]
    )
    scores = index.scores("安全间隔期不足")
    assert scores[0] > scores[1]
    assert scores[0] > scores[2]
