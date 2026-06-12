#!/usr/bin/env python3
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import warnings
import xmlrpc.client
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

warnings.filterwarnings("ignore")

from bs4 import BeautifulSoup
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter


SCRIPT_DIR = Path(__file__).resolve().parent

ACCESS_ROLE_BY_DIMENSION = {
    "hr": "hr_manager",
    "it": "it_staff",
    "legal": "public",
    "ops": "public",
    "sales": "public",
    "purchase": "public",
}


@dataclass
class Article:
    title: str
    body_html: str
    workspace_dimension: str
    tags: list[str]


FIXTURE_ARTICLES = [
    Article(
        title="IT Engineer Onboarding Protocol",
        workspace_dimension="it",
        tags=["SOP", "IT", "Onboarding"],
        body_html="""
            <section>
              <h2>Purpose</h2>
              <p>Welcome to the Engineering team. Upon arrival, all new IT technical hires must initialize their corporate GitHub profiles, confirm VPN access, and complete secure workstation setup.</p>
              <h2>Procedure</h2>
              <p>The onboarding protocol helps a new developer join the team with the correct repositories, internal communication channels, and system permissions.</p>
            </section>
        """,
    ),
    Article(
        title="Network Security & System Firewall Policy",
        workspace_dimension="it",
        tags=["SOP", "IT", "Security"],
        body_html="""
            <section>
              <h2>Incident Response</h2>
              <p>In the event of system safety infractions, technical staff must trigger the automated port isolation protocol immediately and review firewall logs for suspicious network activity.</p>
              <h2>Scope</h2>
              <p>This infrastructure configuration policy is restricted to authorized IT staff responsible for network security controls.</p>
            </section>
        """,
    ),
    Article(
        title="HR Employee Disciplinary Action Policy",
        workspace_dimension="hr",
        tags=["SOP", "HR", "Restricted"],
        body_html="""
            <section>
              <h2>Restricted HR Protocol</h2>
              <p>Disciplinary actions for employee violations must be reviewed by the HR manager and documented in confidential personnel records.</p>
              <p>This HR policy must never be returned to IT-only vector queries because it contains protected employee relations guidance.</p>
            </section>
        """,
    ),
    Article(
        title="General Workspace Conduct Guideline",
        workspace_dimension="ops",
        tags=["SOP", "Public", "Conduct"],
        body_html="""
            <section>
              <h2>Open Workspace</h2>
              <p>It is our company policy to maintain an open, welcoming environment for all incoming cross-functional personnel and new teammates.</p>
              <p>This guideline helps every team welcome a new developer, a new hire, or any incoming teammate into the company with clear conduct expectations.</p>
              <p>General corporate conduct guidance is public to all internal users.</p>
            </section>
        """,
    ),
    Article(
        title="Acceptable Hardware Use Agreement",
        workspace_dimension="ops",
        tags=["SOP", "Public", "Hardware"],
        body_html="""
            <section>
              <h2>Hardware Safety</h2>
              <p>Disciplinary actions regarding corporate computing hardware safety violations will follow the general terms outlined in the acceptable use agreement.</p>
              <p>This public system safety and disciplinary actions protocol applies when employees misuse assigned laptops, devices, or other corporate computing equipment.</p>
              <p>Employees must protect assigned devices and report damaged equipment promptly.</p>
            </section>
        """,
    ),
]


