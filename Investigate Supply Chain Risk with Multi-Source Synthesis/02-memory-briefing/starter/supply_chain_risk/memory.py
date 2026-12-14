"""Shared memory — a Chroma DB vector store all agents read from and write to.

Claims from every source are embedded with a local sentence-transformers model
(no API key, offline) so any step can semantically retrieve related claims
across sources — the basis for corroboration and conflict detection. Provenance
travels with each claim: the full `Claim` is serialized into metadata and
reconstructed on retrieval, so source/date/confidence survive the round-trip.

Production note: swap the local embedding function for a hosted embeddings
provider (e.g. Voyage AI) without changing the interface.
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

import chromadb
from chromadb.config import Settings
from chromadb.utils import embedding_functions

from .models import Claim

EMBED_MODEL = "all-MiniLM-L6-v2"
COLLECTION = "supply_chain_claims"


def _claim_id(claim: Claim) -> str:
    key = f"{claim.source}|{claim.metric_id}|{claim.claim}"
    return hashlib.sha1(key.encode()).hexdigest()


def _document(claim: Claim) -> str:
    return f"{claim.claim} {claim.evidence}"


class SharedMemory:
    """A Chroma-backed store of claims with semantic cross-source retrieval."""

    def __init__(self, embedding_model: str = EMBED_MODEL) -> None:
        self._client = chromadb.EphemeralClient(settings=Settings(anonymized_telemetry=False))
        embed: Any = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=embedding_model
        )
        # EphemeralClient shares one in-process system, so a fixed name would collide
        # across SharedMemory instances.
        self._collection: Any = self._client.create_collection(
            name=f"{COLLECTION}_{uuid.uuid4().hex}", embedding_function=embed
        )

    def add_claims(self, claims: list[Claim]) -> None:
        """Upsert claims; embeds claim+evidence, stores provenance as metadata."""
        if not claims:
            return
        # Chroma rejects repeated ids within one upsert, so key by id first.
        by_id = {_claim_id(c): c for c in claims}
        self._collection.upsert(
            ids=list(by_id),
            documents=[_document(c) for c in by_id.values()],
            # Metadata values must be scalars; claim_json carries the claim intact.
            metadatas=[
                {
                    "source": c.source,
                    "source_date": c.source_date.isoformat(),
                    "metric_id": c.metric_id,
                    "confidence": c.confidence,
                    "claim_json": c.model_dump_json(),
                }
                for c in by_id.values()
            ],
        )

    def _query(self, text: str, n_results: int) -> list[Claim]:
        n_results = min(n_results, self.count())
        if n_results < 1:
            return []
        result = self._collection.query(query_texts=[text], n_results=n_results)
        return self._hydrate(result["metadatas"][0])

    def _hydrate(self, metadatas: Any) -> list[Claim]:
        return [Claim.model_validate_json(str(m["claim_json"])) for m in metadatas]

    def search(self, query: str, k: int = 5) -> list[Claim]:
        """Return the k claims most semantically similar to `query`."""
        return self._query(query, k)

    def related_to(self, claim: Claim, k: int = 5) -> list[Claim]:
        """Return claims similar to `claim`, excluding the claim itself."""
        own_id = _claim_id(claim)
        # Ask for one extra: the claim itself is normally the nearest hit.
        hits = self._query(_document(claim), k + 1)
        return [c for c in hits if _claim_id(c) != own_id][:k]

    def count(self) -> int:
        return int(self._collection.count())
