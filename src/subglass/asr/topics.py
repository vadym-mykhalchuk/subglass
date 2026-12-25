"""What the recogniser is told about the topic: a short prompt for Whisper, terms for Parakeet.

Never load the full glossary into Whisper.
"""

from collections.abc import Iterable

from subglass.config.schema import SPOKEN, SubGlassConfig
from subglass.glossary.loader import GlossaryEntry

# Steers Whisper towards the right spelling of terms it rarely hears.
TOPIC_HINTS = {
    "general": "",
    "software": (
        "Software engineering talk: threads, Kubernetes, Docker, Redis, "
        "PostgreSQL, CI/CD, JSON, TypeScript, Node.js, C++, C#, sharding, "
        "deadlock, cache hit, event loop."
    ),
    "backend": (
        "Backend systems: PostgreSQL, SQL, Redis, sharding, gRPC, Kafka, "
        "cache miss, REST API, deadlock, throughput."
    ),
    "devops": (
        "Infrastructure: Kubernetes, Helm, Docker, Terraform, AWS, "
        "CI/CD, GitHub Actions, deployment, rollback, pod."
    ),
    "frontend": (
        "Web development: TypeScript, JavaScript, React, Node.js, Vue, "
        "CSS, DOM, closure, promise, async, event loop."
    ),
    "ai": (
        "Machine learning: Python, PyTorch, inference, attention, "
        "embeddings, tokenizer, CUDA, GPU, training, LLM."
    ),
}

# The parts of the glossary that belong to a topic. "Software" takes all of them.
_TOPIC_CATEGORIES = {
    "backend": "programming languages databases networking distributed_systems concurrency "
    "performance security testing",
    "devops": "devops infrastructure operating_systems networking distributed_systems security "
    "version_control performance",
    "frontend": "frontend programming languages type_systems networking performance testing media",
    "ai": "ai programming languages hardware performance graphics databases",
}


def topic_hint(config: SubGlassConfig) -> str:
    """The English hint also makes Whisper write "Redis" in Russian and Ukrainian speech."""
    known = config.translation.source_lang in ("auto", *SPOKEN)
    return TOPIC_HINTS[config.asr.topic] if known else ""


def topic_terms(entries: Iterable[GlossaryEntry]) -> dict[str, list[str]]:
    """The hint of each topic -> its terms. Words that people also say outside IT stay out."""
    special = [entry for entry in entries if not entry.required_context]
    return {
        hint: [
            entry.canonical_term
            for entry in special
            if topic == "software" or entry.category in _TOPIC_CATEGORIES[topic].split()
        ]
        for topic, hint in TOPIC_HINTS.items()
        if hint
    }
