"""Тексти для <head> і HTML до JavaScript: завершені фрази й безпечний Markdown.

Пошуковик сам обрізає довгий сніпет під ширину екрана, тож сервер ніколи не
рве речення посередині й не дописує «…». Замість цього:

- заголовок — перший варіант, що вміщується (fit): з ціною й назвою сайту,
  без сайту, сама назва;
- опис — цілі речення, доки є місце (summary, compose); від задовгого
  береться лише самостійна частина (до тире чи підрядного «яка…»), а якщо її
  немає — нічого;
- «купити» й заклики замовити не потрапляють у теги товару, якого немає
  (sells).

markdown_html повторює те, що сайт показує через react-markdown (Text у
website/src/ui.jsx): без HTML з тексту, лише безпечні адреси посилань і
жодного <h1> — він на сторінці один.
"""
from __future__ import annotations

import html
import re

# Після цих скорочень крапка не закінчує речення: «30 мл. Смак…» — рідкість,
# а «вул. Садова» чи «напр. Elf Bar» — звичайна річ.
_ABBREVIATIONS = {"вул", "буд", "кв", "просп", "бульв", "пл", "м", "обл", "напр", "див", "ст", "т", "тис", "грн",
                  "шт", "тел", "ін", "р", "рр", "п", "ім", "прим", "орієнт", "vs", "no", "vol"}
_SENTENCE = re.compile(r"(?<=[.!?])[»\")]*\s+(?=[«\"(]?[A-ZА-ЯІЇЄҐ0-9])")
_CLAUSE = re.compile(r";(?=\s)|\s[—–-](?=\s)|,(?=\s(?:(?:у|в|на|до|з|із|за|для|про)\s)?(?:як(?:ий|а|е|і|ого|ої|ому|ій|им|их|ими|у|ою)|що|щоб|"
                     r"де|коли|але|проте|тому|бо|оскільки|завдяки|якщо|хоча)\s)", re.I)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3]")
# Слова, на яких фраза не може закінчитися.
_DANGLING = {"і", "й", "та", "або", "чи", "але", "а", "що", "як", "який", "яка", "яке", "які", "з", "із", "зі", "у", "в",
             "на", "до", "для", "від", "за", "по", "про", "при", "під", "над", "без", "через", "між", "після", "перед",
             "не", "це", "є", "the", "and", "or", "of", "for", "with", "to", "in", "a"}
_PURCHASE = re.compile(r"\b(?:купи(?:ти|ть|те|в)?|купуй(?:те)?|придба(?:ти|й|йте)|замов(?:ити|ляй|ляйте|те)?|"
                       r"купить|заказать|buy|order)\b", re.I)
_WORD = re.compile(r"\w+(?:[ʼ’'.-]\w+)*")
_INVISIBLE = re.compile("[\u200B\u2060\uFEFF\u00AD]")
_BOLD = re.compile(r"\*\*([^*\n]+?)\*\*(?=(\w?))")
_BOLD_LINE = re.compile(r"^(\*\*|__)[^*_]+\1:?$")


def tidy_bold(value) -> str:
    """«**Email: **адреса» → «**Email:** адреса» (tidyBold у website/src/ui.jsx).

    За CommonMark зірочки з пробілом усередині чи впритул до слова після
    двокрапки не є жирним текстом, і сторінка показувала сирі «**».
    """
    def fix(match: re.Match) -> str:
        inner, following = match.group(1), match.group(2)
        core = inner.strip()
        if not core:
            return match.group(0)
        tail = " " if inner[-1].isspace() or (following and core[-1] in ":.,;!?)»") else ""
        return (" " if inner[0].isspace() else "") + f"**{core}**{tail}"
    return "\n".join(_BOLD.sub(fix, line) if line.count("**") % 2 == 0 else line
                     for line in str(value or "").split("\n"))


def _strip_markdown(raw: str) -> str:
    raw = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", raw)
    raw = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", raw)
    return re.sub(r"[#*_>`|\\]", " ", raw)


def plain(value, *, markdown: bool = False) -> str:
    """Один рядок без зайвих пробілів; розмітку прибираємо лише з текстів."""
    raw = _INVISIBLE.sub("", str(value or ""))
    text = re.sub(r"\s+", " ", _strip_markdown(raw) if markdown else raw).strip()
    return re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", text))


_PLACEHOLDER = re.compile(r":\**\s*потребує уточнення\W*$", re.I)


def is_placeholder(line: str) -> bool:
    return bool(_PLACEHOLDER.search(line))


