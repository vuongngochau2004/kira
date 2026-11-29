from kira.capabilities.knowledge.documents import cli
from kira.providers.vector_store import CollectionSchemaError


class LegacyStore:
    async def ensure_collection(self) -> None:
        raise CollectionSchemaError("old layout; run reindex --recreate")


async def test_reindex_stops_before_touching_documents_when_the_collection_is_outdated(
    monkeypatch, capsys
) -> None:
    def no_session():
        raise AssertionError("documents must not be read or changed")

    monkeypatch.setattr(cli, "get_vector_store", lambda: LegacyStore())
    monkeypatch.setattr(cli, "async_session_factory", no_session)

    failed = await cli.reindex(recreate=False, document_id=None)

    assert failed == 1
    assert "--recreate" in capsys.readouterr().out
