"""BM25 tokenization tests covering non-Latin (Amharic) script."""

from src.retrieval.bm25 import BM25Index


def test_bm25_matches_amharic_query(tmp_path):
    index = BM25Index(persist_path=str(tmp_path / "bm25.pkl"))
    index.build(
        documents=[
            "ፎቶሲንቴሲስ በዕፅዋት ውስጥ ይከናወናል።",
            "ኃይል በሙቀት ወደ ሌላ ቅርጽ ይቀየራል።",
            "ሴል የሕይወት መሠረታዊ አሃድ ነው።",
        ],
        ids=["am-1", "am-2", "am-3"],
        metadatas=[{}, {}, {}],
    )

    results = index.search("ሴል ምንድን ነው", n_results=1)

    assert [r["doc_id"] for r in results] == ["am-3"]
    assert results[0]["score"] > 0
