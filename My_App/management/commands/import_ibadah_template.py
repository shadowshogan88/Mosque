from django.core.management.base import BaseCommand

from My_App.services.importer import import_all_templates, import_template_file


class Command(BaseCommand):
    help = "Import SynckBD HTML template sections and demo content into the CMS."

    def add_arguments(self, parser):
        parser.add_argument("--file", dest="template_file", help="Import one HTML file, for example index.html.")
        parser.add_argument("--force", action="store_true", help="Replace existing imported sections for the page.")

    def handle(self, *args, **options):
        template_file = options.get("template_file")
        force = options["force"]

        if template_file:
            page = import_template_file(template_file, force=force)
            self.stdout.write(self.style.SUCCESS(f"Imported {page.template_file} as {page.slug}"))
            return

        pages = import_all_templates(force=force)
        self.stdout.write(self.style.SUCCESS(f"Imported {len(pages)} template page(s)."))