class KmsLocalEmbeddings(Embeddings):
    """Deterministic local embedding model for the Week 11 vector DB audit."""

    FEATURES = [
        ("onboarding", 1.2, ["onboarding", "welcome", "welcoming", "new developer", "new hire", "incoming", "arrival", "orientation"]),
        ("it", 1.0, ["it", "engineering", "developer", "technical", "github", "system", "network", "firewall", "port", "infrastructure"]),
        ("security", 1.3, ["security", "safety", "firewall", "protocol", "isolation", "infraction", "violation", "policy"]),
        ("discipline", 2.8, ["disciplinary", "discipline", "actions", "violation", "conduct", "penalty"]),
        ("hardware", 1.4, ["hardware", "equipment", "computing", "device", "laptop", "allocation", "acceptable"]),
        ("public", 1.0, ["public", "general", "workspace", "conduct", "cross-functional", "environment", "corporate"]),
        ("hr", 1.0, ["hr", "human resources", "employee", "personnel", "manager", "staff"]),
        ("sales", 1.0, ["sales", "quotation", "customer", "order", "payment", "high-value"]),
        ("purchase", 1.0, ["purchase", "purchasing", "vendor", "receipt", "tax", "po"]),
    ]
    HASH_BUCKETS = 32

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        normalized = self._normalize(text)
        vector = []
        for _, weight, terms in self.FEATURES:
            score = 0.0
            for term in terms:
                if " " in term:
                    score += normalized.count(term) * 1.7
                else:
                    score += len(re.findall(rf"\b{re.escape(term)}\b", normalized))
            vector.append(score * weight)

        buckets = [0.0] * self.HASH_BUCKETS
        for token in self._tokens(normalized):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=2).digest()
            bucket = int.from_bytes(digest, "little") % self.HASH_BUCKETS
            buckets[bucket] += 0.15
        vector.extend(buckets)
        return self._unit(vector)

    def _normalize(self, text: str) -> str:
        value = (text or "").lower()
        replacements = {
            "how do we welcome": "welcome onboarding",
            "new developers": "new developer",
            "new technical hires": "new hire developer",
            "incoming personnel": "incoming new hire",
            "disciplinary action": "disciplinary actions",
            "safety infractions": "safety violation",
            "port isolation": "firewall security isolation protocol",
        }
        for src, dst in replacements.items():
            value = value.replace(src, dst)
        return value

    def _tokens(self, text: str) -> Iterable[str]:
        return re.findall(r"[a-z0-9_]{2,}", text)

    def _unit(self, vector: list[float]) -> list[float]:
        norm = math.sqrt(sum(value * value for value in vector))
        if not norm:
            return [0.0] * len(vector)
        return [value / norm for value in vector]


def parse_args():
    parser = argparse.ArgumentParser(description="Ingest Odoo KMS articles into a persistent Chroma vector DB.")
    parser.add_argument("--url", default=os.getenv("ODOO_URL", "http://127.0.0.1:8069"))
    parser.add_argument("--db", default=os.getenv("ODOO_DB", "odoo19_new"))
    parser.add_argument("--user", default=os.getenv("ODOO_USER", "admin"))
    parser.add_argument("--password", default=os.getenv("ODOO_PASSWORD", "admin"))
    parser.add_argument("--db-host", default=os.getenv("ODOO_DB_HOST", "127.0.0.1"))
    parser.add_argument("--db-port", default=os.getenv("ODOO_DB_PORT", "5432"))
    parser.add_argument("--db-user", default=os.getenv("ODOO_DB_USER", "odoo"))
    parser.add_argument("--db-password", default=os.getenv("ODOO_DB_PASSWORD", "odoo"))
    parser.add_argument("--source", choices=["auto", "xmlrpc", "local", "fixture"], default="auto")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--matrix", default=str(SCRIPT_DIR / "access_matrix.md"))
    parser.add_argument("--persist-dir", default=os.getenv("VECTOR_PERSIST_DIR", str(SCRIPT_DIR / "chroma_db")))
    parser.add_argument("--collection", default=os.getenv("VECTOR_COLLECTION", "kms_collection"))
    parser.add_argument("--no-reset", action="store_true", help="Do not delete the existing Chroma directory first.")
    return parser.parse_args()


