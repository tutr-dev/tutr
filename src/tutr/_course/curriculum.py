"""Read teaching order and phase headings without interpreting nested lists."""

import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from tutr._course.identity import refuse
from tutr._course.parse import MARKDOWN, Document, Tree, decode_path, links
from tutr.course import PhaseDefinition

KEBAB = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def identifier(value: str, path: str, code: str) -> str:
    if len(value) > 64 or not KEBAB.fullmatch(value) or value == "explain-back":
        refuse(code, path, "Identifiers must be kebab ids other than explain-back.")
    return value


def index_targets(
    doc: Document, tree: Tree
) -> tuple[list[str], tuple[PhaseDefinition, ...]]:
    tokens = MARKDOWN.parse(doc.sections["Lessons"])
    phased = any(t.type == "heading_open" and t.tag == "h3" for t in tokens)
    title: str | None = None
    groups: list[tuple[str, list[str]]] = []
    targets: list[str] = []
    for index, token in enumerate(tokens):
        if token.type == "heading_open" and token.tag == "h3" and token.level == 0:
            title = tokens[index + 1].content
            groups.append((title, []))
        if token.type != "list_item_open" or token.level != 1:
            continue
        if phased and title is None:
            refuse(
                "req-lesson-list", "COURSE.md", "Every lesson must belong to a phase."
            )
        end = next(
            j
            for j in range(index + 1, len(tokens))
            if tokens[j].type == "list_item_close" and tokens[j].level == 1
        )
        # A nested list may contain links, but cannot change the curriculum.
        item_links = links(
            [t for t in tokens[index + 1 : end] if t.type == "inline" and t.level == 3]
        )
        if len(item_links) != 1:
            refuse(
                "req-lesson-list",
                "COURSE.md",
                "Each lesson item needs exactly one link.",
            )
        parsed = urlsplit(item_links[0])
        target = decode_path(parsed.path, "COURSE.md", "req-lesson-list")
        if (
            parsed.scheme
            or parsed.netloc
            or parsed.query
            or target.startswith("/")
            or "\\" in target
            or PurePosixPath(target).name != "LESSON.md"
            or any(part in {"", ".", ".."} for part in target.split("/"))
            or len(target.split("/")) < 2
        ):
            refuse(
                "req-lesson-list",
                "COURSE.md",
                "A lesson link must name a contained LESSON.md.",
            )
        resolved = tree.resolve(target, "COURSE.md", "req-lesson-list")
        if (
            target != resolved
            or tree.is_protected(target)
            or resolved not in tree.entries
            or tree.entries[resolved].kind != "f"
        ):
            refuse(
                "req-lesson-list",
                "COURSE.md",
                "Lesson structure must use regular authored files.",
            )
        if resolved in targets:
            refuse("req-lesson-list", "COURSE.md", "Each lesson appears once.")
        targets.append(resolved)
        if phased:
            groups[-1][1].append(PurePosixPath(resolved).parent.name)
    if not targets:
        refuse("req-lesson-list", "COURSE.md", "A course needs a lesson list.")
    return targets, tuple(PhaseDefinition(title, tuple(ids)) for title, ids in groups)