def prose(value) -> str:
    """Опис з панелі як звʼязний текст: без підзаголовків і емодзі, пункти списку — окремі речення.

    Раніше «## Смак» зливався з абзацом у «Смак Манго з льодом», і сніпет
    починався з уламка.
    """
    blocks, headings = [[]], []
    for line in str(value or "").replace("\r", "").split("\n"):
        text = line.strip()
        if not text:
            blocks.append([])
        elif re.match(r"^#{1,6}(\s|$)", text) or _BOLD_LINE.match(text):
            headings.append(text)
            blocks.append([])
        elif re.match(r"^([-*+•]|\d+[.)])\s+", text):
            item = re.sub(r"^([-*+•]|\d+[.)])\s+", "", text)
            if _PLACEHOLDER.search(item):
                blocks.append([])  # «Тип нікотину: потребує уточнення» — нотатка редактора, не характеристика
                continue
            blocks.append([item[:1].upper() + item[1:]])
        else:
            blocks[-1].append(text)
    parts = []
    for block in blocks:
        text = _EMOJI.sub(" ", plain(" ".join(block), markdown=True))
        text = re.sub(r"\s+([,.;:!?])", r"\1", re.sub(r"\s+", " ", text)).strip(" —–-•")
        if text:
            parts.append(text if text[-1] in ".!?…" else text.rstrip(",;:") + ".")
    return " ".join(parts) or plain(" ".join(headings), markdown=True)


def sentences(text: str) -> list[str]:
    out: list[str] = []
    start = 0
    for match in _SENTENCE.finditer(text):
        words = _WORD.findall(text[start:match.start()])
        if text[match.start() - 1] == "." and words and words[-1].lower() in _ABBREVIATIONS:
            continue
        out.append(text[start:match.end()].strip())
        start = match.end()
    tail = text[start:].strip()
    return out + [tail] if tail else out


def _closed(text: str) -> str:
    """Незакрита дужка чи лапки — ознака обриву: відкидаємо почате."""
    for opening, closing in (("(", ")"), ("«", "»"), ("„", "“")):
        if text.count(opening) > text.count(closing):
            text = text[:text.rindex(opening)]
    return text


def _clause(sentence: str, limit: int) -> str:
    """Самостійна частина задовгого речення — або порожньо, якщо такої немає.

    Ріжемо лише там, де далі йде тире, крапка з комою чи підрядна частина
    («…, яка вийшла», «…, а не»). Обрив на довільному слові чи посеред
    переліку («кислинкою з делікатною.») — та сама трикрапка, тільки з крапкою.
    """
    cut = _is_cut(sentence)  # уже обірваний кимось текст цілим не вважаємо
    sentence = sentence.rstrip(" .…")
    if len(sentence) + 1 <= limit and not cut:
        body = sentence
    else:
        marks = [m.start() for m in _CLAUSE.finditer(sentence[:limit + 12]) if m.start() < limit]
        body = next((part for at in reversed(marks) if (part := _closed(sentence[:at]).rstrip(" ,.;:—–-…")) == sentence[:at].rstrip()), "")
    return body if not body or body[-1] in "!?" else body + "."


def _adds(part: str, lead: str) -> bool:
    """Чи каже частина щось нове, а не лише повторює назву, що вже стоїть у lead."""
    # «Вишня й лимон – поєднання(, яке…)»: одне слово після тире без продовження нічого не каже.
    if len(re.split(r"\s[—–-]\s", part)[-1].split()) < 2:
        return False
    known = {w.casefold() for w in _WORD.findall(lead)}
    return not lead or sum(w.casefold() not in known for w in _WORD.findall(part)) >= 4


def _is_cut(text: str) -> bool:
    return text.endswith(("…", "..."))


def compose(lead: str, text: str, limit: int, *tails: str, least: int = 45) -> str:
    """lead + цілі речення text, доки вміщується; потім — tails, якщо лишилося місце."""
    out = lead.strip()
    added = False
    for sentence in sentences(text):
        joined = f"{out} {sentence}".strip()
        if _is_cut(sentence) or len(joined) > limit:
            room = limit - len(out) - (1 if out else 0)
            # Речення не вміщується: якщо інших ще немає, беремо його завершену частину.
            if not added and room >= least and (part := _clause(sentence, room)) and len(part) >= min(least, 25) and _adds(part, lead):
                out = f"{out} {part}".strip()
            break
        out, added = joined, True
    for tail in tails:
        if tail and len(out) + 1 + len(tail) <= limit:
            out = f"{out} {tail}".strip()
    return out


def summary(value, limit: int, *, markdown: bool = False) -> str:
    """Текст цілком або його завершений початок не довший за limit — без «…»."""
    text = prose(value) if markdown else plain(value)
    if len(text) <= limit and not _is_cut(text):
        return text
    if short := compose("", text, limit, least=1):
        return short
    # Ділити нема де: ціле речення, трохи довше за орієнтир, краще за обрив (сніпет обріже пошук).
    first = next(iter(sentences(text)), "")
    return first if len(first) <= limit * 2 and not _is_cut(first) else ""


def fit(limit: int, *candidates: str) -> str:
    """Перший варіант, що вміщується; якщо жоден — найкоротший, але цілий."""
    options = [c for c in (plain(c) for c in candidates) if c]
    return next((c for c in options if len(c) <= limit), min(options, key=len, default=""))


def sells(text) -> bool:
    """Чи закликає текст купувати (для товару, якого немає, такий текст неправдивий)."""
    return bool(_PURCHASE.search(str(text or "")))