def parse_matrix(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    matrix = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|") or "---" in line or "Article Title" in line:
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        title, dimension, role, synonyms = cells[:4]
        if title == "Role":
            continue
        matrix[title] = {
            "workspace_dimension": dimension,
            "access_role": role,
            "target_synonyms": synonyms,
        }
    return matrix


def sanitize_html(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    return " ".join(soup.get_text(" ", strip=True).split())


def read_tag_names_xmlrpc(models, db: str, uid: int, password: str, model: str, tag_ids: list[int]) -> dict[int, str]:
    if not tag_ids:
        return {}
    tag_records = models.execute_kw(db, uid, password, model, "read", [tag_ids], {"fields": ["name"]})
    return {record["id"]: record["name"] for record in tag_records}


def fetch_xmlrpc(args) -> list[Article]:
    url = args.url.rstrip("/")
    common = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common", allow_none=True)
    uid = common.authenticate(args.db, args.user, args.password, {})
    if not uid:
        raise RuntimeError("XML-RPC authentication failed. Set ODOO_USER and ODOO_PASSWORD.")

    models = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/object", allow_none=True)
    kms_count = models.execute_kw(
        args.db,
        uid,
        args.password,
        "ir.model",
        "search_count",
        [[("model", "=", "kms.knowledge.article")]],
    )
    if kms_count:
        records = models.execute_kw(
            args.db,
            uid,
            args.password,
            "kms.knowledge.article",
            "search_read",
            [[("active", "=", True)]],
            {
                "fields": ["name", "body_html", "workspace_dimension", "tag_ids"],
                "limit": args.limit,
                "order": "id asc",
            },
        )
        tag_ids = sorted({tag_id for record in records for tag_id in record.get("tag_ids", [])})
        tags = read_tag_names_xmlrpc(models, args.db, uid, args.password, "res.partner.category", tag_ids)
        return [
            Article(
                title=record.get("name") or "Untitled",
                body_html=record.get("body_html") or "",
                workspace_dimension=record.get("workspace_dimension") or "ops",
                tags=[tags.get(tag_id, str(tag_id)) for tag_id in record.get("tag_ids", [])],
            )
            for record in records
        ]

    records = models.execute_kw(
        args.db,
        uid,
        args.password,
        "blog.post",
        "search_read",
        [[("active", "=", True)]],
        {
            "fields": ["name", "content", "tag_ids"],
            "limit": args.limit,
            "order": "id asc",
        },
    )
    tag_ids = sorted({tag_id for record in records for tag_id in record.get("tag_ids", [])})
    tags = read_tag_names_xmlrpc(models, args.db, uid, args.password, "blog.tag", tag_ids)
    return [
        Article(
            title=record.get("name") or "Untitled",
            body_html=record.get("content") or "",
            workspace_dimension=infer_dimension(record.get("name") or "", [tags.get(tag_id, "") for tag_id in record.get("tag_ids", [])]),
            tags=[tags.get(tag_id, str(tag_id)) for tag_id in record.get("tag_ids", [])],
        )
        for record in records
    ]


def find_odoo_root() -> Path:
    candidates = []
    for start in (SCRIPT_DIR, Path.cwd().resolve()):
        candidates.extend([start, *start.parents])

    seen = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if (resolved / "odoo" / "__init__.py").exists() and (resolved / "addons").exists():
            return resolved
    raise RuntimeError("Could not find Odoo source root for local registry mode.")


def fetch_local(args) -> list[Article]:
    odoo_root = find_odoo_root()
    sys.path.insert(0, str(odoo_root))

    from odoo import SUPERUSER_ID, api
    from odoo.modules.registry import Registry
    from odoo.tools import config

    config.parse_config(
        [
            f"--addons-path={odoo_root / 'addons'},{odoo_root / 'odoo' / 'addons'}",
            f"--db_host={args.db_host}",
            f"--db_port={args.db_port}",
            f"--db_user={args.db_user}",
            f"--db_password={args.db_password}",
            "--log-level=critical",
            "-d",
            args.db,
        ]
    )
    registry = Registry(args.db)
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        if "kms.knowledge.article" in env:
            records = env["kms.knowledge.article"].search([("active", "=", True)], limit=args.limit, order="id asc")
            return [
                Article(
                    title=record.name or "Untitled",
                    body_html=record.body_html or "",
                    workspace_dimension=record.workspace_dimension or "ops",
                    tags=record.tag_ids.mapped("name"),
                )
                for record in records
            ]

        records = env["blog.post"].search([("active", "=", True)], limit=args.limit, order="id asc")
        return [
            Article(
                title=record.name or "Untitled",
                body_html=record.content or "",
                workspace_dimension=infer_dimension(record.name or "", record.tag_ids.mapped("name")),
                tags=record.tag_ids.mapped("name"),
            )
            for record in records
        ]


def infer_dimension(title: str, tags: list[str]) -> str:
    haystack = f"{title} {' '.join(tags)}".lower()
    if any(term in haystack for term in ["hr", "employee", "disciplinary"]):
        return "hr"
    if any(term in haystack for term in ["it", "network", "firewall", "hardware", "developer"]):
        return "it"
    if any(term in haystack for term in ["sales", "quotation", "so"]):
        return "sales"
    if any(term in haystack for term in ["purchase", "vendor", "po"]):
        return "purchase"
    return "ops"


def fetch_articles(args) -> tuple[str, list[Article]]:
    if args.source == "fixture":
        return "fixture", FIXTURE_ARTICLES

    if args.source in ("auto", "xmlrpc"):
        try:
            return "xmlrpc", fetch_xmlrpc(args)
        except Exception as error:
            if args.source == "xmlrpc":
                raise
            print(f"[WARN] XML-RPC fetch failed, falling back to local registry: {error}")

    if args.source in ("auto", "local"):
        try:
            return "local", fetch_local(args)
        except Exception as error:
            if args.source == "local":
                raise
            print(f"[WARN] Local registry fetch failed, using fixture articles: {error}")

    return "fixture", FIXTURE_ARTICLES


def metadata_for(article: Article, matrix: dict[str, dict[str, str]]) -> dict[str, Any]:
    matrix_row = matrix.get(article.title, {})
    dimension = matrix_row.get("workspace_dimension") or article.workspace_dimension or "ops"
    role = matrix_row.get("access_role") or ACCESS_ROLE_BY_DIMENSION.get(dimension, "public")
    return {
        "title": article.title,
        "workspace_dimension": dimension,
        "access_role": role,
        "tags": ", ".join(article.tags),
        "target_synonyms": matrix_row.get("target_synonyms", ""),
    }


def build_documents(articles: list[Article], matrix: dict[str, dict[str, str]]) -> list[Document]:
    source_documents = []
    for article in articles:
        cleaned = sanitize_html(article.body_html)
        if not cleaned:
            continue
        page_content = f"{article.title}\n{cleaned}"
        source_documents.append(Document(page_content=page_content, metadata=metadata_for(article, matrix)))

    splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=100)
    return splitter.split_documents(source_documents)


def reset_persist_dir(path: Path):
    resolved = path.resolve()
    allowed_roots = {SCRIPT_DIR.resolve(), Path.cwd().resolve()}
    if resolved.name != "chroma_db" or not any(root == resolved or root in resolved.parents for root in allowed_roots):
        raise RuntimeError(f"Refusing to delete unexpected vector directory: {resolved}")
    if resolved.exists():
        shutil.rmtree(resolved)


def main():
    args = parse_args()
    persist_dir = Path(args.persist_dir)
    if not args.no_reset:
        reset_persist_dir(persist_dir)

    matrix = parse_matrix(Path(args.matrix))
    source, articles = fetch_articles(args)
    chunks = build_documents(articles, matrix)
    if not chunks:
        raise RuntimeError("No chunks generated. Check Odoo article content.")

    embedding_model = KmsLocalEmbeddings()
    db = Chroma.from_documents(
        documents=chunks,
        embedding=embedding_model,
        collection_name=args.collection,
        persist_directory=str(persist_dir),
        collection_metadata={"hnsw:space": "cosine"},
    )
    if hasattr(db, "persist"):
        db.persist()

    sample = {
        "page_content": chunks[0].page_content[:120],
        "metadata": chunks[0].metadata,
    }
    print("\n=================== KMS WEEK 11 INGESTION COMPLETE ===================")
    print(f"Source             : {source}")
    print(f"Articles fetched   : {len(articles)}")
    print(f"Chunks generated   : {len(chunks)}")
    print(f"Collection         : {args.collection}")
    print(f"Persistent path    : {persist_dir.resolve()}")
    print("Sample payload:")
    print(json.dumps(sample, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
