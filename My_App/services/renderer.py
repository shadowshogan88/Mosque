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
    parts.append(f"<p>{escape(subtitle)}</p>")
    parts.append(f"<h2>{escape(title)}</h2>")
    parts.append("</div>")
    return html.replace('<div class="namaz-timing">', "".join(parts) + '\n            <div class="namaz-timing">', 1)


def _inject_prayer_runtime(html: str) -> str:
    if "namaz-timing" not in html or "prayer-runtime-script" in html:
        return html
    script = r'''
<script id="prayer-runtime-script">
(function () {
    const fallbackLocation = { lat: 23.8103, lon: 90.4125 };
    const fallbackData = {
        date: new Date().toLocaleDateString(undefined, { day: "2-digit", month: "long", year: "numeric" }),
        hijri_date: "",
        times: { Fajr: "4:00 AM", Dhuhr: "12:00 PM", Asr: "3:30 PM", Maghrib: "6:30 PM", Isha: "8:00 PM" },
        jummah_time: "01:10 PM",
        current_prayer: "",
        next_prayer: "",
        next_prayer_at: ""
    };
    let countdownTimer = null;

    function normalizeLabel(value) {
        return (value || "").toLowerCase().replace(/[^a-z]/g, "");
    }

    function ensureMeta(root) {
        let meta = document.querySelector(".prayer-live-meta");
        if (meta) return meta;
        meta = document.createElement("div");
        meta.className = "prayer-live-meta";
        meta.innerHTML = '<span data-prayer-date>Loading prayer times...</span><span data-current-prayer></span><span data-prayer-countdown></span>';
        root.parentNode.insertBefore(meta, root);

        if (!document.getElementById("prayer-runtime-style")) {
            const style = document.createElement("style");
            style.id = "prayer-runtime-style";
            style.textContent = ".prayer-live-meta{display:flex;flex-wrap:wrap;gap:12px;justify-content:center;margin-bottom:20px}.prayer-live-meta span{font-weight:700}";
            document.head.appendChild(style);
        }
        return meta;
    }

    function setCardTime(card, time) {
        const h5 = card.querySelector("h5");
        if (!h5 || !time) return;
        while (h5.firstChild) h5.removeChild(h5.firstChild);
        h5.appendChild(document.createTextNode(time));
        const span = document.createElement("span");
        span.textContent = "Iqamah:" + time;
        h5.appendChild(span);
    }

    function renderPrayerCards(data) {
        const map = { fajr: "Fajr", zuhr: "Dhuhr", dhuhr: "Dhuhr", asr: "Asr", magrib: "Maghrib", maghrib: "Maghrib", isha: "Isha", jummah: "Jummah" };
        document.querySelectorAll(".namaz-timing .namaz-time").forEach(function (card) {
            const heading = card.querySelector("h4");
            const key = map[normalizeLabel(heading ? heading.textContent : "")];
            if (!key) return;
            if (heading) heading.textContent = key;
            const value = key === "Jummah" ? data.jummah_time : data.times[key];
            setCardTime(card, value);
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

    function renderMeta(root, data) {
        const meta = ensureMeta(root);
        meta.querySelector("[data-prayer-date]").textContent = [data.date, data.hijri_date].filter(Boolean).join(" · ");
        meta.querySelector("[data-current-prayer]").textContent = data.current_prayer ? "Current: " + data.current_prayer : "";
        startCountdown(meta.querySelector("[data-prayer-countdown]"), data, true);
    }

    function formatCountdown(diff) {
        const totalMinutes = Math.max(0, Math.floor(diff / 60000));
        const hours = Math.floor(totalMinutes / 60);
        const minutes = totalMinutes % 60;
        const hourLabel = hours === 1 ? "Hour" : "Hours";
        const minuteLabel = minutes === 1 ? "Minute" : "Minutes";
        return hours + " " + hourLabel + " " + minutes + " " + minuteLabel;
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
            const countdown = formatCountdown(diff);
            targetEl.textContent = includePrayer ? data.next_prayer + " Jama\u2019ah: " + countdown : countdown;
        }
        tick();
        targetEl.dataset.prayerTimer = setInterval(tick, 1000);
    }

    function render(data) {
        const root = document.querySelector(".namaz-timing, .namaz-timing-schedule");
        if (!root) return;
        renderPrayerCards(data || fallbackData);
        renderScheduleTable(data || fallbackData);
        renderHeroSchedule(data || fallbackData);
        if (root.classList.contains("namaz-timing")) renderMeta(root, data || fallbackData);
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
