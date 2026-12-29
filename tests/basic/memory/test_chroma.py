from threading import get_ident
from unittest.mock import Mock

import chromadb
import pytest

from marvin.memory.providers.chroma import ChromaMemory


@pytest.mark.parametrize("operation", ["add", "search", "delete"])
async def test_chroma_operations_leave_the_event_loop_free(operation: str) -> None:
    loop_thread = get_ident()
    client = Mock(spec=chromadb.ClientAPI)
    collection = Mock(spec=chromadb.Collection)
    provider = ChromaMemory(client=client)

    def get_collection(name: str) -> chromadb.Collection:
        assert get_ident() != loop_thread
        assert name == "memory-notes"
        return collection

    def check_worker(**kwargs: object) -> None:
        assert get_ident() != loop_thread

    def query(**kwargs: object) -> dict[str, list[list[str]]]:
        check_worker()
        return {"ids": [["note-id"]], "documents": [["note"]]}

    client.get_or_create_collection.side_effect = get_collection
    collection.add.side_effect = check_worker
    collection.delete.side_effect = check_worker
    collection.query.side_effect = query

    if operation == "add":
        memory_id = await provider.add("notes", "note")
        collection.add.assert_called_once_with(
            documents=["note"], metadatas=[{"id": memory_id}], ids=[memory_id]
        )
    elif operation == "search":
        assert await provider.search("notes", "text", n=3) == {"note-id": "note"}
        collection.query.assert_called_once_with(query_texts=["text"], n_results=3)
    else:
        await provider.delete("notes", "note-id")
        collection.delete.assert_called_once_with(ids=["note-id"])


async def test_chroma_search_propagates_query_errors() -> None:
    client = Mock(spec=chromadb.ClientAPI)
    client.get_or_create_collection.return_value.query.side_effect = RuntimeError(
        "query failed"
    )

    with pytest.raises(RuntimeError, match="query failed"):
        await ChromaMemory(client=client).search("notes", "text")
