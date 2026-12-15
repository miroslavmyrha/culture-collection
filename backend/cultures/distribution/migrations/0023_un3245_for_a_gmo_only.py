"""UN 3245 only for a request with a GMO line, in the table as in the service (R-SHIP-02, #125).

The service refuses UN 3245 for a request with no GMO line (`un3245_without_a_gmo`).
distribution_check_gmo_class, which both shipment guards call on every INSERT, returned early
when no line was a GMO and took it. Decided 2026-12-14 in ADR 0010: the table refuses it too.
The rest of the function is as migration 0016 wrote it.

A guard reads only the row it is asked to write: rows written before this migration stay.
"""

from importlib import import_module

from django.db import migrations

FUNCTION = r"""
-- From 0016, with UN 3245 refused for a request with no GMO line (#125).
CREATE OR REPLACE FUNCTION distribution_check_gmo_class(schema_name text, request bigint,
    transport_class text, package uuid) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    gmo boolean;
    forced text;
BEGIN
    EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.distribution_requestline l'
        ' JOIN %1$I.strains_strainrestriction r ON r.strain_id = l.strain_id'
        ' WHERE l.request_id = $1 AND r.ended_at IS NULL AND r.kind = ''gmo'')', schema_name)
        INTO gmo USING request;
    IF NOT gmo THEN
        IF transport_class = 'un3245' THEN
            RAISE EXCEPTION 'UN 3245 is for a genetically modified micro-organism, and no line of the request is one (package %)',
                package USING ERRCODE = 'check_violation';
        END IF;
        RETURN;
    END IF;
    IF transport_class = 'not_subject' THEN
        RAISE EXCEPTION 'a genetically modified organism is not exempt from the transport rules (package %)',
            package USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT %1$I.distribution_recorded_transport_class($1, $2)', schema_name)
        INTO forced USING schema_name, request;
    IF forced IS NOT NULL AND transport_class IS DISTINCT FROM forced THEN
        RAISE EXCEPTION 'a genetically modified organism travels under the number the records of its request force, % (package %)',
            forced, package USING ERRCODE = 'check_violation';
    END IF;
END;
$$;
"""


def _from_0016() -> str:
    """The function as migration 0016 wrote it, as a replace: the reverse of this one."""
    source: str = import_module("cultures.distribution.migrations.0016_gmo_transport_class").FUNCTIONS
    start = source.index("CREATE FUNCTION distribution_check_gmo_class(")
    end = source.index("$$;", source.index("$$", start) + 2) + len("$$;")
    return "CREATE OR REPLACE" + source[start:end][len("CREATE") :]


class Migration(migrations.Migration):
    dependencies = [("distribution", "0022_border_notice_audit_and_guard")]

    operations = [migrations.RunSQL(FUNCTION, _from_0016())]