def once(name) -> str:
    """«Elf Bar BC5000 Elf Bar BC5000 Манго» → «Elf Bar BC5000 Манго».

    Лише повтор двох і більше слів поспіль: «Berry Berry» — справжній смак.
    """
    clean = plain(name)
    words = clean.split(" ")
    size = len(words) // 2
    while size >= 2:
        for i in range(len(words) - 2 * size + 1):
            if [w.casefold() for w in words[i:i + size]] == [w.casefold() for w in words[i + size:i + 2 * size]]:
                return once(" ".join(words[:i + size] + words[i + 2 * size:]))
        size -= 1
    return clean


def without_name(text: str, name: str) -> str:
    """Прибирає назву товару з початку опису: у сніпеті вона вже стоїть попереду.

    «Elf Bar BC5000 — це одноразова система…» після «Elf Bar BC5000 Манго: …»
    стає «Одноразова система…».
    """
    haystack = " " + " ".join(w.casefold() for w in _WORD.findall(name)) + " "
    matches = list(_WORD.finditer(text))
    end = 0
    for count in range(1, len(matches) + 1):
        if " " + " ".join(m.group().casefold() for m in matches[:count]) + " " not in haystack:
            break
        if count >= 2:
            end = matches[count - 1].end()
    if not end:
        return text
    # Переклад смаку в дужках після назви («Retro Orange (Помаранчевий) — …») — теж її частина.
    rest = re.sub(r"^[»\")]*\s*(?:\([^)]*\)\s*(?=[—–-]\s))?(?:[—–:.-]\s*)?(?:це\s+)?", "", text[end:])
    if not rest or rest[0] in ",;/)" or rest.split(" ", 1)[0].lower() in _DANGLING:
        return text
    return rest[0].upper() + rest[1:]


# ------------------------------------------------------------------ Markdown → HTML

_SAFE_URL = re.compile(r"^(https?://|/(?!/)|#|mailto:|tel:)", re.I)
_BULLET = re.compile(r"^\s{0,3}[-*+]\s+(.*)$")
_NUMBER = re.compile(r"^\s{0,3}\d{1,9}[.)]\s+(.*)$")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_TAG = re.compile(r"</?[A-Za-z][^<>]*>|<!--.*?-->", re.S)


def _inline(text: str) -> str:
    links: list[str] = []

    def keep(match) -> str:
        label, url = match.group(1), match.group(2)
        inner = _emphasis(html.escape(label, quote=True))
        if not _SAFE_URL.match(url):
            links.append(inner)
        else:
            outside = "" if url.startswith(("/", "#")) else ' rel="noopener noreferrer"'
            links.append(f'<a href="{html.escape(url, quote=True)}"{outside}>{inner}</a>')
        return f"\x00{len(links) - 1}\x00"

    text = text.replace("\x00", "")
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)", keep, text)
    out = _emphasis(html.escape(text, quote=True))
    return re.sub("\x00(\\d+)\x00", lambda m: links[int(m.group(1))], out)


def _emphasis(text: str) -> str:
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|__(?=\S)(.+?)(?<=\S)__",
                  lambda m: f"<strong>{m.group(1) or m.group(2)}</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"(?<!\w)_(?=\S)([^_]+?)(?<=\S)_(?!\w)", r"<em>\1</em>", text)
    return re.sub(r"\\([\\`*_{}\[\]()#+.!>~|-])", r"\1", text)


def markdown_html(value, *, breaks: bool = False) -> str:
    """Безпечний HTML тексту з панелі. breaks — одинарний Enter стає <br>, як <Text breaks> на сайті."""
    lines = _TAG.sub("", tidy_bold(value).replace("\r", "")).split("\n")
    out: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []
    kind = ""

    def flush() -> None:
        nonlocal kind
        if paragraph:
            tag = "blockquote" if kind == "quote" else ""
            body = "<p>" + ("<br />" if breaks else "\n").join(_inline(p) for p in paragraph) + "</p>"
            out.append(f"<{tag}>{body}</{tag}>" if tag else body)
            paragraph.clear()
        if items:
            out.append(f"<{kind}>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + f"</{kind}>")
            items.clear()
        kind = ""

    for line in lines:
        if not line.strip():
            # Порожній рядок між пунктами не розриває список.
            if not items:
                flush()
            continue
        if match := _HEADING.match(line):
            flush()
            level = min(6, max(2, len(match.group(1))))
            out.append(f"<h{level}>{_inline(match.group(2))}</h{level}>")
        elif re.fullmatch(r"\s{0,3}([-*_])(\s*\1){2,}\s*", line):
            flush()
            out.append("<hr />")
        elif match := (_BULLET.match(line) or _NUMBER.match(line)):
            wanted = "ul" if _BULLET.match(line) else "ol"
            if kind != wanted:
                flush()
                kind = wanted
            items.append(match.group(1))
        elif match := _QUOTE.match(line):
            if kind != "quote":
                flush()
                kind = "quote"
            paragraph.append(match.group(1).strip())
        elif items and line[:1].isspace():
            items[-1] += " " + line.strip()
        else:
            if items or kind == "quote":
                flush()
            paragraph.append(line.strip())
    flush()
    return "".join(out)
