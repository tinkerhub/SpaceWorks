"""Compare exact sequence identities consistently across PostgreSQL locales."""

from django.db import migrations

from ._0025_sequence_sql import SQL as ORIGINAL_SEQUENCE_SQL


_SIGNATURE = "FUNCTION public.backup_b1_prove_sequences("
REVERSE = "CREATE OR REPLACE " + _SIGNATURE + ORIGINAL_SEQUENCE_SQL.split(_SIGNATURE, 1)[1]

# pg_catalog name columns and PL/pgSQL text variables may have different
# default collations. Use one byte order for both exact identity lists.
FORWARD = REVERSE.replace(
    "ORDER BY format('%I.%I', ns.nspname, seq.relname)),",
    "ORDER BY format('%I.%I', ns.nspname, seq.relname) COLLATE \"C\"),",
).replace(
    "RETURN actual_keys = ARRAY(SELECT unnest(seen) ORDER BY 1);",
    'RETURN actual_keys COLLATE "C" = ARRAY(SELECT unnest(seen) COLLATE "C" ORDER BY 1);',
)


class Migration(migrations.Migration):
    dependencies = [("backup", "0026_b1_numeric_continuity_oid")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
