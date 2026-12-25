import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from subglass.config.loader import asset_path
from subglass.glossary.loader import GlossaryRepository, LocalJsonGlossaryRepository
from subglass.glossary.matcher import GlossaryMatcher, keep_tags_to_nmt_tokens

CORE = asset_path("assets/glossaries/en_it_core.json")


@pytest.fixture(scope="module")
def matcher() -> GlossaryMatcher:
    return GlossaryMatcher(LocalJsonGlossaryRepository([CORE]).entries())


def locked(matcher: GlossaryMatcher, text: str) -> list[str]:
    _, matches = matcher.protect(text, "exact", "nmt_token")
    assert all(text[m.start_char : m.end_char] == m.matched_surface for m in matches)
    return [m.matched_surface for m in matches]


def test_core_pack_content() -> None:
    entries = LocalJsonGlossaryRepository([CORE]).entries()
    terms = {e.canonical_term for e in entries.values()}
    assert len(terms) >= 80
    assert terms >= {
        *("closure", "deadlock", "sharding", "mutex", "event loop", "race condition"),
        *("C++", "C#", ".NET", "Node.js", "CI/CD", "TCP/IP"),
        *("LLM", "embedding", "API", "kernel", "frontend", "commit", "phishing", "SQLite"),
    }
    spellings = [s.lower() for e in entries.values() for s in (e.canonical_term, *e.aliases)]
    assert len(spellings) == len(set(spellings))  # one spelling must not have two definitions
    assert all(e.uk_gloss and e.ru_gloss for e in entries.values())
    # Short enough to read while the video goes on.
    for e in entries.values():
        for text in (e.definition_short, e.definition_ru, e.definition_en):
            assert 25 < len(text) <= 135, (e.term_id, text)
        assert not set("ІіЇїЄєҐґ") & set(e.definition_ru + e.ru_gloss), e.term_id
        assert not re.search("[А-Яа-яІіЇїЄєҐґ]", e.definition_en), e.term_id


@pytest.mark.parametrize(
    ("text", "protected"),
    [
        (
            "A closure captures variables from its lexical scope.",
            "A GLOSS00 captures variables from its lexical scope.",
        ),
        (
            "Two threads entered a deadlock waiting on mutexes.",
            "Two threads entered a GLOSS00 waiting on GLOSS01.",
        ),
        (
            "Horizontal sharding distributes database writes across nodes.",
            "Horizontal GLOSS00 distributes database writes across nodes.",
        ),
    ],
)
def test_terms_become_tokens(matcher: GlossaryMatcher, text: str, protected: str) -> None:
    assert matcher.protect(text, "exact", "nmt_token")[0] == protected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("C++, C# and .NET, or Node.js?", ["C++", "C#", ".NET", "Node.js"]),
        ("our CI/CD over TCP/IP.", ["CI/CD", "TCP/IP"]),
        ("ASP.NET is not .NET", ["ASP.NET", ".NET"]),
        ("AC++B and digits in C++17", []),
        ("The event loop hit a race condition", ["event loop", "race condition"]),
        ("a distributed lock", ["distributed lock"]),
        ("closures and Deadlocks", ["closures", "Deadlocks"]),
        ("enclosure, foreclosure", []),
        ("", []),
    ],
)
def test_token_boundaries(matcher: GlossaryMatcher, text: str, expected: list[str]) -> None:
    assert locked(matcher, text) == expected


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("The road closure lasted a week.", 0),
        ("A lexical closure is a function.", 1),
        ("We discussed road closure and then lexical closure in JS.", 1),
        ("After the road, closure of the function matters.", 1),
        ("I promise you will like it.", 0),
        ("The promise resolves with JSON.", 2),
        ("He used Node.js for the promise chain", 2),
        ("Rust on the old car", 0),
        ("the Rust compiler", 2),
        ("Franz Kafka wrote novels, Kafka stores events", 1),
        ("The V8 engine compiles code", 1),
        ("The car with a V8 engine has no code", 0),
        ("The paper used a page size of 4K", 1),
    ],
)
def test_context_rules(matcher: GlossaryMatcher, text: str, count: int) -> None:
    assert len(locked(matcher, text)) == count


