"""Unit tests for W3C OWL 2 / SHACL / R2RML validation and datatype normalization."""

import uuid

from ontopulse.models.orm import Ontology, OntologyClass, OntologyProperty
from ontopulse.w3c.codec import normalize_xsd_type, validate_ontology


def test_xsd_datatype_normalization() -> None:
    assert normalize_xsd_type("xsd:string") == ("xsd:string", False)
    assert normalize_xsd_type("xsd:datetime") == ("xsd:dateTime", True)
    assert normalize_xsd_type("xsd:varchar") == ("xsd:string", True)
    assert normalize_xsd_type("xsd:int") == ("xsd:integer", True)


def test_validate_ontology_detects_cycles_and_malformed_datatypes() -> None:
    ns_id = uuid.uuid4()
    onto = Ontology(
        id=uuid.uuid4(),
        namespace_id=ns_id,
        slug="test-onto",
        name="Test Ontology",
        base_iri="https://ontopulse.dev/test#",
    )
    c1_id, c2_id = uuid.uuid4(), uuid.uuid4()
    c1 = OntologyClass(
        id=c1_id,
        namespace_id=ns_id,
        ontology_id=onto.id,
        parent_class_id=c2_id,
        iri="https://ontopulse.dev/test#A",
        name="A",
        properties=[
            OntologyProperty(
                id=uuid.uuid4(),
                class_id=c1_id,
                iri="https://ontopulse.dev/test#A.created",
                name="created",
                xsd_type="xsd:datetime",
            )
        ],
    )
    c2 = OntologyClass(
        id=c2_id,
        namespace_id=ns_id,
        ontology_id=onto.id,
        parent_class_id=c1_id,
        iri="https://ontopulse.dev/test#B",
        name="B",
        properties=[],
    )

    report = validate_ontology(onto, [c1, c2], [])
    assert not report.valid
    codes = {i.code for i in report.issues}
    assert "CYCLIC_SUBCLASS" in codes
    assert "MALFORMED_DATATYPE_TOKEN" in codes
