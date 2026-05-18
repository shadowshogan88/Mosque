import re
from datetime import date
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
    html = _inject_opening_hours_after_slider(html, page)
    html = _apply_homepage_layout_overrides(html, page)
    html = _remove_plan_visit(html)
    html = _apply_seo(html, page)
    html = _inject_prayer_cms_heading(html)
    html = _inject_fasting_countdown_card(html)
    html = _rewrite_template_assets(html)
    html = _inject_theme(html)
    html = _inject_prayer_runtime(html)
    html = _apply_branding(html)
    return page, html


def _apply_branding(html: str) -> str:
    brand = "SynckBD"
    current_year = date.today().year

    html = html.replace("Ibadah", brand)
    html = html.replace("Ibadat", brand)

    def _copyright_repl(match: re.Match) -> str:
        prefix = match.group("prefix")
        link_open = match.group("link_open") or ""
        link_close = match.group("link_close") or ""
        suffix = match.group("suffix") or ""
        return f"{prefix}{link_open}<b>{brand}</b>{link_close} {current_year}{suffix}"

    html = re.sub(
        r"(?P<prefix>Copyright\s+©\s*)(?P<link_open><a\b[^>]*>)?\s*(?:<b>)?\s*(?:Ibadah|Ibadat|SynckBD)\s*(?:</b>)?\s*(?P<link_close></a>)?\s*(?:20\d{2})?(?P<suffix>\s*\.\s*All rights reserved\.)",
        _copyright_repl,
        html,
        flags=re.IGNORECASE,
    )
    return html


def _apply_homepage_layout_overrides(html: str, page: Page) -> str:
    if page.template_file != "index.html":
        return html

    html = _inject_hero_two_after_opening_hours(html)
    html = _replace_history_with_services(html)
    html = _remove_home_community_section(html)
    html = _remove_home_courses_section(html)
    html = _remove_home_fun_facts(html)
    html = _remove_home_latest_news(html)
    return html