@pytest.mark.parametrize(
    "text",
    [
        "I left my heart in a cookie jar next to the kitchen window.",
        "The transformer on the power line exploded last night.",
        "Taylor Swift released another album this year.",
        "We drifted on a raft down the river for three days.",
        "At the helm of the company she made bold choices.",
        "Pandas eat bamboo for most of the day.",
        "You have to commit to the plan and stick with it.",
        "Pass me a knife and a fork, please.",
        "A bug crawled across the table during dinner.",
        "The legal framework for data protection is old.",
        "There is a backlog of cases in the courts.",
        "The nuclear meltdown forced people to leave the city.",
        "Kids were playing in the sandbox behind the house.",
        "Acid rain damaged the old statues.",
        "The ram climbed the steep rock with an old rag on its horn.",
        "There is a kernel of truth in his story.",
        "She was the MVP of the final game.",
        "The medicine has side effects like headache.",
        "The front end of the car was damaged.",
        "He will exploit every weakness of the other team.",
        "The mock exam was harder than the real one.",
        "Gil locked the front door and went home.",
        "The lamp plugs into a wall socket.",
        "Home ownership costs more over a lifetime.",
        "The playwright's scripts were performed in London last year.",
        "A blood test showed low selenium levels.",
        "Read their bios on the festival website.",
        "The dropout rate of the training program was very high.",
        "We share a shared memory of that summer by the lake.",
        "Her chain of thought was interrupted by the phone.",
        "He tries strings of different thickness on his guitar.",
        "A postmortem examination showed the cause of death.",
        "I vacuum under the tables every Saturday.",
        "The interpreter translated the president's speech into French.",
        "He tore his ACL during the football game.",
        "The man in the middle of the room is my uncle.",
        "Santa and his elf packed the presents.",
        "The fuse blew when I plugged in the kettle.",
        "We watched a soap opera and bought a bar of soap.",
        "The level of detail in this painting is amazing.",
        "I frame the picture on one hot summer day.",
        "The tower of Babel was never finished.",
        "He walked in with a lot of swagger.",
        "My nan makes the best apple pie.",
        "Our insurance offers a PPO plan.",
        "The red team won the football match.",
        "Deflate the air mattress before you pack it.",
        "The basic block of the house was built in 1950.",
        "Fish swim upstream to lay their eggs in the river",
        "The kids jump on the trampoline in the garden",
        "Every tenant pays the rent on Friday",
        "We can't risk five people getting hurt",
        "Taylor Swift played three concerts",
        "A firm handshake is a good start",
        "We had dinner at a little Indian restaurant",
    ],
)
def test_everyday_words_are_left_alone(matcher: GlossaryMatcher, text: str) -> None:
    assert locked(matcher, text) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("We run inference on a GPU with this model", ["inference", "GPU"]),
        ("The browser sends the cookie back", ["cookie"]),
        ("Every commit in the repository is tested", ["commit", "repository"]),
        ("a buffer overflow in the Linux kernel", ["buffer overflow", "Linux", "kernel"]),
        ("side-channel attacks on the CPU", ["side-channel attacks", "CPU"]),
        ("The frontend calls our REST API", ["frontend", "REST API"]),
        ("The GIL prevents Python threads from running", ["GIL", "Python"]),
        ("store the password with a salt and hash it with bcrypt", ["salt", "bcrypt"]),
        ("Compaction in RocksDB", ["Compaction", "RocksDB"]),
        ("ownership rules in Rust", ["ownership", "Rust"]),
        ("We fine-tune the LLM with PPO", ["LLM", "PPO"]),
        ("The ELF header of the binary", ["ELF"]),
        ("the phi function of a basic block", ["phi function", "basic block"]),
        ("B+ trees and H.264", ["B+ trees", "H.264"]),
    ],
)
def test_same_words_are_terms_in_an_it_talk(
    matcher: GlossaryMatcher, text: str, expected: list[str]
) -> None:
    assert locked(matcher, text) == expected


@pytest.mark.parametrize(
    ("heard", "meant"),
    [
        ("We generate S-bombs for every release", "SBOM"),
        ("The kernel boots on a risk five board", "RISC-V"),
        ("We start the guest in QMU", "QEMU"),
        ("The rows are stored in my sequel database", "MySQL"),
        ("Download the model from hugging phase", "Hugging Face"),
        ("It boots in a Qemo guest", "QEMU"),
        ("The disk goes through word IO", "VirtIO"),
        ("The header is a little Indian integer", "little-endian"),
    ],
)
def test_misheard_names_are_recognised(matcher: GlossaryMatcher, heard: str, meant: str) -> None:
    assert meant in [m.canonical_term for m in matcher.protect(heard, "exact", "nmt_token")[1]]


@pytest.mark.parametrize(
    "term",
    [
        *("HTTP/3", "tight coupling", "imperative programming", "zero-shot", "exploding gradient"),
        *(
            *(
                "iptables",
                "nftables",
                "WebAuthn",
                "FIDO2",
                "self-attention",
                "logical clock",
                "GnuPG",
            ),
            "read amplification",
            "Turing machine",
            "adjacency matrix",
            "Valgrind",
            "Argon2",
            "L3 cache",
        ),
    ],
)
def test_neighbouring_term_is_not_shown_as_another(matcher: GlossaryMatcher, term: str) -> None:
    # The subtitle shows canonical_term, so an alias has to mean exactly the same thing.
    (match,) = matcher.protect(f"the system uses {term}", "exact", "nmt_token")[1]
    assert match.canonical_term == term


