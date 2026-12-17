"""Service codes from the legend of the Excel Operation Directory (plus WRA, used in the data)."""

from django.db import migrations

SERVICES = [
    ("RM", "Real Monitoring", "Παρακολούθηση σε πραγματικό χρόνο"),
    ("WR", "Weather Routing", "Δρομολόγηση βάσει καιρού"),
    ("WRA", "Weather Routing (WRA)", "Δρομολόγηση βάσει καιρού (WRA)"),
    ("SC", "Speed Claim", "Speed Claim"),
    ("PVA", "Post Voyage Analysis", "Ανάλυση μετά το ταξίδι"),
    ("BNG", "Bunkering", "Ανεφοδιασμός καυσίμων"),
    ("PWR", "Performance and Weather Routing", "Απόδοση και δρομολόγηση βάσει καιρού"),
    ("YCS", "Yachting and Cruising Services", "Υπηρεσίες σκαφών αναψυχής και κρουαζιέρας"),
]


def seed(apps, schema_editor):
    Service = apps.get_model("directory", "Service")
    for code, en, el in SERVICES:
        Service.objects.get_or_create(code=code, defaults={"name_en": en, "name_el": el})


class Migration(migrations.Migration):
    dependencies = [("directory", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
