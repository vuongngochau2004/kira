"""Maintenance commands for documents.

    python -m kira.capabilities.knowledge.documents.cli reindex [--recreate] [--document ID]
    python -m kira.capabilities.knowledge.documents.cli purge-user-library --yes

``reindex`` re-runs the index stage (chunk, embed, write vectors) from the stored DocumentModel of every
parsed legal document (completed or failed), so no parsing or OCR happens. ``--recreate`` first drops and recreates the Qdrant
collection, which is required after the collection layout changes.

``purge-user-library`` deletes the documents of the removed personal library (every document older than a
day that is neither a chat attachment nor in the legal corpus) with their files, parsed models and vectors. Back up first: it cannot be undone.
"""

import argparse
import asyncio
import uuid
from datetime import timedelta

from kira.capabilities.knowledge.documents.delete import remove_document_data
from kira.db.models import utc_now
from kira.db.session import async_session_factory
from kira.deps import document_repository, get_storage, get_vector_store, index_document_service
from kira.providers.vector_store import CollectionSchemaError


async def reindex(recreate: bool, document_id: uuid.UUID | None) -> int:
    """Re-index every parsed document; returns the number that failed."""
    store = get_vector_store()
    if recreate:
        await store.recreate_collection()
        print("Recreated the Qdrant collection")
    else:
        try:
            await store.ensure_collection()  # stop before touching any document status
        except CollectionSchemaError as exc:
            print(exc)
            return 1
    async with async_session_factory() as session:
        targets = await document_repository(session).list_reindexable_documents(document_id)
    failed = 0
    for target_id, user_id in targets:
        async with async_session_factory() as session:
            result = await index_document_service(session).execute(target_id, user_id)
        failed += not result.success
        status = f"{result.chunk_count} chunks" if result.success else f"FAILED: {result.error}"
        print(f"{target_id}: {status}")
    print(f"Re-indexed {len(targets) - failed}/{len(targets)} documents")
    return failed


async def purge_user_library() -> int:
    """Delete every personal-library document; returns the number whose data was not fully removed."""
    # Uploads of a new chat stay unbound until its first turn, so recent ones are kept.
    async with async_session_factory() as session:
        documents = await document_repository(session).list_library_documents(
            utc_now() - timedelta(days=1)
        )
    failed = 0
    for document in documents:
        async with async_session_factory() as session:
            await document_repository(session).delete_document(document.id, document.user_id)
        report = await remove_document_data(
            document.id, document.storage_path, get_vector_store(), get_storage()
        )
        failed += bool(report.errors)
        print(f"{document.id}: {'FAILED ' + str(report.errors) if report.errors else 'deleted'}")
    print(f"Purged {len(documents) - failed}/{len(documents)} documents")
    return failed


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m kira.capabilities.knowledge.documents.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("reindex", help="re-run indexing from stored document models")
    command.add_argument("--recreate", action="store_true", help="drop and recreate the collection")
    command.add_argument("--document", type=uuid.UUID, help="only this document id")
    purge = commands.add_parser("purge-user-library", help="delete the personal-library documents")
    purge.add_argument("--yes", action="store_true", required=True, help="confirm the deletion")
    args = parser.parse_args()
    if args.command == "purge-user-library":
        failed = asyncio.run(purge_user_library())
    else:
        failed = asyncio.run(reindex(args.recreate, args.document))
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
