"""W3C Semantic Web interoperability (OWL 2 Turtle, SHACL, R2RML) and validation."""

from ontopulse.w3c.codec import export_ontology_w3c, normalize_xsd_type, validate_ontology

__all__ = ["export_ontology_w3c", "normalize_xsd_type", "validate_ontology"]
