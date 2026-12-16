"""Who approved a request again does not confirm its shipment, in the table as in the service
(R-SHIP-01, #417).

The service refuses as the confirmer the approver, the preparer and whoever decided a finding of
the request (`request_confirm_shipment`: a second approval is an approval too, #263).
distribution_shipment_guard compared the confirmer with the approver and the preparer only.
Decided 2026-12-15 in ADR 0010: the table refuses all three. The rest of the function is as
migration 0018 left it.

A guard reads only the row it is asked to write: shipments written before this migration stay.
"""

from importlib import import_module

from django.db import migrations

FUNCTION = r"""
-- From 0018, with whoever decided a finding of the request refused as the confirmer (#417).
CREATE OR REPLACE FUNCTION distribution_shipment_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    request_lab bigint;
    request_status text;
    approver bigint;
    decided_finding boolean;
    contact_lab bigint;
    regulated boolean;
    prep record;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'a shipment never changes (shipment %)', OLD.public_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    EXECUTE format('SELECT lab_id, status, decided_by_id FROM %I.distribution_distributionrequest'
        ' WHERE id = $1', TG_TABLE_SCHEMA) INTO request_lab, request_status, approver
        USING NEW.request_id;
    EXECUTE format('SELECT lab_id FROM %I.deposits_contact WHERE id = $1', TG_TABLE_SCHEMA)
        INTO contact_lab USING NEW.responsible_id;
    IF request_lab IS DISTINCT FROM NEW.lab_id OR contact_lab IS DISTINCT FROM NEW.lab_id
       OR request_status IS DISTINCT FROM
          (CASE WHEN NEW.preparation_id IS NULL THEN 'approved' ELSE 'awaiting_confirmation' END) THEN
        RAISE EXCEPTION 'a shipment is of an approved request of its lab (shipment %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT %1$I.distribution_check_gmo_class($1, $2, $3, $4)', TG_TABLE_SCHEMA)
        USING TG_TABLE_SCHEMA, NEW.request_id, NEW.transport_class, NEW.public_id;
    EXECUTE format('SELECT %1$I.distribution_check_quarantine_facility($1, $2, $3, $4)',
        TG_TABLE_SCHEMA) USING TG_TABLE_SCHEMA, NEW.request_id,
        (NEW.shipped_at AT TIME ZONE 'Europe/Prague')::date, NEW.public_id;
    IF NEW.preparation_id IS NULL THEN
        EXECUTE format('SELECT EXISTS (SELECT FROM %1$I.distribution_requestline l'
            ' JOIN %1$I.strains_strainrestriction r ON r.strain_id = l.strain_id'
            ' WHERE l.request_id = $1 AND r.ended_at IS NULL)', TG_TABLE_SCHEMA)
            INTO regulated USING NEW.request_id;
        IF regulated THEN
            RAISE EXCEPTION 'a regulated strain leaves only with a confirmed preparation (shipment %)',
                NEW.public_id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    EXECUTE format('SELECT * FROM %I.distribution_shipmentpreparation WHERE id = $1',
        TG_TABLE_SCHEMA) INTO prep USING NEW.preparation_id;
    IF prep.request_id IS DISTINCT FROM NEW.request_id OR prep.withdrawn_at IS NOT NULL THEN
        RAISE EXCEPTION 'a shipment confirms the open preparation of its request (shipment %)',
            NEW.public_id USING ERRCODE = 'check_violation';
    END IF;
    IF (prep.transport_class, prep.classification_basis, prep.basis_note, prep.packing_instruction,
        prep.coolant, prep.coolant_kg, prep.responsible_id, prep.carrier, prep.tracking_number,
        prep.prepared_by_id, prep.prepared_at)
       IS DISTINCT FROM
       (NEW.transport_class, NEW.classification_basis, NEW.basis_note, NEW.packing_instruction,
        NEW.coolant, NEW.coolant_kg, NEW.responsible_id, NEW.carrier, NEW.tracking_number,
        NEW.classified_by_id, NEW.classified_at) THEN
        RAISE EXCEPTION 'a confirmed shipment is what was prepared (shipment %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.shipped_by_id = prep.prepared_by_id THEN
        RAISE EXCEPTION 'nobody confirms their own preparation (shipment %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    EXECUTE format('SELECT EXISTS (SELECT FROM %I.distribution_findingdecision'
        ' WHERE request_id = $1 AND decided_by_id = $2)', TG_TABLE_SCHEMA)
        INTO decided_finding USING NEW.request_id, NEW.shipped_by_id;
    IF NEW.shipped_by_id IS NOT DISTINCT FROM approver OR decided_finding THEN
        RAISE EXCEPTION 'nobody confirms the shipment of their own approval (shipment %)', NEW.public_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""


def _from_0018() -> str:
    """The function as migration 0018 left it, already a replace: the reverse of this one."""
    source: str = import_module(
        "cultures.distribution.migrations.0018_isolation_facility_guards"
    ).GUARDS
    start = source.index("CREATE OR REPLACE FUNCTION distribution_shipment_guard(")
    end = source.index("$$;", source.index("$$", start) + 2) + len("$$;")
    return source[start:end]


class Migration(migrations.Migration):
    dependencies = [("distribution", "0024_un3245_in_p904")]

    operations = [migrations.RunSQL(FUNCTION, _from_0018())]
