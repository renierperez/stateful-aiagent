from datetime import datetime, timedelta, timezone
import logging
import os
from typing import Any, Dict, List, Optional, Tuple

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from google.cloud.firestore_v1.base_vector_query import DistanceMeasure
from google.cloud.firestore_v1.vector import Vector

from news_agent.genai_config import (
    DEFAULT_EMBEDDING_DIM,
    create_genai_client,
    resolve_embedding_model_name,
)


class NewsMemory:
    def __init__(
        self,
        collection_name: str = "news_agent_memory",
        api_key: Optional[str] = None,
        project_id: Optional[str] = None,
        location: Optional[str] = None,
        embedding_model: Optional[str] = None,
        embedding_dim: int = DEFAULT_EMBEDDING_DIM,
    ):
        self.collection_name = collection_name
        self.embedding_model = resolve_embedding_model_name(embedding_model)
        self.embedding_dim = embedding_dim

        embedding_location = (
            location
            or os.environ.get("EMBEDDING_LOCATION")
            or os.environ.get("GOOGLE_CLOUD_LOCATION")
        )
        self.genai_client, use_vertexai, effective_project, effective_location = create_genai_client(
            api_key=api_key,
            project_id=project_id,
            location=embedding_location,
            timeout_ms=30_000,
        )

        self.db = firestore.Client(project=effective_project) if effective_project else firestore.Client()
        self.collection_ref = self.db.collection(self.collection_name)
        self.topics_collection_ref = self.db.collection(f"{self.collection_name}_topics")

        mode_label = (
            f"Vertex AI (Project: {effective_project}, Location: {effective_location})"
            if use_vertexai
            else "AI Studio"
        )
        logging.info(
            "NewsMemory: GenAI Client inicializado con %s. Embedding: %s (%dd).",
            mode_label,
            self.embedding_model,
            self.embedding_dim,
        )
        logging.info("Conectado a Firestore, colección: %s", self.collection_name)

    def _embed_text(self, text: str) -> List[float]:
        from google.genai import types

        result = self.genai_client.models.embed_content(
            model=self.embedding_model,
            contents=text,
            config=types.EmbedContentConfig(output_dimensionality=self.embedding_dim),
        )
        embeddings = getattr(result, "embeddings", None) or []
        if not embeddings or not getattr(embeddings[0], "values", None):
            raise RuntimeError("Embedding response did not include vector values.")
        values = list(embeddings[0].values)
        if len(values) != self.embedding_dim:
            raise ValueError(
                f"Expected {self.embedding_dim}-dim embedding from {self.embedding_model}, got {len(values)}"
            )
        return values

    def get_recent_summaries(self, days: int = 3) -> List[Dict[str, Any]]:
        """Recupera los resúmenes de los últimos 'days' días."""
        try:
            clamped_days = max(1, min(int(days), 30))
            cutoff_date = datetime.now(timezone.utc) - timedelta(days=clamped_days)
            docs = (
                self.collection_ref.where(filter=FieldFilter("timestamp", ">=", cutoff_date))
                .order_by("timestamp", direction=firestore.Query.DESCENDING)
                .stream()
            )
            summaries = [doc.to_dict() for doc in docs]
            logging.info("Recuperados %d resúmenes de los últimos %d días.", len(summaries), clamped_days)
            return summaries
        except Exception as e:
            logging.error("Error al recuperar resúmenes de Firestore: %s", e)
            return []

    def get_recent_summaries_compact(self, days: int = 3) -> List[Dict[str, Any]]:
        """Recupera una vista compacta (sin HTML crudo) de resúmenes recientes para evitar inflar contexto."""
        raw = self.get_recent_summaries(days=days)
        compact: List[Dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            ts = item.get("timestamp")
            ts_iso = ts.isoformat() if hasattr(ts, "isoformat") else str(ts or "")
            topics = item.get("topics_covered") or []
            if not isinstance(topics, list):
                topics = [str(topics)]
            compact.append(
                {
                    "timestamp": ts_iso,
                    "topics_covered": [str(t) for t in topics if t],
                    "news_hash": str(item.get("news_hash") or ""),
                }
            )
        return compact

    def save_summary(self, topics_covered: List[str], summary_text: str, news_hash: str) -> bool:
        """Computes 768d embeddings first and atomically commits summary + topic vectors in one batch."""
        try:
            timestamp = datetime.now(timezone.utc)
            clean_topics = [str(t).strip() for t in (topics_covered or []) if str(t).strip()]

            # 1. Compute embeddings BEFORE touching Firestore so total embedding failure leaves zero orphans
            embedded_topics: List[Tuple[str, List[float]]] = []
            failed_topics = 0
            for topic in clean_topics:
                try:
                    embedded_topics.append((topic, self._embed_text(topic)))
                except Exception as e:
                    failed_topics += 1
                    logging.error("Error al generar embedding para tema '%s': %s", topic, e)

            if clean_topics and not embedded_topics:
                logging.error(
                    "Abortando escritura en Firestore: fallaron TODOS los embeddings (%d/%d).",
                    failed_topics,
                    len(clean_topics),
                )
                return False

            # 2. Commit summary + embedded topic vectors atomically in one Firestore WriteBatch
            batch = self.db.batch()
            summary_ref = self.collection_ref.document()
            batch.set(
                summary_ref,
                {
                    "timestamp": timestamp,
                    "topics_covered": clean_topics,
                    "summary_text": summary_text,
                    "news_hash": news_hash,
                    "embedding_model": self.embedding_model,
                },
            )
            for topic, embedding in embedded_topics:
                topic_ref = self.topics_collection_ref.document()
                batch.set(
                    topic_ref,
                    {
                        "topic": topic,
                        "embedding": Vector(embedding),
                        "embedding_model": self.embedding_model,
                        "timestamp": timestamp,
                        "summary_id": summary_ref.id,
                    },
                )
            batch.commit()

            if failed_topics > 0:
                logging.warning(
                    "Resumen guardado en Firestore (%s) con %d/%d embeddings exitosos (%d fallidos).",
                    summary_ref.id,
                    len(embedded_topics),
                    len(clean_topics),
                    failed_topics,
                )
            else:
                logging.info(
                    "Resumen y %d tema(s) guardados atómicamente en Firestore (%s).",
                    len(embedded_topics),
                    summary_ref.id,
                )
            return True
        except Exception as e:
            logging.error("Error al guardar resumen en Firestore: %s", e)
            return False

    def find_similar_topics(self, topic_text: str, limit: int = 5, threshold: float = 0.8) -> List[str]:
        """Busca temas similares usando búsqueda vectorial (COSINE) en Firestore."""
        try:
            query_embedding = self._embed_text(topic_text)
            distance_threshold = max(0.0, min(1.0, 1.0 - float(threshold)))

            results = self.topics_collection_ref.find_nearest(
                vector_field="embedding",
                query_vector=Vector(query_embedding),
                distance_measure=DistanceMeasure.COSINE,
                limit=limit,
                distance_threshold=distance_threshold,
            ).stream()

            similar_topics: List[str] = []
            for doc in results:
                data = doc.to_dict() or {}
                topic = data.get("topic")
                if topic:
                    similar_topics.append(topic)
            return similar_topics
        except Exception as e:
            logging.warning("Búsqueda vectorial falló (posiblemente falta índice): %s", e)
            return []
