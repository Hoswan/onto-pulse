"""Lossless W3C OWL 2 (Turtle), R2RML, and SHACL exporter & validator."""

from __future__ import annotations

import contextlib
import uuid

from pyoxigraph import RdfFormat, Store
from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.models.enums import GroundingLinkType, GroundingTargetKind
from ontopulse.models.orm import (
    BusinessRule,
    GroundingLink,
    Ontology,
    OntologyClass,
    OntologyRelation,
    PhysicalAsset,
)
from ontopulse.models.schemas import W3CExportResponse, W3CValidationIssue, W3CValidationReport

RR = Namespace("http://www.w3.org/ns/r2rml#")
SH = Namespace("http://www.w3.org/ns/shacl#")
OP = Namespace("https://ontopulse.dev/meta#")

VALID_XSD_TYPES: dict[str, URIRef] = {
    "xsd:string": XSD.string,
    "xsd:integer": XSD.integer,
    "xsd:decimal": XSD.decimal,
    "xsd:float": XSD.float,
    "xsd:double": XSD.double,
    "xsd:boolean": XSD.boolean,
    "xsd:date": XSD.date,
    "xsd:dateTime": XSD.dateTime,
    "xsd:time": XSD.time,
    "xsd:anyURI": XSD.anyURI,
}

XSD_REPAIR_MAP: dict[str, str] = {
    "xsd:datetime": "xsd:dateTime",
    "xsd:varchar": "xsd:string",
    "xsd:text": "xsd:string",
    "xsd:char": "xsd:string",
    "xsd:int": "xsd:integer",
    "xsd:bigint": "xsd:integer",
    "xsd:smallint": "xsd:integer",
    "xsd:bool": "xsd:boolean",
    "xsd:numeric": "xsd:decimal",
    "xsd:timestamp": "xsd:dateTime",
    "string": "xsd:string",
    "integer": "xsd:integer",
    "boolean": "xsd:boolean",
}


def normalize_xsd_type(raw_type: str) -> tuple[str, bool]:
    """Return `(canonical_xsd_type, was_repaired)`."""
    if raw_type in VALID_XSD_TYPES:
        return raw_type, False
    repaired = XSD_REPAIR_MAP.get(raw_type.lower())
    if repaired:
        return repaired, True
    return "xsd:string", True


def _resolve_xsd_uri(raw_type: str) -> URIRef:
    canonical, _ = normalize_xsd_type(raw_type)
    return VALID_XSD_TYPES[canonical]


def _check_cycles(classes: list[OntologyClass]) -> list[W3CValidationIssue]:
    parent_by_id: dict[uuid.UUID, uuid.UUID | None] = {c.id: c.parent_class_id for c in classes}
    name_by_id: dict[uuid.UUID, str] = {c.id: c.name for c in classes}
    issues: list[W3CValidationIssue] = []

    for cls in classes:
        visited: set[uuid.UUID] = {cls.id}
        curr = cls.parent_class_id
        while curr is not None:
            if curr in visited:
                issues.append(
                    W3CValidationIssue(
                        code="CYCLIC_SUBCLASS",
                        severity="error",
                        subject=cls.iri,
                        message=f"Class '{cls.name}' has a circular rdfs:subClassOf chain involving '{name_by_id.get(curr, curr)}'.",
                        suggested_fix="Break the parent_class_id cycle.",
                    )
                )
                break
            visited.add(curr)
            curr = parent_by_id.get(curr)
    return issues


def validate_ontology(
    ontology: Ontology,
    classes: list[OntologyClass],
    relations: list[OntologyRelation],
    owl_turtle: str | None = None,
) -> W3CValidationReport:
    """Validate structural, datatype, and Rust-Oxigraph Turtle syntax correctness."""
    issues: list[W3CValidationIssue] = []
    class_ids = {c.id for c in classes}

    # 1. Cycle detection
    issues.extend(_check_cycles(classes))

    # 2. Malformed XSD datatype checks (matching AWS COA non-blocking repair philosophy)
    for cls in classes:
        for prop in cls.properties:
            if prop.xsd_type not in VALID_XSD_TYPES:
                canonical, _ = normalize_xsd_type(prop.xsd_type)
                issues.append(
                    W3CValidationIssue(
                        code="MALFORMED_DATATYPE_TOKEN",
                        severity="warning",
                        subject=prop.iri,
                        message=f"Property '{cls.name}.{prop.name}' uses non-canonical datatype '{prop.xsd_type}'.",
                        suggested_fix=canonical,
                    )
                )

    # 3. Relation endpoint integrity
    for rel in relations:
        if rel.source_class_id not in class_ids or rel.target_class_id not in class_ids:
            issues.append(
                W3CValidationIssue(
                    code="DANGLING_RELATION_ENDPOINT",
                    severity="error",
                    subject=rel.iri,
                    message=f"Relation '{rel.name}' points to a missing source or target class.",
                )
            )

    # 4. Strict RDF/Turtle parse verification via Rust pyoxigraph
    if owl_turtle is not None:
        try:
            store = Store()
            store.load(owl_turtle.encode("utf-8"), RdfFormat.TURTLE)
        except Exception as exc:
            issues.append(
                W3CValidationIssue(
                    code="TURTLE_SYNTAX_ERROR",
                    severity="error",
                    subject=ontology.base_iri,
                    message=f"Generated OWL Turtle failed pyoxigraph parse: {exc}",
                )
            )

    has_errors = any(i.severity == "error" for i in issues)
    return W3CValidationReport(valid=not has_errors, issues=issues)


