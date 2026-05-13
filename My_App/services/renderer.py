import re
from html import escape
from pathlib import Path

from django.templatetags.static import static

from My_App.models import Page, Section, SectionItem, SiteSetting
from My_App.services.importer import ensure_template_imported, page_slug_for_file, template_path


SECTION_RE = re.compile(r"<section\b[^>]*>.*?</section>", re.IGNORECASE | re.DOTALL)


def render_public_html(template_file: str) -> tuple[Page | None, str]:
    try:
        page = ensure_template_imported(template_file)
    except FileNotFoundError:
        page = Page.objects.filter(slug=page_slug_for_file(template_file)).first()
        return page, _database_fallback(page)

    path = template_path(page.template_file)
    if not path.exists():
        return page, _database_fallback(page)

    html = path.read_text(encoding="utf-8", errors="ignore")
    html = _apply_content_overrides(html, page)
    html = _apply_section_visibility_and_order(html, page)
    html = _apply_seo(html, page)
    html = _rewrite_template_assets(html)
    html = _inject_theme(html)
    return page, html


def _apply_content_overrides(html: str, page: Page) -> str:
    sections = page.sections.prefetch_related("items__media").order_by("source_index")
    for section in sections:
        for item in section.items.all():
            if not item.is_visible:
                if item.item_type in {
                    SectionItem.HEADING,
                    SectionItem.PARAGRAPH,
                    SectionItem.BUTTON,
                    SectionItem.LINK,
                    SectionItem.TEXT,
                }:
                    html = _replace_once(html, item.demo_content, "")
                continue

            replacement = item.effective_content
            if item.content or item.media_id:
                if item.item_type in {SectionItem.IMAGE, SectionItem.BACKGROUND_IMAGE}:
                    html = _replace_once(html, item.demo_content, escape(replacement, quote=True))
                else:
                    html = _replace_once(html, item.demo_content, escape(replacement))

            if item.url and item.demo_url:
                html = _replace_once(html, f'href="{item.demo_url}"', f'href="{escape(item.url, quote=True)}"')
                html = _replace_once(html, f"href='{item.demo_url}'", f"href='{escape(item.url, quote=True)}'")
    return html


def _apply_section_visibility_and_order(html: str, page: Page) -> str:
    sections = {
        index: section
        for index, section in enumerate(
            page.sections.filter(tag_name="section").order_by("source_index"),
            start=1,
        )
    }
    matches = list(SECTION_RE.finditer(html))
    if not matches:
        return _apply_header_footer_visibility(html, page)

    chunks = []
    for index, match in enumerate(matches, start=1):
        section = sections.get(index)
        next_start = matches[index].start() if index < len(matches) else match.end()
        chunk = html[match.start() : next_start]
        if section and not section.is_visible:
            continue
        chunks.append((section.position if section else index, index, chunk))

    prefix = html[: matches[0].start()]
    suffix = html[matches[-1].end() :]
    ordered_sections = "".join(chunk for _, _, chunk in sorted(chunks))
    html = prefix + ordered_sections + suffix
    return _apply_header_footer_visibility(html, page)


def _apply_header_footer_visibility(html: str, page: Page) -> str:
    for tag_name in ("header", "footer"):
        section = page.sections.filter(tag_name=tag_name).first()
        if section and not section.is_visible:
            html = re.sub(
                rf"<{tag_name}\b[^>]*>.*?</{tag_name}>",
                "",
                html,
                count=1,
                flags=re.IGNORECASE | re.DOTALL,
            )
    return html


def _apply_seo(html: str, page: Page) -> str:
    title = page.meta_title or page.title
    if title:
        title_html = f"<title>{escape(title)}</title>"
        html, count = re.subn(
            r"<title[^>]*>.*?</title>",
            title_html,
            html,
            count=1,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if not count:
            html = html.replace("<head>", f"<head>\n    {title_html}", 1)

    if page.meta_description:
        meta = f'<meta name="description" content="{escape(page.meta_description, quote=True)}">'
        html, count = re.subn(
            r'<meta\s+name=["\']description["\'][^>]*>',
            meta,
            html,
            count=1,
            flags=re.IGNORECASE,
        )
        if not count:
            html = html.replace("</head>", f"    {meta}\n</head>", 1)
    return html


def _rewrite_template_assets(html: str) -> str:
    asset_base = static("ibadah/")

    def attr_replacement(match):
        return f'{match.group("attr")}{asset_base}'

    html = re.sub(
        r'(?P<attr>\b(?:href|src)=["\'])assets/',
        attr_replacement,
        html,
        flags=re.IGNORECASE,
    )
    html = re.sub(
        r"url\((?P<quote>['\"]?)assets/",
        lambda match: f"url({match.group('quote')}{asset_base}",
        html,
        flags=re.IGNORECASE,
    )
    return html


def _inject_theme(html: str) -> str:
    primary = SiteSetting.get_value("theme-primary-color")
    secondary = SiteSetting.get_value("theme-secondary-color")
    custom_css = SiteSetting.get_value("theme-custom-css")
    css_parts = []
    if primary or secondary:
        css_parts.append(":root{")
        if primary:
            css_parts.append(f"--cms-primary-color:{escape(primary)};")
        if secondary:
            css_parts.append(f"--cms-secondary-color:{escape(secondary)};")
        css_parts.append("}")
        if primary:
            css_parts.append(".btn{background-color:var(--cms-primary-color)!important;border-color:var(--cms-primary-color)!important;}")
    if custom_css:
        css_parts.append(custom_css)
    if not css_parts:
        return html
    style = f"<style id=\"cms-theme-overrides\">{''.join(css_parts)}</style>"
    return html.replace("</head>", f"    {style}\n</head>", 1)


def _replace_once(html: str, old: str, new: str) -> str:
    if not old or old == new:
        return html
    return html.replace(old, new, 1)


def _database_fallback(page: Page | None) -> str:
    if not page:
        return "<!doctype html><html><head><title>Mosque</title></head><body><h1>Mosque Website</h1></body></html>"

    sections_html = []
    for section in page.sections.prefetch_related("items__media").filter(is_visible=True).order_by("position"):
        items_html = []
        for item in section.items.filter(is_visible=True).order_by("position"):
            content = escape(item.effective_content)
            if item.item_type == SectionItem.HEADING:
                items_html.append(f"<h2>{content}</h2>")
            elif item.item_type in {SectionItem.IMAGE, SectionItem.BACKGROUND_IMAGE}:
                items_html.append(f'<img src="{escape(item.effective_content, quote=True)}" alt="{escape(item.label, quote=True)}">')
            elif item.item_type in {SectionItem.BUTTON, SectionItem.LINK}:
                url = escape(item.effective_url or "#", quote=True)
                items_html.append(f'<a href="{url}">{content}</a>')
            else:
                items_html.append(f"<p>{content}</p>")
        sections_html.append(f'<section id="{escape(section.key, quote=True)}">{"".join(items_html)}</section>')

    title = escape(page.meta_title or page.title)
    return f"<!doctype html><html><head><title>{title}</title></head><body>{''.join(sections_html)}</body></html>"
