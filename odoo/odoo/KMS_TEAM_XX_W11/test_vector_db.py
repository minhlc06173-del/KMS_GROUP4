#!/usr/bin/env python3
import argparse
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from langchain_chroma import Chroma

from ingest_to_vector import KmsLocalEmbeddings


SCRIPT_DIR = Path(__file__).resolve().parent

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def parse_args():
    parser = argparse.ArgumentParser(description="Run Week 11 vector database semantic and access-control checks.")
    parser.add_argument("--persist-dir", default=os.getenv("VECTOR_PERSIST_DIR", str(SCRIPT_DIR / "chroma_db")))
    parser.add_argument("--collection", default=os.getenv("VECTOR_COLLECTION", "kms_collection"))
    return parser.parse_args()


def print_match(prefix: str, index: int, doc):
    print(f"[{index}] {prefix}:")
    print(f"    -> Source Title : {doc.metadata.get('title')}")
    print(f"    -> Access Role  : {doc.metadata.get('access_role')}")
    print(f"    -> Snippet      : {doc.page_content[:130]}...\n")


def main():
    args = parse_args()
    persist_path = Path(args.persist_dir)
    if not persist_path.exists():
        raise SystemExit(f"Missing vector DB at {persist_path}. Run: python ingest_to_vector.py")

    embedding_model = KmsLocalEmbeddings()
    db = Chroma(
        persist_directory=str(persist_path),
        embedding_function=embedding_model,
        collection_name=args.collection,
    )

    print("\n=================== RUNNING KMS WEEK 11 AUDIT ===================")

    query_synonym = "How do we welcome a new developer into the team?"
    results_semantic = db.similarity_search(query_synonym, k=2)
    print(f"\n[TEST A] Semantic Search Results for Query: '{query_synonym}'")
    print("-" * 65)
    for index, doc in enumerate(results_semantic, start=1):
        print_match("MATCH FOUND", index, doc)

    query_shared = "System safety and disciplinary actions protocol"
    it_user_filter = {"$or": [{"access_role": "it_staff"}, {"access_role": "public"}]}
    results_filtered = db.similarity_search(query_shared, k=2, filter=it_user_filter)
    print("\n[TEST B] Simulating User with 'it_staff' Role (FILTER: access_role == it_staff OR public)")
    print("-" * 65)
    for index, doc in enumerate(results_filtered, start=1):
        print_match("SECURE MATCH FOUND", index, doc)

    leaked = [doc for doc in results_filtered if doc.metadata.get("access_role") == "hr_manager"]
    if leaked:
        titles = ", ".join(doc.metadata.get("title", "Untitled") for doc in leaked)
        raise SystemExit(f"SECURITY FAILURE: hr_manager document leaked into TEST B: {titles}")

    print("=================================================================")
    print("SECURITY CHECK PASSED: no hr_manager chunks appeared in TEST B.")


if __name__ == "__main__":
    main()