def test_second_closure_is_the_locked_one(matcher: GlossaryMatcher) -> None:
    text = "We discussed road closure and then lexical closure in JS."
    _, (match,) = matcher.protect(text, "exact", "nmt_token")
    assert match.start_char == text.rindex("closure")


def test_context_does_not_cross_a_clause(matcher: GlossaryMatcher) -> None:
    assert locked(matcher, "I promise. Async code is hard.") == []


def test_xml_style_escapes_the_rest_of_the_text(matcher: GlossaryMatcher) -> None:
    protected, matches = matcher.protect("if a < b && C++ > C", "exact", "xml_keep")
    assert protected == 'if a &lt; b &amp;&amp; <keep id="0">C++</keep> &gt; C'
    assert matches[0].placeholder_token == '<keep id="0">C++</keep>'
    assert keep_tags_to_nmt_tokens(protected) == "if a < b && GLOSS00 > C"


def test_rejected_long_term_still_allows_a_shorter_one(tmp_path: Path) -> None:
    pack = {
        "pack_id": "t",
        "version": "1",
        "entries": [
            {
                "term_id": "long",
                "canonical_term": "event loop",
                "category": "x",
                "required_context": [r"\bjs\b"],
            },
            {"term_id": "short", "canonical_term": "loop", "category": "x"},
        ],
    }
    path = tmp_path / "pack.json"
    path.write_text(json.dumps(pack), encoding="utf-8")
    matcher = GlossaryMatcher(LocalJsonGlossaryRepository([path]).entries())
    assert locked(matcher, "an event loop") == ["loop"]
    assert locked(matcher, "a js event loop") == ["event loop"]


def test_packs_merge_and_hot_reload(tmp_path: Path) -> None:
    def write(definition: str) -> None:
        entry = {
            "term_id": "term_closure",
            "canonical_term": "closure",
            "category": "x",
            "definition_short": definition,
        }
        content = {"pack_id": "mine", "version": "1", "entries": [entry]}
        path.write_text(json.dumps(content), encoding="utf-8")

    path = tmp_path / "mine.json"
    write("first")
    repository = LocalJsonGlossaryRepository([CORE, path])
    assert isinstance(repository, GlossaryRepository)
    before = repository.entries()
    assert before["term_closure"].definition_short == "first"
    assert "term_deadlock" in before
    assert repository.entries() is before

    write("second")
    stamp = path.stat().st_mtime_ns + 10**9
    import os

    os.utime(path, ns=(stamp, stamp))
    assert repository.entries()["term_closure"].definition_short == "second"

    path.write_text("{ half written", encoding="utf-8")
    os.utime(path, ns=(stamp * 2, stamp * 2))
    assert repository.entries()["term_closure"].definition_short == "second"


def test_bad_regex_in_a_pack_is_reported(tmp_path: Path) -> None:
    entry = {"term_id": "a", "canonical_term": "a", "category": "x", "negative_context": ["("]}
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"pack_id": "p", "version": "1", "entries": [entry]}))
    with pytest.raises(ValidationError, match="bad regex"):
        LocalJsonGlossaryRepository([path])


def test_empty_glossary_matches_nothing() -> None:
    assert GlossaryMatcher({}).protect("closure", "exact", "nmt_token") == ("closure", [])


@pytest.mark.parametrize(
    ("spoken", "text", "expected"),
    [
        ("ru", "Ответ лежит в кэше, а не в оперативной памяти.", {"cache", "RAM"}),
        ("ru", "Запрос сначала идёт к балансировщикам нагрузки.", {"load balancer"}),
        ("ru", "Здесь Redis хранит ответы, и сервер их кеширует.", {"Redis"}),
        ("uk", "Відповідь лежить у кеші, а запис у черзі повідомлень.", {"cache", "message queue"}),
        ("uk", "Запит іде до балансувальника навантаження.", {"load balancer"}),
        ("ru", "Замыкание проводки, задержка рейса и откат цен.", set()),
        ("uk", "Затримка рейсу під час дощу, і загублений ключ.", set()),
        ("ru", "Мы стоим под мостом без зонта.", set()),
    ],
)
def test_terms_in_russian_and_ukrainian(
    matcher: GlossaryMatcher, spoken: str, text: str, expected: set[str]
) -> None:
    _, matches = matcher.protect(text, "exact", "nmt_token", spoken=spoken)
    assert {m.canonical_term for m in matches} == expected
    assert all(text[m.start_char : m.end_char] == m.matched_surface for m in matches)


def test_everyday_russian_word_is_a_term_in_an_it_talk(matcher: GlossaryMatcher) -> None:
    text = "Измеряем задержку полезной нагрузки."
    assert not matcher.protect(text, "exact", "nmt_token", spoken="ru")[1]
    matches = matcher.protect(text, "exact", "nmt_token", it_talk=True, spoken="ru")[1]
    found = [(m.canonical_term, m.matched_surface) for m in matches]
    assert found == [("latency", "задержку"), ("payload", "полезной нагрузки")]
