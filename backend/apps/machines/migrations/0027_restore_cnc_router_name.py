from django.db import migrations


def forward(apps, schema_editor):
    # 0017 re-derived the built-in's name from its slug ("cnc_router".title()), overwriting the
    # "CNC Router" that 0002 seeded. Restore it, but only where the derived name is still in
    # place, so a deployment that renamed the type keeps its own name.
    MachineType = apps.get_model("machines", "MachineType")
    MachineType.objects.filter(makerspace__isnull=True, slug="cnc_router", name="Cnc Router").update(name="CNC Router")


class Migration(migrations.Migration):
    dependencies = [("machines", "0026_consolidate_local_printing_roles")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
