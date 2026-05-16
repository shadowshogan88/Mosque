import re
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils.text import slugify

from My_App.models import Page, Section, SectionItem, SiteSetting


SECTION_TAGS = {"header", "section", "footer"}
TEXT_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "a", "button"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source"}


@dataclass
class ExtractedItem:
    item_type: str
    tag: str
    content: str
    attrs: dict
    position: int


@dataclass
class ExtractedSection:
    key: str
    name: str
    tag: str
    attrs: dict
    index: int
    items: list[ExtractedItem] = field(default_factory=list)


def template_root() -> Path:
    return Path(settings.IBADAH_TEMPLATE_DIR)


def template_path(template_file: str) -> Path:
    clean_name = Path(template_file).name
    return template_root() / clean_name


def page_slug_for_file(template_file: str) -> str:
    stem = Path(template_file).stem
    return "home" if stem == "index" else slugify(stem)


def list_template_files() -> list[str]:
    root = template_root()
    if not root.exists():
        return []
    return sorted(path.name for path in root.glob("*.html"))


def _attrs_to_dict(attrs):
    output = {}
    for key, value in attrs:
        if value is None:
            value = ""
        output[key] = value
    return output


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", unescape(value)).strip()


def _unique_slug(seed: str, used: set[str]) -> str:
    base = slugify(seed).strip("-") or "section"
    candidate = base
    counter = 2
    while candidate in used:
        candidate = f"{base}-{counter}"
        counter += 1
    used.add(candidate)
    return candidate


