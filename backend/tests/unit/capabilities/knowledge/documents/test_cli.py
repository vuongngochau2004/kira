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


async def test_purge_deletes_only_old_unattached_documents_with_their_data(monkeypatch) -> None:
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from uuid import uuid4

    library = SimpleNamespace(id=uuid4(), user_id=uuid4(), storage_path="u/a.pdf")
    deleted, removed, cutoffs = [], [], []

    class Repository:
        async def list_library_documents(self, created_before):
            cutoffs.append(created_before)
            return [library]

        async def delete_document(self, document_id, user_id):
            deleted.append((document_id, user_id))
            return True

    async def remove(document_id, storage_path, store, storage):
        removed.append(storage_path)
        return SimpleNamespace(errors={})

    @asynccontextmanager
    async def session():
        yield None

    monkeypatch.setattr(cli, "async_session_factory", session)
    monkeypatch.setattr(cli, "document_repository", lambda db: Repository())
    monkeypatch.setattr(cli, "remove_document_data", remove)
    monkeypatch.setattr(cli, "get_vector_store", lambda: None)
    monkeypatch.setattr(cli, "get_storage", lambda: None)

    assert await cli.purge_user_library() == 0
    assert deleted == [(library.id, library.user_id)] and removed == ["u/a.pdf"]
    assert 86_399 < (cli.utc_now() - cutoffs[0]).total_seconds() < 86_460
