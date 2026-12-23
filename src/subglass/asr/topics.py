"""Short prompts for speech about IT. Never load the full glossary into Whisper."""

from subglass.config.schema import SPOKEN, SubGlassConfig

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


DOMAIN_HINT = TOPIC_HINTS["software"]


def topic_hint(config: SubGlassConfig) -> str:
    """The English hint also makes Whisper write "Redis" in Russian and Ukrainian speech."""
    known = config.translation.source_lang in ("auto", *SPOKEN)
    return TOPIC_HINTS[config.asr.topic] if known else ""