def _inject_hero_two_after_opening_hours(html: str) -> str:
    if 'class="hero-section two"' in html:
        return html
    hero_two = _extract_hero_two_block()
    if not hero_two:
        return html

    opening_match = re.search(
        r"(<section\b[^>]*>.*?<h2>\s*Opening Hours\s*</h2>.*?</section>)",
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not opening_match:
        return html

    insert_at = opening_match.end(1)
    return html[:insert_at] + "\n" + hero_two + "\n" + html[insert_at:]


def _extract_hero_two_block() -> str:
    index2_path = template_path("index-2.html")
    if not index2_path.exists():
        return ""
    html = index2_path.read_text(encoding="utf-8", errors="ignore")
    match = re.search(
        r'(<div\b[^>]*class=["\'][^"\']*\bhero-section\b[^"\']*\btwo\b[^"\']*["\'][\s\S]*?)(?=<section\b[^>]*class=["\'][^"\']*\bgap\b[^"\']*\bno-bottom\b)',
        html,
        flags=re.IGNORECASE,
    )
    return match.group(1).strip() if match else ""


def _replace_history_with_services(html: str) -> str:
    services_section = _extract_services_section()
    if not services_section:
        return html

    history_pattern = r'(<section\b[^>]*class=["\'][^"\']*\bposition-relative\b[^"\']*["\'][^>]*>[\s\S]*?</section>)'
    match = re.search(history_pattern, html, flags=re.IGNORECASE)
    if not match:
        return html

    return re.sub(history_pattern, services_section, html, count=1, flags=re.IGNORECASE)


def _extract_services_section() -> str:
    index2_path = template_path("index-2.html")
    if not index2_path.exists():
        return ""
    html = index2_path.read_text(encoding="utf-8", errors="ignore")
    return _extract_enclosing_tag_block(
        html,
        tag_name="section",
        marker_pattern=r"<h2>\s*Our Services\s*</h2>",
    ).strip()


def _remove_home_community_section(html: str) -> str:
    return re.sub(
        r'(<div\b[^>]*class=["\']gap["\'][^>]*>[\s\S]*?donation-img-1\.jpg[\s\S]*?)(?=<section\b[^>]*class=["\'][^"\']*\bour-courses-section\b)',
        "",
        html,
        flags=re.IGNORECASE,
    )


def _remove_home_courses_section(html: str) -> str:
    return _remove_enclosing_tag_block(
        html,
        tag_name="section",
        marker_pattern=r"our-courses-section",
    )


def _remove_home_fun_facts(html: str) -> str:
    return _remove_enclosing_tag_block(
        html,
        tag_name="section",
        marker_pattern=r'class=["\'][^"\']*\bfun-facts\b',
    )


def _remove_home_latest_news(html: str) -> str:
    return _remove_enclosing_tag_block(
        html,
        tag_name="section",
        marker_pattern=r"<h2>\s*Latest News\s*</h2>",
    )


def _remove_enclosing_tag_block(html: str, tag_name: str, marker_pattern: str) -> str:
    marker_match = re.search(
        marker_pattern,
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not marker_match:
        return html

    haystack = html.lower()
    open_tag = f"<{tag_name}".lower()
    close_tag = f"</{tag_name}>".lower()

    start = haystack.rfind(open_tag, 0, marker_match.start())
    if start == -1:
        return html

    end = haystack.find(close_tag, marker_match.end())
    if end == -1:
        return html
    end += len(close_tag)
    return html[:start] + html[end:]


def _extract_enclosing_tag_block(html: str, tag_name: str, marker_pattern: str) -> str:
    marker_match = re.search(
        marker_pattern,
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not marker_match:
        return ""

    haystack = html.lower()
    open_tag = f"<{tag_name}".lower()
    close_tag = f"</{tag_name}>".lower()

    start = haystack.rfind(open_tag, 0, marker_match.start())
    if start == -1:
        return ""

    end = haystack.find(close_tag, marker_match.end())
    if end == -1:
        return ""
    end += len(close_tag)
    return html[start:end]


def _remove_plan_visit(html: str) -> str:
    return re.sub(
        r'<div\b[^>]*class=["\']plan-visit["\'][^>]*>.*?</div>',
        "",
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )


def _inject_opening_hours_after_slider(html: str, page: Page) -> str:
    if page.template_file != "index.html":
        return html
    if "islamic-classes-time" in html or "Opening Hours" in html:
        return html

    opening_section = _extract_opening_hours_section()
    if not opening_section:
        return html

    slider_match = re.search(
        r'(<section\b[^>]*class=["\'][^"\']*\bslider-home-1\b[^"\']*["\'][^>]*>.*?</section>)',
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not slider_match:
        return html

    insert_at = slider_match.end(1)
    return html[:insert_at] + "\n" + opening_section + "\n" + html[insert_at:]


def _extract_opening_hours_section() -> str:
    index2_path = template_path("index-2.html")
    if not index2_path.exists():
        return ""
    html = index2_path.read_text(encoding="utf-8", errors="ignore")
    match = re.search(
        r'(<section\b[^>]*class=["\'][^"\']*\bgap\b[^"\']*\bno-bottom\b[^"\']*["\'][^>]*>.*?<h2>\s*Opening Hours\s*</h2>.*?</section>)',
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return ""

    section_html = match.group(1)
    def _strip_no_bottom(matchobj):
        classes = re.sub(r"\bno-bottom\b", "", matchobj.group(2), flags=re.IGNORECASE)
        classes = re.sub(r"\s+", " ", classes).strip()
        return matchobj.group(1) + classes + matchobj.group(3)

    section_html = re.sub(
        r'(<section\b[^>]*\bclass=["\'])([^"\']*)(["\'])',
        _strip_no_bottom,
        section_html,
        flags=re.IGNORECASE,
        count=1,
    )
    section_html = re.sub(
        r'<div\b[^>]*class=["\']plan-visit["\'][^>]*>.*?</div>',
        "",
        section_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if "Islamic Classes and Courses" not in section_html:
        section_html = re.sub(
            r'(<div\b[^>]*class=["\']heading["\'][^>]*>.*?<img\b[^>]*>)(\s*)(<h2>\s*Opening Hours\s*</h2>)',
            r"\1\2<p>Islamic Classes and Courses</p>\2\3",
            section_html,
            flags=re.IGNORECASE | re.DOTALL,
            count=1,
        )
    return section_html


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


def _inject_prayer_cms_heading(html: str) -> str:
    if '<div class="namaz-timing">' not in html:
        return html
    title = SiteSetting.get_value("prayer-section-title") or "Daily Fasting"
    subtitle = SiteSetting.get_value("prayer-section-subtitle") or "Islamic Classes and Courses"
    image = SiteSetting.get_value("prayer-section-image") or "assets/img/heading-img.png"

    parts = ['<div class="heading">']
    parts.append(f'<img src="{escape(image, quote=True)}" alt="icon">')
    parts.append(f'<p data-prayer-heading-date>{escape(subtitle)}</p>')
    parts.append(f"<h2>{escape(title)}</h2>")
    parts.append("</div>")
    return html.replace('<div class="namaz-timing">', "".join(parts) + '\n            <div class="namaz-timing">', 1)


def _inject_fasting_countdown_card(html: str) -> str:
    if '<div class="namaz-timing">' not in html or 'data-fasting-card' in html:
        return html
    card = '''
                <div class="namaz-time fasting-countdown-card" data-fasting-card>
                <div>
                    <span class="fasting-label" data-fasting-next-label>Next: Iftar</span>
                    <h3 data-fasting-countdown>Loading fasting time...</h3>
                </div>
                <div class="fasting-progress">
                    <div class="fasting-progress-track">
                        <span data-fasting-progress-bar></span>
                    </div>
                    <div class="fasting-progress-times">
                        <small>Sunrise <b data-fasting-sunrise>--</b></small>
                        <small>Sunset <b data-fasting-sunset>--</b></small>
                    </div>
                </div>
            </div>
'''
    section_start = html.find('<div class="namaz-timing">')
    if section_start == -1:
        return html
    section_end = html.find("</section>", section_start)
    if section_end == -1:
        return html

    block = html[section_start:section_end]
    card_starts = [
        section_start + match.start()
        for match in re.finditer(
            r'<div\b[^>]*class=["\'][^"\']*\bnamaz-time\b[^"\']*["\'][^>]*>',
            block,
            flags=re.IGNORECASE,
        )
    ]
    if len(card_starts) < 6:
        return html
    replace_start = card_starts[3]
    replace_end = html.find("</div>", card_starts[5])
    if replace_end == -1:
        return html
    replace_end += len("</div>")
    return html[:replace_start] + card + html[replace_end:]


def _inject_prayer_runtime(html: str) -> str:
    if ("namaz-timing" not in html and "Sunrise At" not in html) or "prayer-runtime-script" in html:
        return html
    script = r'''
<script id="prayer-runtime-script">
(function () {
    const fallbackLocation = { lat: 23.8103, lon: 90.4125 };
    const fallbackData = {
        date: new Date().toLocaleDateString(undefined, { day: "2-digit", month: "long", year: "numeric" }),
        hijri_date: "",
        times: { Fajr: "4:00 AM", Dhuhr: "12:00 PM", Asr: "3:30 PM", Maghrib: "6:30 PM", Isha: "8:00 PM" },
        sun_times: { Sunrise: "5:15 AM", Sunset: "6:30 PM" },
        jummah_time: "01:10 PM",
        current_prayer: "",
        next_prayer: "",
        next_prayer_at: "",
        fasting: {
            times: { Sehri: "4:00 AM", Iftar: "6:30 PM" },
            sun_times: { Sunrise: "5:15 AM", Sunset: "6:30 PM" },
            next_event: "Iftar",
            next_event_at: "",
            progress_start_at: "",
            progress_end_at: ""
        }
    };
    let fastingCountdownTimer = null;
    let fastingProgressTimer = null;

    function normalizeLabel(value) {
        return (value || "").toLowerCase().replace(/[^a-z]/g, "");
    }

    function ensureRuntimeStyle() {
        if (document.getElementById("prayer-runtime-style")) return;
        const style = document.createElement("style");
        style.id = "prayer-runtime-style";
        style.textContent = ".namaz-timing .fasting-countdown-card{width:49%!important;flex:0 0 49%!important;min-height:230px;display:flex;align-items:center;justify-content:space-between;gap:24px;padding:28px!important;border-radius:8px!important;border:0!important;background:#0b2b26!important;background-image:none!important;color:#fff;box-shadow:0 12px 34px rgba(0,0,0,.12);overflow:visible!important;margin-left:0}.namaz-timing .fasting-countdown-card:before,.namaz-timing .fasting-countdown-card:after{display:none!important}.namaz-timing .fasting-countdown-card h3{margin:8px 0 0;color:#fff!important;font-size:32px;line-height:1.25}.namaz-timing .fasting-countdown-card:hover h3,.namaz-timing .fasting-countdown-card:hover h4,.namaz-timing .fasting-countdown-card:hover h5{color:#fff!important}.fasting-label{display:block;color:#fbc50b;font-weight:700}.fasting-progress{min-width:280px;flex:0 0 42%}.fasting-progress-track{height:10px;border-radius:999px;background:rgba(255,255,255,.22);overflow:hidden}.fasting-progress-track span{display:block;width:0;height:100%;border-radius:999px;background:#fbc50b;transition:width .4s ease}.fasting-progress-times{display:flex;justify-content:space-between;gap:12px;margin-top:10px;color:#fff}.fasting-progress-times small{font-weight:600}.fasting-progress-times b{color:#fbc50b}@media(max-width:1199px){.namaz-timing .fasting-countdown-card{width:66%!important;flex-basis:66%!important}}@media(max-width:991px){.namaz-timing .fasting-countdown-card{width:100%!important;flex-basis:100%!important}}@media(max-width:767px){.namaz-timing .fasting-countdown-card{display:block;min-height:0;padding:22px!important}.namaz-timing .fasting-countdown-card h3{font-size:24px}.fasting-progress{min-width:0;margin-top:18px}}";
        document.head.appendChild(style);
    }

    function ensureFastingCard(root) {
        ensureRuntimeStyle();
        let card = document.querySelector("[data-fasting-card]");
        if (card) return card;
        card = document.createElement("div");
        card.className = "namaz-time fasting-countdown-card";
        card.setAttribute("data-fasting-card", "");
        card.innerHTML = '<div><span class="fasting-label" data-fasting-next-label>Next: Iftar</span><h3 data-fasting-countdown>Loading fasting time...</h3></div><div class="fasting-progress"><div class="fasting-progress-track"><span data-fasting-progress-bar></span></div><div class="fasting-progress-times"><small>Sunrise <b data-fasting-sunrise>--</b></small><small>Sunset <b data-fasting-sunset>--</b></small></div></div>';
        root.appendChild(card);
        return card;
    }

    function setCardTime(card, time, showIqamah) {
        const h5 = card.querySelector("h5");
        if (!h5 || !time) return;
        while (h5.firstChild) h5.removeChild(h5.firstChild);
        h5.appendChild(document.createTextNode(time));
        if (!showIqamah) return;
        const span = document.createElement("span");
        span.textContent = "Iqamah:" + time;
        h5.appendChild(span);
    }

    function renderPrayerCards(data) {
        const fasting = data.fasting || fallbackData.fasting;
        const fastingCards = [
            { label: "Sehri", time: fasting.times && fasting.times.Sehri },
            { label: "Sunrise", time: fasting.sun_times && fasting.sun_times.Sunrise },
            { label: "Iftar", time: fasting.times && fasting.times.Iftar }
        ];
        document.querySelectorAll(".namaz-timing .namaz-time:not(.fasting-countdown-card)").forEach(function (card, index) {
            const heading = card.querySelector("h4");
            const fastingCard = fastingCards[index];
            if (!fastingCard) return;
            if (heading) heading.textContent = fastingCard.label;
            setCardTime(card, fastingCard.time, false);
        });
    }

    function getPrayerTime(data, key) {
        if (!key) return "";
        return key === "Jummah" ? data.jummah_time : data.times[key];
    }

    function renderScheduleTable(data) {
        const map = { fajr: "Fajr", zuhr: "Dhuhr", dhuhr: "Dhuhr", asr: "Asr", magrib: "Maghrib", maghrib: "Maghrib", isha: "Isha", jummah: "Jummah" };
        document.querySelectorAll(".namaz-timing-two .timing-date").forEach(function (row) {
            const spans = row.querySelectorAll("span");
            const key = map[normalizeLabel(spans[0] ? spans[0].textContent : "")];
            const time = getPrayerTime(data, key);
            if (!key || !time || spans.length < 3) return;
            spans[0].textContent = key;
            spans[1].textContent = time;
            spans[2].textContent = time;
        });
    }

    function renderHeroSchedule(data) {
        const box = document.querySelector(".namaz-timing-schedule .namaz-timing-date");
        if (!box) return;
        const title = box.querySelector("h4");
        const time = box.querySelector("h3");
        const spans = box.querySelectorAll("span");
        const nextPrayer = data.next_prayer || "Fajr";
        if (title) title.textContent = data.date || fallbackData.date;
        if (spans[0]) spans[0].textContent = nextPrayer + " Jama\u2019ah";
        if (time) time.textContent = getPrayerTime(data, nextPrayer) || "";
        if (spans[1]) startCountdown(spans[1], data, false);
    }

    function renderHeadingDate(data) {
        const dateText = [data.date, data.hijri_date].filter(Boolean).join(" · ");
        const headingDate = document.querySelector("[data-prayer-heading-date]");
        if (headingDate) headingDate.textContent = dateText || fallbackData.date;
    }

    function renderHeaderSunTimes(data) {
        const sunTimes = data.sun_times || (data.fasting && data.fasting.sun_times) || fallbackData.sun_times;
        document.querySelectorAll(".content-header h4").forEach(function (title) {
            const label = normalizeLabel(title.textContent);
            const time = label.indexOf("sunriseat") !== -1 ? sunTimes.Sunrise : label.indexOf("sunsetat") !== -1 ? sunTimes.Sunset : "";
            const value = title.querySelector("b");
            if (value && time) value.textContent = ": " + time;
        });
    }

    function renderMeta(root, data) {
        const meta = document.querySelector(".prayer-live-meta");
        if (meta) meta.remove();
        renderHeadingDate(data);
        renderHeaderSunTimes(data);
        ensureRuntimeStyle();
    }

    function formatCountdown(diff, includeSeconds) {
        const totalSeconds = Math.max(0, Math.floor(diff / 1000));
        const totalMinutes = Math.floor(totalSeconds / 60);
        const hours = Math.floor(totalMinutes / 60);
        const minutes = totalMinutes % 60;
        const seconds = totalSeconds % 60;
        const hourLabel = hours === 1 ? "Hour" : "Hours";
        const minuteLabel = minutes === 1 ? "Minute" : "Minutes";
        if (!includeSeconds) return hours + " " + hourLabel + " " + minutes + " " + minuteLabel;
        const secondLabel = seconds === 1 ? "Second" : "Seconds";
        return String(hours).padStart(2, "0") + " " + hourLabel + " " + String(minutes).padStart(2, "0") + " " + minuteLabel + " " + String(seconds).padStart(2, "0") + " " + secondLabel;
    }

    function startCountdown(targetEl, data, includePrayer) {
        if (targetEl && targetEl.dataset.prayerTimer) clearInterval(Number(targetEl.dataset.prayerTimer));
        const targetTime = data.next_prayer_at ? new Date(data.next_prayer_at).getTime() : NaN;
        if (!targetEl || !targetTime) {
            if (targetEl) targetEl.textContent = "";
            return;
        }
        function tick() {
            const diff = targetTime - Date.now();
            if (diff <= 0) {
                targetEl.textContent = "Updating prayer time...";
                if (targetEl.dataset.prayerTimer) clearInterval(Number(targetEl.dataset.prayerTimer));
                setTimeout(loadPrayerTimes, 3000);
                return;
            }
            const countdown = formatCountdown(diff, false);
            targetEl.textContent = includePrayer ? data.next_prayer + " Jama\u2019ah: " + countdown : countdown;
        }
        tick();
        targetEl.dataset.prayerTimer = setInterval(tick, 1000);
    }

    function renderFastingCard(root, data) {
        const fasting = (data && data.fasting) || fallbackData.fasting;
        const card = ensureFastingCard(root);
        const label = card.querySelector("[data-fasting-next-label]");
        const countdownEl = card.querySelector("[data-fasting-countdown]");
        const sunriseEl = card.querySelector("[data-fasting-sunrise]");
        const sunsetEl = card.querySelector("[data-fasting-sunset]");
        const bar = card.querySelector("[data-fasting-progress-bar]");
        if (label) label.textContent = "Next: " + (fasting.next_event || "Iftar");
        if (sunriseEl) sunriseEl.textContent = (fasting.sun_times && fasting.sun_times.Sunrise) || "--";
        if (sunsetEl) sunsetEl.textContent = (fasting.sun_times && fasting.sun_times.Sunset) || "--";
        if (fastingCountdownTimer) clearInterval(fastingCountdownTimer);
        if (fastingProgressTimer) clearInterval(fastingProgressTimer);

        function tickCountdown() {
            const targetTime = fasting.next_event_at ? new Date(fasting.next_event_at).getTime() : NaN;
            if (!countdownEl || !targetTime) {
                if (countdownEl) countdownEl.textContent = "Waiting for fasting time...";
                return;
            }
            const diff = targetTime - Date.now();
            if (diff <= 0) {
                countdownEl.textContent = "Updating fasting time...";
                clearInterval(fastingCountdownTimer);
                setTimeout(loadPrayerTimes, 3000);
                return;
            }
            countdownEl.textContent = formatCountdown(diff, true);
        }

        function tickProgress() {
            const start = fasting.progress_start_at ? new Date(fasting.progress_start_at).getTime() : NaN;
            const end = fasting.progress_end_at ? new Date(fasting.progress_end_at).getTime() : NaN;
            if (!bar || !start || !end || end <= start) return;
            const percent = Math.max(0, Math.min(100, ((Date.now() - start) / (end - start)) * 100));
            bar.style.width = percent.toFixed(2) + "%";
        }

        tickCountdown();
        tickProgress();
        fastingCountdownTimer = setInterval(tickCountdown, 1000);
        fastingProgressTimer = setInterval(tickProgress, 1000);
    }

    function render(data) {
        data = data || fallbackData;
        const root = document.querySelector(".namaz-timing");
        renderHeadingDate(data);
        renderHeaderSunTimes(data);
        if (!root && !document.querySelector(".namaz-timing-schedule")) return;
        renderPrayerCards(data);
        renderScheduleTable(data);
        renderHeroSchedule(data);
        if (root) {
            renderMeta(root, data);
            renderFastingCard(root, data);
        }
    }

    function fetchPrayerTimes(location) {
        const params = new URLSearchParams({ lat: location.lat, lon: location.lon });
        return fetch("/api/prayer-times/?" + params.toString(), { headers: { Accept: "application/json" } }).then(function (response) {
            if (!response.ok) throw new Error("Prayer endpoint failed");
            return response.json();
        });
    }

    function getLocation() {
        return new Promise(function (resolve) {
            if (!navigator.geolocation) {
                resolve(fallbackLocation);
                return;
            }
            navigator.geolocation.getCurrentPosition(
                function (position) {
                    resolve({ lat: position.coords.latitude, lon: position.coords.longitude });
                },
                function (error) {
                    console.error("Prayer location fallback:", error.message);
                    resolve(fallbackLocation);
                },
                { timeout: 6000, maximumAge: 600000 }
            );
        });
    }

    function loadPrayerTimes() {
        getLocation()
            .then(fetchPrayerTimes)
            .then(render)
            .catch(function (error) {
                console.error("Prayer times fallback:", error);
                render(fallbackData);
            });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", loadPrayerTimes);
    } else {
        loadPrayerTimes();
    }
})();
</script>
'''
    return html.replace("</body>", f"{script}\n</body>", 1)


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