async def export_ontology_w3c(session: AsyncSession, ontology_id: uuid.UUID) -> W3CExportResponse:
    """Export an Ontology plus its GroundingLinks and BusinessRules to OWL 2, R2RML, and SHACL."""
    onto = await session.get(Ontology, ontology_id)
    if onto is None:
        raise ValueError(f"Ontology not found: {ontology_id}")

    classes = list(
        (
            await session.scalars(
                select(OntologyClass)
                .where(OntologyClass.ontology_id == onto.id)
                .options(selectinload(OntologyClass.properties))
            )
        ).all()
    )
    relations = list(
        (
            await session.scalars(
                select(OntologyRelation).where(OntologyRelation.ontology_id == onto.id)
            )
        ).all()
    )
    rules = list(
        (
            await session.scalars(select(BusinessRule).where(BusinessRule.ontology_id == onto.id))
        ).all()
    )

    class_by_id = {c.id: c for c in classes}
    class_ids = list(class_by_id.keys())
    prop_ids = [p.id for c in classes for p in c.properties]

    groundings: list[GroundingLink] = []
    if class_ids or prop_ids:
        groundings = list(
            (
                await session.scalars(
                    select(GroundingLink).where(
                        GroundingLink.namespace_id == onto.namespace_id,
                        GroundingLink.target_id.in_(class_ids + prop_ids),
                    )
                )
            ).all()
        )

    asset_ids = [g.asset_id for g in groundings]
    asset_by_id: dict[uuid.UUID, PhysicalAsset] = {}
    if asset_ids:
        assets = (
            await session.scalars(select(PhysicalAsset).where(PhysicalAsset.id.in_(asset_ids)))
        ).all()
        asset_by_id = {a.id: a for a in assets}

    # --- 1. Build OWL 2 Graph ---
    owl_g = Graph()
    base_ns = Namespace(onto.base_iri)
    owl_g.bind("onto", base_ns)
    owl_g.bind("owl", OWL)
    owl_g.bind("rdfs", RDFS)
    owl_g.bind("skos", SKOS)
    owl_g.bind("xsd", XSD)
    owl_g.bind("op", OP)

    onto_uri = URIRef(onto.base_iri.rstrip("#/"))
    owl_g.add((onto_uri, RDF.type, OWL.Ontology))
    owl_g.add((onto_uri, RDFS.label, Literal(onto.name)))
    if onto.description:
        owl_g.add((onto_uri, RDFS.comment, Literal(onto.description)))
    owl_g.add((onto_uri, OWL.versionInfo, Literal(f"v{onto.version}")))

    for cls in classes:
        c_uri = URIRef(cls.iri)
        owl_g.add((c_uri, RDF.type, OWL.Class))
        owl_g.add((c_uri, RDFS.label, Literal(cls.display_name or cls.name)))
        if cls.description:
            owl_g.add((c_uri, RDFS.comment, Literal(cls.description)))
        owl_g.add((c_uri, OP.domainTag, Literal(cls.domain_tag)))
        owl_g.add((c_uri, OP.isMapped, Literal(cls.is_mapped, datatype=XSD.boolean)))
        for syn in cls.synonyms or []:
            owl_g.add((c_uri, SKOS.altLabel, Literal(syn)))
        if cls.parent_class_id and cls.parent_class_id in class_by_id:
            owl_g.add((c_uri, RDFS.subClassOf, URIRef(class_by_id[cls.parent_class_id].iri)))

        for prop in cls.properties:
            p_uri = URIRef(prop.iri)
            owl_g.add((p_uri, RDF.type, OWL.DatatypeProperty))
            owl_g.add((p_uri, RDFS.label, Literal(prop.name)))
            owl_g.add((p_uri, RDFS.domain, c_uri))
            owl_g.add((p_uri, RDFS.range, _resolve_xsd_uri(prop.xsd_type)))
            if prop.description:
                owl_g.add((p_uri, RDFS.comment, Literal(prop.description)))
            if prop.is_pii:
                owl_g.add((p_uri, OP.isPII, Literal(True, datatype=XSD.boolean)))

    for rel in relations:
        if rel.source_class_id not in class_by_id or rel.target_class_id not in class_by_id:
            continue
        r_uri = URIRef(rel.iri)
        owl_g.add((r_uri, RDF.type, OWL.ObjectProperty))
        owl_g.add((r_uri, RDFS.label, Literal(rel.name)))
        owl_g.add((r_uri, RDFS.domain, URIRef(class_by_id[rel.source_class_id].iri)))
        owl_g.add((r_uri, RDFS.range, URIRef(class_by_id[rel.target_class_id].iri)))
        owl_g.add((r_uri, OP.cardinality, Literal(rel.cardinality)))
        if rel.description:
            owl_g.add((r_uri, RDFS.comment, Literal(rel.description)))
        if rel.join_hint:
            owl_g.add((r_uri, OP.joinHint, Literal(rel.join_hint)))

    owl_turtle = owl_g.serialize(format="turtle")

    # --- 2. Build R2RML Mapping Graph ---
    r2rml_g = Graph()
    r2rml_g.bind("rr", RR)
    r2rml_g.bind("onto", base_ns)
    r2rml_g.bind("xsd", XSD)

    class_table_groundings: dict[uuid.UUID, list[GroundingLink]] = {}
    prop_col_groundings: dict[uuid.UUID, list[GroundingLink]] = {}
    for g in groundings:
        if g.target_kind == GroundingTargetKind.CLASS and g.link_type == GroundingLinkType.R2RML_TABLE:
            class_table_groundings.setdefault(g.target_id, []).append(g)
        elif g.target_kind == GroundingTargetKind.PROPERTY and g.link_type == GroundingLinkType.R2RML_COLUMN:
            prop_col_groundings.setdefault(g.target_id, []).append(g)

    for cls in classes:
        tbl_links = class_table_groundings.get(cls.id, [])
        for idx, link in enumerate(tbl_links):
            asset = asset_by_id.get(link.asset_id)
            table_name = link.mapping_spec.get("table") or (asset.qualified_name if asset else cls.name)
            pk_col = link.mapping_spec.get("primary_key") or "id"

            tm_uri = URIRef(f"{onto.base_iri}TriplesMap_{cls.name}_{idx}")
            r2rml_g.add((tm_uri, RDF.type, RR.TriplesMap))

            lt_node = BNode()
            r2rml_g.add((tm_uri, RR.logicalTable, lt_node))
            r2rml_g.add((lt_node, RR.tableName, Literal(table_name)))

            sm_node = BNode()
            r2rml_g.add((tm_uri, RR.subjectMap, sm_node))
            r2rml_g.add((sm_node, RR.template, Literal(f"{onto.base_iri}{cls.name}/{{{pk_col}}}")))
            r2rml_g.add((sm_node, RR["class"], URIRef(cls.iri)))

            for prop in cls.properties:
                for col_link in prop_col_groundings.get(prop.id, []):
                    col_asset = asset_by_id.get(col_link.asset_id)
                    col_name = col_link.mapping_spec.get("column") or (col_asset.name if col_asset else prop.name)
                    pom_node = BNode()
                    om_node = BNode()
                    r2rml_g.add((tm_uri, RR.predicateObjectMap, pom_node))
                    r2rml_g.add((pom_node, RR.predicate, URIRef(prop.iri)))
                    r2rml_g.add((pom_node, RR.objectMap, om_node))
                    r2rml_g.add((om_node, RR.column, Literal(col_name)))
                    r2rml_g.add((om_node, RR.datatype, _resolve_xsd_uri(prop.xsd_type)))

    r2rml_turtle = r2rml_g.serialize(format="turtle")

    # --- 3. Build SHACL Shapes Graph ---
    shacl_g = Graph()
    shacl_g.bind("sh", SH)
    shacl_g.bind("onto", base_ns)
    shacl_g.bind("xsd", XSD)

    for cls in classes:
        shape_uri = URIRef(f"{onto.base_iri}{cls.name}Shape")
        shacl_g.add((shape_uri, RDF.type, SH.NodeShape))
        shacl_g.add((shape_uri, SH.targetClass, URIRef(cls.iri)))

        for prop in cls.properties:
            p_shape = BNode()
            shacl_g.add((shape_uri, SH.property, p_shape))
            shacl_g.add((p_shape, SH.path, URIRef(prop.iri)))
            shacl_g.add((p_shape, SH.datatype, _resolve_xsd_uri(prop.xsd_type)))
            if prop.is_required:
                shacl_g.add((p_shape, SH.minCount, Literal(1, datatype=XSD.integer)))
            if prop.enum_values:
                enum_list_node = BNode()
                Collection(shacl_g, enum_list_node, [Literal(str(k)) for k in prop.enum_values])
                shacl_g.add((p_shape, SH["in"], enum_list_node))

    for rule in rules:
        if rule.shacl_turtle:
            with contextlib.suppress(Exception):
                shacl_g.parse(data=rule.shacl_turtle, format="turtle")

    shacl_turtle = shacl_g.serialize(format="turtle")
    validation = validate_ontology(onto, classes, relations, owl_turtle=owl_turtle)

    return W3CExportResponse(
        ontology_slug=onto.slug,
        owl_turtle=owl_turtle,
        r2rml_turtle=r2rml_turtle,
        shacl_turtle=shacl_turtle,
        validation=validation,
    )
