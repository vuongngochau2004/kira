"""Maintenance commands for documents.

    python -m kira.capabilities.knowledge.documents.cli reindex [--recreate] [--document ID]

``reindex`` re-runs the index stage (chunk, embed, write vectors) from the stored DocumentModel of every
parsed document (completed or failed), so no parsing or OCR happens. ``--recreate`` first drops and recreates the Qdrant
collection, which is required after the collection layout changes.
"""

import argparse
import asyncio
import uuid

from kira.db.session import async_session_factory
from kira.deps import document_repository, get_vector_store, index_document_service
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


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m kira.capabilities.knowledge.documents.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("reindex", help="re-run indexing from stored document models")
    command.add_argument("--recreate", action="store_true", help="drop and recreate the collection")
    command.add_argument("--document", type=uuid.UUID, help="only this document id")
    args = parser.parse_args()
    failed = asyncio.run(reindex(args.recreate, args.document))
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
