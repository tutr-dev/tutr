"""Read teaching order and phase headings without interpreting nested lists."""

import posixpath
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from markdown_it.token import Token

from tutr._course.identity import refuse
from tutr._course.parse import Document, Tree, decode_path, links
from tutr.course import PhaseDefinition

KEBAB = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def identifier(value: str, path: str, code: str) -> str:
    if len(value) > 64 or not KEBAB.fullmatch(value) or value == "explain-back":
        refuse(code, path, "Identifiers must be kebab ids other than explain-back.")
    return value


def section_tokens(doc: Document, title: str) -> list[Token]:
    """Slice one section from the whole-body parse, so link definitions resolve."""
    tokens = doc.tokens
    start = next(
        i
        for i, token in enumerate(tokens)
        if token.type == "heading_open"
        and token.tag == "h2"
        and tokens[i + 1].content == title
    )
    end = next(
        (
            j
            for j in range(start + 3, len(tokens))
            if tokens[j].type == "heading_open"
            and tokens[j].tag in {"h1", "h2"}
            and tokens[j].level == 0
        ),
        len(tokens),
    )
    return tokens[start + 3 : end]


def item_links(tokens: list[Token]) -> list[str]:
    """Links in an item's own paragraphs; nested lists cannot change the curriculum."""
    depth = 0
    found: list[str] = []
    for index, token in enumerate(tokens):
        if token.type in {"bullet_list_open", "ordered_list_open"}:
            depth += 1
        elif token.type in {"bullet_list_close", "ordered_list_close"}:
            depth -= 1
        elif depth == 0 and index and tokens[index - 1].type == "paragraph_open":
            found.extend(links([token]))
    return found


def index_targets(
    doc: Document, tree: Tree, name: str
) -> tuple[list[str], tuple[PhaseDefinition, ...]]:
    tokens = section_tokens(doc, "Lessons")
    phased = any(
        t.type == "heading_open" and t.tag == "h3" and t.level == 0 for t in tokens
    )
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
        hrefs = item_links(tokens[index + 1 : end])
        if len(hrefs) != 1:
            refuse(
                "req-lesson-list",
                "COURSE.md",
                "Each lesson item needs exactly one link.",
            )
        parsed = urlsplit(hrefs[0])
        target = decode_path(parsed.path, "COURSE.md", "req-lesson-list")
        # A relative link may use "." and ".." like any other; compare its plain form.
        plain = posixpath.normpath(target)
        if (
            parsed.scheme
            or parsed.netloc
            or parsed.query
            or target.startswith("/")
            or "\\" in target
            or PurePosixPath(plain).name != "LESSON.md"
        ):
            refuse(
                "req-lesson-list",
                "COURSE.md",
                "A lesson link must name a contained LESSON.md.",
            )
        resolved = tree.resolve(target, "COURSE.md", "req-lesson-list")
        if (
            plain != resolved
            or tree.is_protected(resolved)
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
            groups[-1][1].append(PurePosixPath(resolved).parent.name or name)
    if not targets:
        refuse("req-lesson-list", "COURSE.md", "A course needs a lesson list.")
    return targets, tuple(PhaseDefinition(title, tuple(ids)) for title, ids in groups)
