import argparse
import os
import sys

from dotenv import load_dotenv
from google.cloud import firestore

COLLECTION_NAME = "news_agent_memory_topics"


def reset_memory(project_id: str, collection_name: str = COLLECTION_NAME) -> int:
    print(f"🗑️ Clearing Firestore collection: {collection_name} in project {project_id}")
    db = firestore.Client(project=project_id)
    docs = db.collection(collection_name).stream()

    deleted = 0
    for doc in docs:
        doc.reference.delete()
        deleted += 1

    print(f"✅ Deleted {deleted} documents.")
    return deleted


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Deletes all documents in the Firestore topic vector collection."
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm destructive deletion of all documents in news_agent_memory_topics.",
    )
    args = parser.parse_args()

    project_id = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
    if not project_id:
        print("❌ Error: GOOGLE_CLOUD_PROJECT environment variable must be set.", file=sys.stderr)
        sys.exit(1)

    if not args.yes:
        print(
            f"⚠️ Destructive operation blocked: pass --yes to delete '{COLLECTION_NAME}' in '{project_id}'.",
            file=sys.stderr,
        )
        sys.exit(1)

    reset_memory(project_id=project_id)


if __name__ == "__main__":
    main()