def _title_from_html(html: str, fallback: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", html, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return fallback
    title = _clean_text(re.sub(r"<[^>]+>", "", match.group(1)))
    return title or fallback


class TemplateExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.sections: list[ExtractedSection] = []
        self._current_section: ExtractedSection | None = None
        self._same_tag_depth = 0
        self._used_section_keys: set[str] = set()
        self._capture_stack: list[dict] = []
        self._item_position = 0

    def handle_starttag(self, tag, attrs):
        attrs_dict = _attrs_to_dict(attrs)
        if tag in SECTION_TAGS and self._current_section is None:
            self._start_section(tag, attrs_dict)
            return

        if not self._current_section:
            return

        if tag == self._current_section.tag:
            self._same_tag_depth += 1

        self._extract_backgrounds(tag, attrs_dict)

        if tag == "img":
            self._add_item(SectionItem.IMAGE, tag, attrs_dict.get("src", ""), attrs_dict)
            return

        if tag == "source" and attrs_dict.get("src"):
            self._add_item(SectionItem.IMAGE, tag, attrs_dict.get("src", ""), attrs_dict)
            return

        if tag in TEXT_TAGS:
            self._capture_stack.append({"tag": tag, "attrs": attrs_dict, "text": []})

    def handle_startendtag(self, tag, attrs):
        attrs_dict = _attrs_to_dict(attrs)
        if not self._current_section:
            return
        self._extract_backgrounds(tag, attrs_dict)
        if tag in {"img", "source"}:
            self._add_item(SectionItem.IMAGE, tag, attrs_dict.get("src", ""), attrs_dict)

    def handle_data(self, data):
        for capture in self._capture_stack:
            capture["text"].append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")

    def handle_endtag(self, tag):
        if self._capture_stack and self._capture_stack[-1]["tag"] == tag:
            capture = self._capture_stack.pop()
            text = _clean_text("".join(capture["text"]))
            if text:
                self._add_text_item(tag, text, capture["attrs"])

        if not self._current_section or tag != self._current_section.tag:
            return

        if self._same_tag_depth:
            self._same_tag_depth -= 1
            return

        self._current_section = None
        self._capture_stack.clear()

    def _start_section(self, tag: str, attrs: dict):
        index = len(self.sections) + 1
        classes = attrs.get("class", "").split()
        seed = attrs.get("id") or (classes[0] if classes else tag)
        if tag == "section" and not attrs.get("id") and not classes:
            seed = f"section-{index}"
        key = _unique_slug(seed, self._used_section_keys)
        name = key.replace("-", " ").title()
        section = ExtractedSection(key=key, name=name, tag=tag, attrs=attrs, index=index)
        self.sections.append(section)
        self._current_section = section
        self._same_tag_depth = 0
        self._capture_stack.clear()

    def _extract_backgrounds(self, tag: str, attrs: dict):
        style = attrs.get("style", "")
        for image_path in re.findall(r"url\((['\"]?)(.*?)\1\)", style):
            path = image_path[1].strip()
            if path:
                self._add_item(SectionItem.BACKGROUND_IMAGE, tag, path, attrs)

    def _add_text_item(self, tag: str, text: str, attrs: dict):
        if tag.startswith("h"):
            item_type = SectionItem.HEADING
        elif tag == "p":
            item_type = SectionItem.PARAGRAPH
        elif tag in {"a", "button"} and "btn" in attrs.get("class", ""):
            item_type = SectionItem.BUTTON
        elif tag == "a":
            item_type = SectionItem.LINK
        else:
            item_type = SectionItem.TEXT
        self._add_item(item_type, tag, text, attrs)

    def _add_item(self, item_type: str, tag: str, content: str, attrs: dict):
        content = _clean_text(content) if item_type not in {SectionItem.IMAGE, SectionItem.BACKGROUND_IMAGE} else content.strip()
        if not content or not self._current_section:
            return
        self._item_position += 1
        self._current_section.items.append(
            ExtractedItem(
                item_type=item_type,
                tag=tag,
                content=content,
                attrs=attrs,
                position=self._item_position,
            )
        )


def extract_template(html: str) -> list[ExtractedSection]:
    parser = TemplateExtractor()
    parser.feed(html)
    return parser.sections


def import_template_file(template_file: str, force: bool = False) -> Page:
    path = template_path(template_file)
    if not path.exists():
        raise FileNotFoundError(f"Template file not found: {path}")

    _seed_settings()
    html = path.read_text(encoding="utf-8", errors="ignore")
    slug = page_slug_for_file(template_file)
    title = _title_from_html(html, slug.replace("-", " ").title())

    with transaction.atomic():
        page, _ = Page.objects.get_or_create(
            slug=slug,
            defaults={"title": title, "template_file": Path(template_file).name},
        )
        if page.template_file != Path(template_file).name or not page.title:
            page.template_file = Path(template_file).name
            page.title = page.title or title
            page.save(update_fields=["template_file", "title", "updated_at"])

        if force:
            page.sections.all().delete()
        elif page.sections.exists():
            return page

        for section_data in extract_template(html):
            section = Section.objects.create(
                page=page,
                key=section_data.key,
                name=section_data.name,
                tag_name=section_data.tag,
                source_id=section_data.attrs.get("id", ""),
                source_class=section_data.attrs.get("class", ""),
                source_index=section_data.index,
                position=section_data.index,
                demo_content={"attrs": section_data.attrs},
            )
            used_item_keys: set[str] = set()
            for item_index, item_data in enumerate(section_data.items, start=1):
                seed = f"{item_data.item_type}-{item_index}"
                key = _unique_slug(seed, used_item_keys)
                attrs = item_data.attrs
                SectionItem.objects.create(
                    section=section,
                    key=key,
                    item_type=item_data.item_type,
                    label=item_data.content[:120],
                    selector=f"{section.key}:{item_data.tag}:{item_index}",
                    demo_content=item_data.content,
                    demo_url=attrs.get("href", ""),
                    metadata={"tag": item_data.tag, "attrs": attrs},
                    position=item_index,
                )

    return page


def ensure_template_imported(template_file: str) -> Page:
    slug = page_slug_for_file(template_file)
    page = Page.objects.filter(slug=slug).first()
    if page and page.sections.exists():
        return page
    return import_template_file(template_file)


def import_all_templates(force: bool = False) -> list[Page]:
    _seed_settings()
    imported = []
    for template_file in list_template_files():
        imported.append(import_template_file(template_file, force=force))
    return imported


def _seed_settings():
    defaults = [
        ("site-name", "general", "Site name", "SynckBD Mosque"),
        ("theme-primary-color", "theme", "Primary color", "#fbc50b"),
        ("theme-secondary-color", "theme", "Secondary color", "#0b2b26"),
        ("contact-phone", "contact", "Phone", "+254 (98) 2156 213"),
        ("contact-email", "contact", "Email", "username@domain.com"),
        ("jummah-time", "prayer", "Jummah time", "01:10 PM"),
        ("prayer-section-title", "prayer", "Prayer section title", ""),
        ("prayer-section-subtitle", "prayer", "Prayer section subtitle", ""),
        ("prayer-section-image", "prayer", "Prayer section image", ""),
    ]
    for key, group, label, value in defaults:
        SiteSetting.objects.get_or_create(
            key=key,
            defaults={"group": group, "label": label, "value": value},
        )
